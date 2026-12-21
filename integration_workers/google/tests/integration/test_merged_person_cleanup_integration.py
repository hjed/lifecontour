"""Integration tests: people a merge or a deletion leaves behind in Google go.

A merge keeps the merged-away person as the survivor's secondary link until
Google confirms its deletion. Whatever is still linked, or still reported by
Google, must never turn into a contact again.
"""

import contextlib
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from core_shared.testing.seeding import seed_contact
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from worker import process_contact_event, sync_google_contacts

OWNER = "1"
MERGED_AWAY_ID = 737_373
_ACCOUNT = "merged-cleanup@example.com"


def _client(
    *, undeletable: Sequence[str] = (), pulled: Sequence[dict[str, Any]] = ()
) -> AsyncMock:
    """A Google client that fails to delete ``undeletable`` and lists ``pulled``."""

    async def delete_contact(resource_name: str) -> None:
        if resource_name in undeletable:
            raise RuntimeError("Google is unavailable")

    client = AsyncMock()
    client.delete_contact.side_effect = delete_contact
    client.list_connections.return_value = {
        "connections": list(pulled),
        "nextSyncToken": "token-1",
    }
    client.list_contact_groups.return_value = {"contactGroups": []}
    client.get_client_data.return_value = {}
    return client


def _deleted_people(client: AsyncMock) -> list[str]:
    return [c.kwargs["resource_name"] for c in client.delete_contact.await_args_list]


