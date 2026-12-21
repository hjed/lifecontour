"""Integration tests: one contact is created in Google at most once.

Creating a person and saving its link cannot share a transaction, so every
interruption between the two used to end in a second person, which the next
pull then imported as a new contact.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, patch

import httplib2
import pytest
import pytest_asyncio
from core_shared.testing.seeding import seed_contact
from googleapiclient.errors import HttpError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from google_client import GoogleContactNotFoundError
from worker import process_contact_event, push_local_contacts_to_google

pytestmark = pytest.mark.asyncio

OWNER = "1"
_ACCOUNT = "created-once@example.com"
_DEAD = "people/dead"


class _Google:
    """The people an account holds, through the client the worker calls."""

    def __init__(self) -> None:
        self.people: list[str] = []
        self.creates = 0
        self.after_create: Any = None
        self.client = AsyncMock()
        self.client.create_contact.side_effect = self._create
        self.client.delete_contact.side_effect = self._delete
        self.client.get_person.side_effect = self._get
        self.client.update_contact.side_effect = self._update
        self.client.list_contact_groups.return_value = {"contactGroups": []}

    async def _create(self, _person: dict[str, Any]) -> dict[str, Any]:
        self.creates += 1
        name = f"people/new{self.creates}"
        self.people.append(name)
        if self.after_create:
            await self.after_create()
        return {"resourceName": name, "etag": "e1"}

    async def _delete(self, resource_name: str) -> None:
        self.people.remove(resource_name)

    async def _get(self, resource_name: str) -> dict[str, Any]:
        if resource_name not in self.people:
            raise GoogleContactNotFoundError(resource_name)
        return {"resourceName": resource_name, "etag": "e1"}

    async def _update(self, *, resource_name: str, **_: Any) -> dict[str, Any]:
        return {"resourceName": resource_name, "etag": "e2"}


@pytest_asyncio.fixture
async def contact_id(db_session: AsyncSession) -> int:
    await db_session.execute(
        text("""
            INSERT INTO user_google_auth (
                user_id, google_account_email,
                encrypted_access_token, encrypted_refresh_token,
                expires_at, created_at, updated_at
            ) VALUES (:uid, :email, :token, :token, NOW(), NOW(), NOW())
        """),
        {"uid": OWNER, "email": _ACCOUNT, "token": b"x"},
    )
    seeded: int = await seed_contact(db_session, user_id=OWNER, first_name="Once")
    await db_session.commit()
    return seeded


@pytest.fixture(params=["event", "cron"])
def path(request: pytest.FixtureRequest) -> str:
    return str(request.param)


async def _push(db_session: AsyncSession, google: _Google, cid: int, path: str) -> None:
    """Push the contact as its event does, or as the periodic sync does."""

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        try:
            yield db_session
        finally:
            await db_session.rollback()

    ctx = {"session_factory": factory, "job_id": "created-once"}
    with (
        patch("worker.GoogleAuthService"),
        patch("worker.GoogleAPIClient", return_value=google.client),
    ):
        if path == "cron":
            await push_local_contacts_to_google(ctx, _ACCOUNT, OWNER)
        else:
            await process_contact_event(
                ctx, "ContactCreated", {"user_id": OWNER, "contact_id": cid}
            )


async def _interrupted_push(
    db_session: AsyncSession, google: _Google, cid: int, path: str
) -> None:
    """A push whose failure is redelivered (event) or counted (cron)."""
    try:
        await _push(db_session, google, cid, path)
    except (Exception, asyncio.CancelledError):  # noqa: BLE001
        await db_session.rollback()
    google.after_create = None


async def _links(db_session: AsyncSession, cid: int) -> list[str]:
    rows = await db_session.execute(
        text("SELECT external_id FROM sync_metadata WHERE internal_id = :cid"),
        {"cid": cid},
    )
    return [row.external_id for row in rows]


def _raising(error: BaseException) -> Any:
    async def fail() -> None:
        raise error

    return fail


def _http_error(status: int) -> HttpError:
    return HttpError(httplib2.Response({"status": status}), b"{}")


async def _link_to_dead_person(db_session: AsyncSession, cid: int) -> None:
    await db_session.execute(
        text("""
            INSERT INTO sync_metadata
                (user_id, internal_id, integration_source, external_id,
                 version_hash, sync_status, last_synced_at)
            VALUES (:uid, :cid, 'google', :ext, 'old', 'success',
                    NOW() - interval '1 hour')
        """),
        {"uid": OWNER, "cid": cid, "ext": _DEAD},
    )
    await db_session.commit()


class TestPersonIsCreatedOnce:
    async def test_a_redelivered_event_updates_the_person_it_created(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        google = _Google()

        await _push(db_session, google, contact_id, path)
        await _push(db_session, google, contact_id, "event")

        assert google.creates == 1
        assert await _links(db_session, contact_id) == google.people

    @pytest.mark.parametrize(
        "interruption",
        [TimeoutError(), _http_error(503), asyncio.CancelledError()],
        ids=["lost-response", "server-error", "worker-stopped"],
    )
    @pytest.mark.parametrize("linked", [False, True], ids=["new", "recreate"])
    async def test_an_unanswered_create_is_not_repeated(
        self,
        db_session: AsyncSession,
        contact_id: int,
        path: str,
        interruption: BaseException,
        linked: bool,
    ) -> None:
        if linked:
            await _link_to_dead_person(db_session, contact_id)
        google = _Google()
        google.after_create = _raising(interruption)

        await _interrupted_push(db_session, google, contact_id, path)
        await _push(db_session, google, contact_id, "event")
        await _push(db_session, google, contact_id, "cron")

        assert google.creates == 1

    async def test_a_failed_commit_leaves_one_person(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        google = _Google()
        commit = db_session.commit
        failing = patch.object(db_session, "commit", side_effect=_CommitLostError)

        async def lose_next_commit() -> None:
            failing.start()

        async def restore_commit(resource_name: str) -> None:
            failing.stop()
            google.people.remove(resource_name)

        google.after_create = lose_next_commit
        google.client.delete_contact.side_effect = restore_commit

        await _interrupted_push(db_session, google, contact_id, path)
        assert db_session.commit == commit
        await _push(db_session, google, contact_id, path)

        assert len(google.people) == 1
        assert await _links(db_session, contact_id) == google.people

    async def test_a_commit_that_landed_unconfirmed_keeps_the_person(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        google = _Google()
        commit = db_session.commit

        async def commit_then_lose_the_reply() -> None:
            losing.stop()
            await commit()
            raise _CommitLostError

        losing = patch.object(db_session, "commit", commit_then_lose_the_reply)

        async def lose_next_reply() -> None:
            losing.start()

        google.after_create = lose_next_reply

        await _interrupted_push(db_session, google, contact_id, path)

        assert google.people == ["people/new1"]
        assert await _links(db_session, contact_id) == google.people

    async def test_a_person_that_could_not_be_removed_is_not_joined_by_another(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        google = _Google()
        google.client.delete_contact.side_effect = RuntimeError("unavailable")

        with patch("worker._upsert_sync_metadata", side_effect=_CommitLostError):
            await _interrupted_push(db_session, google, contact_id, path)
        await _push(db_session, google, contact_id, "event")
        await _push(db_session, google, contact_id, "cron")

        assert google.creates == 1

    async def test_a_create_google_refused_is_retried(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        google = _Google()
        create = google.client.create_contact.side_effect
        google.client.create_contact.side_effect = _http_error(429)

        await _interrupted_push(db_session, google, contact_id, path)
        google.client.create_contact.side_effect = create
        await _push(db_session, google, contact_id, path)

        assert await _links(db_session, contact_id) == ["people/new1"]

    async def test_a_contact_deleted_during_its_create_leaves_no_person(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        google = _Google()

        async def delete_contact() -> None:
            await db_session.execute(
                text("DELETE FROM contacts WHERE id = :cid"), {"cid": contact_id}
            )
            await db_session.commit()

        google.after_create = delete_contact

        await _push(db_session, google, contact_id, path)

        assert google.creates == 1
        assert google.people == []
        assert await _links(db_session, contact_id) == []

    async def test_a_link_saved_since_it_was_read_stops_the_create(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        """The push lock ends with each commit, so another push can finish
        between this one reading "no link" and creating the person."""
        google = _Google()

        async def other_push_finishes(*_: Any) -> dict[str, Any]:
            await _link_to_dead_person(db_session, contact_id)
            return {}

        with patch("worker._load_full_contact", side_effect=other_push_finishes):
            await _push(db_session, google, contact_id, path)

        assert google.creates == 0


class _CommitLostError(Exception):
    """The database failure the tests put after Google's answer."""
