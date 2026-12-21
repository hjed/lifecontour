"""Integration tests: a push goes to a merged contact's primary Google person.

A merge can leave a contact with its own Google link (primary) and links moved
from the merged-away contact (secondary, ``merged_from_contact_id`` set). The
moved rows are often older. Every push targets the primary; a secondary is
only ever pushed to when no primary is left, and a secondary whose person
Google deleted is dropped in favour of the contact's next link rather than
recreated, so the contact never gains a second Google person.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from core_shared.testing.seeding import seed_contact
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from google_client import GoogleContactNotFoundError
from worker import process_contact_event, push_contacts_to_google

OWNER = "1"
MERGED_AWAY_ID = 626_262
_ACCOUNT = "secondary-links@example.com"


def _ctx(db_session: AsyncSession) -> dict[str, Any]:
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield db_session

    return {"session_factory": factory, "job_id": "evt-secondary-links"}


def _client(*, gone: frozenset[str] = frozenset()) -> AsyncMock:
    """A Google client where the people named in ``gone`` were deleted."""

    async def get_person(resource_name: str) -> dict[str, Any]:
        if resource_name in gone:
            raise GoogleContactNotFoundError(resource_name)
        return {"resourceName": resource_name, "etag": f"{resource_name}-etag"}

    async def update_contact(
        resource_name: str,
        contact_data: dict[str, Any],
        etag: str | None = None,
        rebase: Any = None,
    ) -> dict[str, Any]:
        if resource_name in gone:
            raise GoogleContactNotFoundError(resource_name)
        return {"resourceName": resource_name, "etag": f"{resource_name}-new"}

    client = AsyncMock()
    client.get_person.side_effect = get_person
    client.update_contact.side_effect = update_contact
    client.create_contact.return_value = {
        "resourceName": "people/recreated",
        "etag": "recreated-etag",
    }
    client.list_contact_groups.return_value = {"contactGroups": []}
    return client


async def _contact_with_links(
    db_session: AsyncSession, links: list[tuple[str, int | None]]
) -> int:
    """A contact holding ``links`` (external id, merged-from), inserted in order."""
    contact_id = await seed_contact(db_session, user_id=OWNER, first_name="Merged")
    for external_id, merged_from in links:
        await db_session.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, internal_id, integration_source, external_id,
                     version_hash, sync_status, last_synced_at,
                     internal_entity_type, external_entity_type,
                     merged_from_contact_id)
                VALUES (:uid, :cid, 'google', :ext, 'old-etag', 'success',
                        NOW() - interval '30 days', 'contact', 'person',
                        :merged_from)
            """),
            {
                "uid": OWNER,
                "cid": contact_id,
                "ext": external_id,
                "merged_from": merged_from,
            },
        )
    await db_session.flush()
    return contact_id


async def _links(db_session: AsyncSession, contact_id: int) -> list[tuple[str, bool]]:
    """The contact's Google links as (external id, is secondary), oldest first."""
    result = await db_session.execute(
        text("""
            SELECT external_id, merged_from_contact_id IS NOT NULL AS secondary
            FROM sync_metadata
            WHERE integration_source = 'google' AND internal_id = :cid
            ORDER BY id
        """),
        {"cid": contact_id},
    )
    return [(row.external_id, row.secondary) for row in result.fetchall()]


async def _push_by_cron(
    db_session: AsyncSession, client: AsyncMock, contact_id: int
) -> dict[str, Any]:
    return await push_contacts_to_google(
        session=db_session,
        client=client,
        contacts=[{"id": contact_id, "sync_action": "create"}],
        google_account_email=_ACCOUNT,
        group_name_to_resource={},
        user_id=OWNER,
    )


async def _push_by_event(
    db_session: AsyncSession, client: AsyncMock, contact_id: int
) -> dict[str, Any]:
    await db_session.execute(
        text("""
            INSERT INTO user_google_auth (
                user_id, google_account_email,
                encrypted_access_token, encrypted_refresh_token,
                expires_at, created_at, updated_at
            ) VALUES (:uid, :email, :token, :refresh, NOW(), NOW(), NOW())
            ON CONFLICT (user_id, google_account_email) DO NOTHING
        """),
        {"uid": OWNER, "email": _ACCOUNT, "token": b"x", "refresh": b"y"},
    )
    with (
        patch("worker.GoogleAuthService"),
        patch("worker.GoogleAPIClient", return_value=client),
    ):
        return await process_contact_event(
            ctx=_ctx(db_session),
            event_type="ContactUpdated",
            event_data={
                "user_id": OWNER,
                "contact_id": contact_id,
                "changed_fields": {},
            },
        )


def _updated(client: AsyncMock) -> list[str]:
    return [
        call.kwargs["resource_name"] for call in client.update_contact.call_args_list
    ]


@pytest.mark.asyncio
class TestPushTargetsThePrimaryPerson:
    async def test_the_cron_push_updates_the_primary_not_the_older_secondary(
        self, db_session: AsyncSession
    ) -> None:
        contact_id = await _contact_with_links(
            db_session, [("people/moved", MERGED_AWAY_ID), ("people/own", None)]
        )
        client = _client()

        metrics = await _push_by_cron(db_session, client, contact_id)

        assert (metrics["updated_count"], metrics["created_count"]) == (1, 0)
        assert _updated(client) == ["people/own"]
        client.create_contact.assert_not_called()

    async def test_the_event_push_updates_the_primary_not_the_older_secondary(
        self, db_session: AsyncSession
    ) -> None:
        contact_id = await _contact_with_links(
            db_session, [("people/moved", MERGED_AWAY_ID), ("people/own", None)]
        )
        client = _client()

        result = await _push_by_event(db_session, client, contact_id)

        assert result["results"] == [
            {"status": "updated", "resource_name": "people/own"}
        ]
        assert _updated(client) == ["people/own"]


@pytest.mark.asyncio
class TestASecondaryGoneFromGoogle:
    async def test_is_dropped_and_the_next_link_updated_instead(
        self, db_session: AsyncSession
    ) -> None:
        """No primary left: the first secondary is gone, the second is live."""
        contact_id = await _contact_with_links(
            db_session,
            [("people/gone", MERGED_AWAY_ID), ("people/live", MERGED_AWAY_ID)],
        )
        client = _client(gone=frozenset({"people/gone"}))

        metrics = await _push_by_cron(db_session, client, contact_id)

        assert (metrics["updated_count"], metrics["created_count"]) == (1, 0)
        assert metrics["error_count"] == 0
        client.create_contact.assert_not_called()
        assert await _links(db_session, contact_id) == [("people/live", True)]

    async def test_is_recreated_as_the_primary_when_it_was_the_last_link(
        self, db_session: AsyncSession
    ) -> None:
        contact_id = await _contact_with_links(
            db_session, [("people/gone", MERGED_AWAY_ID)]
        )
        client = _client(gone=frozenset({"people/gone"}))

        result = await _push_by_event(db_session, client, contact_id)

        assert result["results"] == [
            {"status": "recreated", "resource_name": "people/recreated"}
        ]
        assert await _links(db_session, contact_id) == [("people/recreated", False)]