async def _contact_linked_to(
    db_session: AsyncSession, links: dict[str, int | None]
) -> int:
    """A synced contact holding ``links``: external id to merged-from contact."""
    contact_id = await seed_contact(db_session, user_id=OWNER, first_name="Kept")
    for external_id, merged_from in links.items():
        await db_session.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, internal_id, integration_source, external_id,
                     version_hash, sync_status, last_synced_at,
                     internal_entity_type, external_entity_type,
                     merged_from_contact_id)
                VALUES (:uid, :cid, 'google', :ext, 'etag', 'success',
                        NOW() + interval '1 hour', 'contact', 'person', :merged)
            """),
            {
                "uid": OWNER,
                "cid": contact_id,
                "ext": external_id,
                "merged": merged_from,
            },
        )
    await db_session.commit()
    return contact_id


async def _linked_people(db_session: AsyncSession) -> set[str]:
    rows = await db_session.execute(
        text("SELECT external_id FROM sync_metadata WHERE user_id = :uid"),
        {"uid": OWNER},
    )
    return {row.external_id for row in rows}


async def _connect(db_session: AsyncSession, account: str) -> None:
    await db_session.execute(
        text("""
            INSERT INTO user_google_auth (
                user_id, google_account_email,
                encrypted_access_token, encrypted_refresh_token,
                expires_at, created_at, updated_at
            ) VALUES (:uid, :email, :token, :token, NOW(), NOW(), NOW())
        """),
        {"uid": OWNER, "email": account, "token": b"x"},
    )
    await db_session.commit()


@pytest_asyncio.fixture
async def _connected(db_session: AsyncSession) -> None:
    await _connect(db_session, _ACCOUNT)


async def _run(
    db_session: AsyncSession,
    client: AsyncMock,
    event: tuple[str, dict[str, Any]] | None,
    *,
    others: dict[str, AsyncMock] | None = None,
) -> None:
    """Handle one contact event, or with none, run a contacts sync.

    ``others`` gives another connected account its own client.
    """
    clients = {_ACCOUNT: client, **(others or {})}

    def client_for(*, google_account_email: str, **_: Any) -> AsyncMock:
        return clients[google_account_email]

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield db_session

    ctx = {"session_factory": factory, "job_id": "merged-cleanup"}
    with (
        patch("worker.GoogleAuthService"),
        patch("worker.GoogleAPIClient", side_effect=client_for),
    ):
        if event is None:
            await sync_google_contacts(
                ctx=ctx, google_account_email=_ACCOUNT, user_id=OWNER, sync_type="full"
            )
        else:
            await process_contact_event(
                ctx=ctx, event_type=event[0], event_data={"user_id": OWNER, **event[1]}
            )


def _merged(contact_id: int) -> tuple[str, dict[str, Any]]:
    return "ContactMerged", {
        "survivor_contact_id": contact_id,
        "source_contact_id": MERGED_AWAY_ID,
        "external_collisions": [
            {
                "external_system": "google",
                "external_entity_type": "person",
                "source_external_id": "people/away",
                "survivor_external_id": "people/own",
            }
        ],
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("_connected")
class TestMergedPersonCleanup:
    async def test_the_link_goes_once_google_deleted_the_person(
        self, db_session: AsyncSession
    ) -> None:
        contact_id = await _contact_linked_to(
            db_session, {"people/away": MERGED_AWAY_ID, "people/own": None}
        )
        client = _client()

        await _run(db_session, client, _merged(contact_id))

        assert _deleted_people(client) == ["people/away"]
        assert await _linked_people(db_session) == {"people/own"}

    async def test_the_next_sync_retries_a_deletion_that_failed(
        self, db_session: AsyncSession
    ) -> None:
        contact_id = await _contact_linked_to(
            db_session, {"people/away": MERGED_AWAY_ID, "people/own": None}
        )

        with pytest.raises(RuntimeError):
            await _run(
                db_session, _client(undeletable=["people/away"]), _merged(contact_id)
            )
        assert await _linked_people(db_session) == {"people/away", "people/own"}

        client = _client()
        await _run(db_session, client, None)

        assert _deleted_people(client) == ["people/away"]
        assert await _linked_people(db_session) == {"people/own"}

    async def test_one_person_google_will_not_delete_stops_nothing_else(
        self, db_session: AsyncSession
    ) -> None:
        await _contact_linked_to(
            db_session,
            {
                "people/stuck": MERGED_AWAY_ID,
                "people/away": MERGED_AWAY_ID,
                "people/own": None,
            },
        )
        client = _client(undeletable=["people/stuck"])

        await _run(db_session, client, None)

        assert await _linked_people(db_session) == {"people/stuck", "people/own"}
        client.list_connections.assert_awaited()

    @pytest.mark.parametrize("trigger", ["sync", "merge", "delete"])
    async def test_the_link_outlives_an_account_that_failed_to_delete(
        self, db_session: AsyncSession, trigger: str
    ) -> None:
        """Google answers "not found" in an account that never had the person,
        so one account's success says nothing about the other's."""
        other = "other-account@example.com"
        await _connect(db_session, other)
        contact_id = await _contact_linked_to(
            db_session, {"people/away": MERGED_AWAY_ID, "people/own": None}
        )
        event = {
            "sync": None,
            "merge": _merged(contact_id),
            "delete": ("ContactDeleted", {"contact_id": contact_id}),
        }[trigger]
        failing = _client(undeletable=["people/away"])

        with contextlib.suppress(RuntimeError):
            await _run(db_session, _client(), event, others={other: failing})
        # What a crash or a closed session would leave behind.
        await db_session.rollback()

        assert "people/away" in _deleted_people(failing)
        assert "people/away" in await _linked_people(db_session)

        # A failed deletion of the contact itself is retried by its own event.
        retry = event if trigger == "delete" else None
        recovered = _client()
        await _run(db_session, _client(), retry, others={other: recovered})

        assert _deleted_people(recovered) == ["people/away"]
        assert "people/away" not in await _linked_people(db_session)

    async def test_a_secondary_standing_in_for_the_primary_is_kept(
        self, db_session: AsyncSession
    ) -> None:
        """It is the contact's only person in Google."""
        await _contact_linked_to(db_session, {"people/away": MERGED_AWAY_ID})
        client = _client()

        await _run(db_session, client, None)

        assert _deleted_people(client) == []
        assert await _linked_people(db_session) == {"people/away"}

    async def test_deleting_a_contact_deletes_every_person_it_is_linked_to(
        self, db_session: AsyncSession
    ) -> None:
        contact_id = await _contact_linked_to(
            db_session, {"people/away": MERGED_AWAY_ID, "people/own": None}
        )
        client = _client()

        await _run(db_session, client, ("ContactDeleted", {"contact_id": contact_id}))

        assert set(_deleted_people(client)) == {"people/away", "people/own"}
        assert await _linked_people(db_session) == set()

    async def test_a_person_google_reports_deleted_is_not_imported(
        self, db_session: AsyncSession
    ) -> None:
        """It comes back with no fields, and would import as "Unknown"."""
        await _contact_linked_to(db_session, {"people/own": None})
        gone = {"metadata": {"deleted": True}, "etag": "gone"}

        await _run(
            db_session,
            _client(
                pulled=[
                    {"resourceName": "people/own", **gone},
                    {"resourceName": "people/unlinked", **gone},
                    {
                        "resourceName": "people/live",
                        "etag": "e",
                        "names": [{"givenName": "Live"}],
                    },
                ]
            ),
            None,
        )

        events = await db_session.execute(
            text("""
                SELECT event_data FROM outbox_events
                WHERE event_type LIKE 'contact.%'
                  AND CAST(event_data AS jsonb)->>'external_id' LIKE 'people/%'
                  AND CAST(event_data AS jsonb)->>'user_id' = :uid
            """),
            {"uid": OWNER},
        )
        sent = [str(row.event_data) for row in events]
        assert len(sent) == 1
        assert "people/live" in sent[0]
