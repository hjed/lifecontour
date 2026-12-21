"""Integration tests: one contact is created in Google at most once.

Creating a person and saving its link cannot share a transaction, so every
interruption between the two used to end in a second person, which the next
pull then imported as a new contact. Each person carries the id of the create
that made it, so the pull recognises one whose link was never saved.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httplib2
import pytest
import pytest_asyncio
from core_shared.repositories.contact_push_intent_repository import (
    ContactPushIntentRepository,
    PushedContent,
)
from core_shared.sync_base import SYNCED_ENTRIES_KEY, serialise_synced_entries
from core_shared.testing.seeding import seed_contact
from googleapiclient.errors import HttpError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from google_client import GoogleContactNotFoundError
from synced_entries import raw_synced_entries
from worker import (
    _load_full_contact,
    process_contact_event,
    push_local_contacts_to_google,
    sync_google_contacts,
)

pytestmark = pytest.mark.asyncio

OWNER = "1"
_ACCOUNT = "created-once@example.com"
_DEAD = "people/dead"


class _Google:
    """The people an account holds, through the client the worker calls."""

    def __init__(self) -> None:
        self.people: dict[str, dict[str, Any]] = {}
        self.creates = 0
        self.after_create: Any = None
        self.client = AsyncMock()
        self.client.create_contact.side_effect = self._create
        self.client.delete_contact.side_effect = self._delete
        self.client.get_person.side_effect = self._get
        self.client.update_contact.side_effect = self._update
        self.client.list_connections.side_effect = self._list
        self.client.get_client_data.side_effect = self._client_data
        self.client.list_contact_groups.return_value = {"contactGroups": []}

    async def _create(self, person: dict[str, Any]) -> dict[str, Any]:
        self.creates += 1
        name = f"people/new{self.creates}"
        self.people[name] = person
        if self.after_create:
            await self.after_create()
        return {"resourceName": name, "etag": "e1"}

    async def _delete(self, resource_name: str) -> None:
        self.people.pop(resource_name, None)

    async def _list(self, **_: Any) -> dict[str, Any]:
        listed = [
            {
                **{key: value for key, value in person.items() if key != "clientData"},
                "resourceName": name,
                "etag": "e1",
            }
            for name, person in self.people.items()
        ]
        return {"connections": listed, "nextSyncToken": "t"}

    async def _client_data(
        self, resource_names: Sequence[str]
    ) -> dict[str, list[dict[str, str]]]:
        return {n: self.people[n].get("clientData", []) for n in resource_names}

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
    """Push the contact as its event does, or as the periodic sync does.

    ``pull`` runs a whole contacts sync instead.
    """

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
        elif path == "pull":
            result = await sync_google_contacts(ctx, _ACCOUNT, OWNER, "full")
            assert result["status"] == "success"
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
        assert await _links(db_session, contact_id) == list(google.people)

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
            del google.people[resource_name]

        google.after_create = lose_next_commit
        google.client.delete_contact.side_effect = restore_commit

        await _interrupted_push(db_session, google, contact_id, path)
        assert db_session.commit == commit
        await _push(db_session, google, contact_id, path)

        assert len(google.people) == 1
        assert await _links(db_session, contact_id) == list(google.people)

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

        assert list(google.people) == ["people/new1"]
        assert await _links(db_session, contact_id) == list(google.people)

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
            await _delete_contact(db_session, contact_id)

        google.after_create = delete_contact

        await _push(db_session, google, contact_id, path)

        assert google.creates == 1
        assert google.people == {}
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


async def _imports(db_session: AsyncSession) -> list[tuple[str, str]]:
    """The contact changes the pull sent to the backend: type and person."""
    rows = await db_session.execute(
        text("""
            SELECT event_type, CAST(event_data AS jsonb)->>'external_id' AS person
            FROM outbox_events
            WHERE event_type IN ('contact.created', 'contact.updated')
              AND CAST(event_data AS jsonb)->>'external_id' LIKE 'people/%'
        """)
    )
    return [(row.event_type, row.person) for row in rows]


async def _delete_contact(db_session: AsyncSession, cid: int) -> None:
    await db_session.execute(text("DELETE FROM contacts WHERE id = :cid"), {"cid": cid})
    await db_session.commit()


class TestThePullSettlesAnUnfinishedCreate:
    async def _unanswered(self, db_session: AsyncSession, cid: int) -> _Google:
        google = _Google()
        google.after_create = _raising(TimeoutError())
        await _interrupted_push(db_session, google, cid, "event")
        assert await _links(db_session, cid) == []
        return google

    async def test_the_person_is_linked_to_its_contact(
        self, db_session: AsyncSession, contact_id: int
    ) -> None:
        google = await self._unanswered(db_session, contact_id)

        await _push(db_session, google, contact_id, "pull")

        assert await _links(db_session, contact_id) == ["people/new1"]
        assert await _imports(db_session) == [("contact.updated", "people/new1")]
        await _push(db_session, google, contact_id, "event")
        assert google.creates == 1

    async def test_edits_made_before_the_person_was_found_are_kept(
        self, db_session: AsyncSession, contact_id: int
    ) -> None:
        """The person holds what the create sent, which is older than the edit.

        The backend applies a version the link does not record, so the link
        must record this one, and count the contact as still owed a push.
        """
        google = await self._unanswered(db_session, contact_id)
        await db_session.execute(
            text(
                "UPDATE contacts SET updated_at = now() + interval '1 s' WHERE id = :cid"
            ),
            {"cid": contact_id},
        )
        await db_session.commit()

        await _push(db_session, google, contact_id, "pull")

        link = (
            await db_session.execute(
                text("""
                    SELECT sm.version_hash, sm.last_synced_at < c.updated_at AS owed
                    FROM sync_metadata sm JOIN contacts c ON c.id = sm.internal_id
                    WHERE c.id = :cid
                """),
                {"cid": contact_id},
            )
        ).one()
        assert (link.version_hash, link.owed) == ("e1", True)

    async def test_an_edit_made_while_the_create_was_built_is_still_owed(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        """The create sent what it read before the edit, however late it began."""
        await db_session.execute(
            text(
                "UPDATE contacts SET updated_at = now() - interval '2 s' WHERE id = :cid"
            ),
            {"cid": contact_id},
        )
        await db_session.commit()

        async def edited_once_read(session: AsyncSession, cid: int) -> Any:
            loaded = await _load_full_contact(session, cid)
            await session.execute(
                text(
                    "UPDATE contacts SET updated_at = now() - interval '1 s' "
                    "WHERE id = :cid"
                ),
                {"cid": cid},
            )
            return loaded

        google = _Google()
        google.after_create = _raising(TimeoutError())
        with patch("worker._load_full_contact", side_effect=edited_once_read):
            await _interrupted_push(db_session, google, contact_id, path)

        await _push(db_session, google, contact_id, "pull")

        owed = await db_session.scalar(
            text("""
                SELECT sm.last_synced_at < c.updated_at
                FROM sync_metadata sm JOIN contacts c ON c.id = sm.internal_id
                WHERE c.id = :cid
            """),
            {"cid": contact_id},
        )
        assert owed is True

    async def test_an_entry_added_in_google_before_the_person_was_found_is_kept(
        self, db_session: AsyncSession, contact_id: int
    ) -> None:
        """The base is what the create sent, so the phone is Google's own edit."""
        google = await self._unanswered(db_session, contact_id)
        sent = dict(google.people["people/new1"])
        google.people["people/new1"]["phoneNumbers"] = [{"value": "+61 400 000 000"}]

        await _push(db_session, google, contact_id, "pull")

        base = await db_session.scalar(
            text("""
                SELECT CAST(reference_data AS jsonb) -> :key
                FROM sync_metadata WHERE internal_id = :cid
            """),
            {"key": SYNCED_ENTRIES_KEY, "cid": contact_id},
        )
        assert base == serialise_synced_entries(raw_synced_entries(sent, None))

    async def test_a_contact_deleted_while_its_person_is_linked_leaves_nothing(
        self, db_session: AsyncSession, contact_id: int
    ) -> None:
        google = await self._unanswered(db_session, contact_id)

        find_creates = ContactPushIntentRepository.find_creates

        async def deleted_just_after(*args: Any, **kwargs: Any) -> Any:
            found = await find_creates(*args, **kwargs)
            await _delete_contact(db_session, contact_id)
            return found

        with patch.object(
            ContactPushIntentRepository, "find_creates", deleted_just_after
        ):
            await _push(db_session, google, contact_id, "pull")

        assert google.people == {}
        assert await _links(db_session, contact_id) == []
        assert await _imports(db_session) == []

    async def test_a_deleted_contacts_second_person_found_later_is_deleted_too(
        self, db_session: AsyncSession, contact_id: int
    ) -> None:
        google = await self._unanswered(db_session, contact_id)
        resent = dict(google.people["people/new1"])
        await _delete_contact(db_session, contact_id)
        await _push(db_session, google, contact_id, "pull")

        google.people["people/resent"] = resent
        await _push(db_session, google, contact_id, "pull")

        assert google.people == {}
        assert await _imports(db_session) == []

    async def test_a_pull_that_settles_a_running_create_leaves_one_person(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        """The HTTP library is still resending when the pull meets the first."""
        google = _Google()

        async def pull_finds_the_first_try() -> None:
            google.people["people/first"] = google.people.pop("people/new1")
            await _push(db_session, google, contact_id, "pull")
            google.people["people/new1"] = dict(google.people["people/first"])

        google.after_create = pull_finds_the_first_try

        await _push(db_session, google, contact_id, path)

        assert list(google.people) == ["people/first"]
        assert await _links(db_session, contact_id) == ["people/first"]

    async def test_a_second_person_from_one_create_is_deleted(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        """The HTTP library resends a create whose connection dropped."""
        google = _Google()

        async def also_store_the_first_try() -> None:
            google.people["people/resent"] = dict(google.people["people/new1"])

        google.after_create = also_store_the_first_try
        await _push(db_session, google, contact_id, path)

        await _push(db_session, google, contact_id, "pull")

        assert list(google.people) == ["people/new1"]
        assert await _links(db_session, contact_id) == ["people/new1"]
        assert ("contact.created", "people/resent") not in await _imports(db_session)

    async def test_a_second_person_found_after_its_contact_was_deleted_is_deleted(
        self, db_session: AsyncSession, contact_id: int, path: str
    ) -> None:
        """The create finished, and the contact's deletion removed its link."""
        google = _Google()
        resent: dict[str, Any] = {}

        async def resend_found_later() -> None:
            resent.update(google.people["people/new1"])

        google.after_create = resend_found_later
        await _push(db_session, google, contact_id, path)
        await db_session.execute(
            text("DELETE FROM sync_metadata WHERE internal_id = :cid"),
            {"cid": contact_id},
        )
        await _delete_contact(db_session, contact_id)
        google.people = {"people/resent": resent}

        await _push(db_session, google, contact_id, "pull")

        assert google.people == {}
        assert await _imports(db_session) == []

    async def test_the_person_of_a_contact_deleted_since_is_deleted(
        self, db_session: AsyncSession, contact_id: int
    ) -> None:
        google = await self._unanswered(db_session, contact_id)
        await _delete_contact(db_session, contact_id)

        await _push(db_session, google, contact_id, "pull")

        assert google.people == {}
        assert await _imports(db_session) == []

    async def test_a_person_that_replaced_the_linked_one_takes_its_link(
        self, db_session: AsyncSession, contact_id: int
    ) -> None:
        """Merging contacts in Google can leave a new person with our marker."""
        google = _Google()
        await _push(db_session, google, contact_id, "event")
        google.people = {"people/merged": google.people["people/new1"]}

        await _push(db_session, google, contact_id, "pull")

        assert list(google.people) == ["people/merged"]
        assert await _links(db_session, contact_id) == ["people/merged"]

    @pytest.mark.parametrize(
        "client_data",
        [
            [{"key": "contact-push-intent", "value": str(uuid4())}],
            [{"key": "contact-push-intent", "value": "7"}],
            [{"key": "another-app", "value": "7"}],
        ],
        ids=["another-installation", "unreadable", "another-app"],
    )
    async def test_a_marker_this_journal_did_not_write_is_an_ordinary_import(
        self,
        db_session: AsyncSession,
        contact_id: int,
        client_data: list[dict[str, str]],
    ) -> None:
        """A restored database must never delete people it does not remember."""
        google = _Google()
        await _push(db_session, google, contact_id, "event")
        google.people["people/other"] = {"clientData": client_data}

        await _push(db_session, google, contact_id, "pull")

        assert "people/other" in google.people
        assert ("contact.created", "people/other") in await _imports(db_session)

    async def test_a_failed_deletion_fails_the_sync_so_it_is_retried(
        self, db_session: AsyncSession, contact_id: int
    ) -> None:
        google = await self._unanswered(db_session, contact_id)
        await _delete_contact(db_session, contact_id)
        delete = google.client.delete_contact.side_effect
        google.client.delete_contact.side_effect = RuntimeError("unavailable")
        with pytest.raises(AssertionError):
            await _push(db_session, google, contact_id, "pull")

        google.client.delete_contact.side_effect = delete
        await _push(db_session, google, contact_id, "pull")

        assert google.people == {}


class TestClosingAnIntentHoldsItsContact:
    """A merge or deletion locks the contact first, then waits for the intent."""

    async def test_the_contact_cannot_be_merged_or_deleted_until_it_commits(
        self, async_engine: AsyncEngine
    ) -> None:
        async with async_engine.begin() as setup:
            cid = await seed_contact(setup, user_id=OWNER, first_name="Held")
            intent_id = await ContactPushIntentRepository(setup).open_intent(
                contact_id=cid,
                integration_source="google",
                user_id=OWNER,
                pushed=PushedContent(version=None, entries={}),
            )
        try:
            async with (
                async_engine.connect() as holder,
                async_engine.connect() as rival,
            ):
                await holder.begin()
                await rival.begin()
                try:
                    assert intent_id is not None
                    await ContactPushIntentRepository(holder).close_intent(
                        intent_id, user_id=OWNER
                    )
                    with pytest.raises(DBAPIError, match="could not obtain lock"):
                        await rival.execute(
                            text(
                                "SELECT id FROM contacts WHERE id = :cid "
                                "FOR UPDATE NOWAIT"
                            ),
                            {"cid": cid},
                        )
                finally:
                    await holder.rollback()
                    await rival.rollback()
        finally:
            async with async_engine.begin() as cleanup:
                await cleanup.execute(
                    text("DELETE FROM contact_push_intents WHERE contact_id = :cid"),
                    {"cid": cid},
                )
                await cleanup.execute(
                    text("DELETE FROM contacts WHERE id = :cid"), {"cid": cid}
                )


class _CommitLostError(Exception):
    """The database failure the tests put after Google's answer."""
