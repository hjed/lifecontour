"""The one way in to ``contact_push_intents``: open and close a create."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

#: How long an unanswered create blocks another. By then a sync has had many
#: chances to find the record it made, so there most likely is none.
PUSH_INTENT_EXPIRY = timedelta(hours=24)


class ClosedIntent(Enum):
    """What closing an intent found."""

    CONTACT_WAITING = "contact_waiting"
    CONTACT_DELETED = "contact_deleted"
    ALREADY_CLOSED = "already_closed"


@dataclass(frozen=True)
class PushedContent:
    """What a create sent: the contact's version, and its entries as keyed there.

    ``version`` is the contact's ``updated_at`` the create was built from: an
    edit after it is still owed a push.
    """

    version: datetime | None
    entries: Mapping[str, Any]


@dataclass(frozen=True)
class KnownCreate:
    """A create this database remembers, finished or not.

    ``contact_id`` is ``None`` when the contact was deleted since.
    """

    contact_id: int | None
    finished: bool
    pushed: PushedContent


class ContactPushIntentRepository:
    """Open and close push intents (see ``ContactPushIntent``)."""

    def __init__(self, connection: AsyncConnection | AsyncSession) -> None:
        self._conn = connection

    async def open_intent(
        self,
        *,
        contact_id: int,
        integration_source: str,
        user_id: str,
        pushed: PushedContent,
    ) -> UUID | None:
        """Claim the creation of ``user_id``'s contact in ``integration_source``.

        The caller must commit before it calls the service. Returns ``None``
        when another create is open, or the contact no longer exists. An intent
        older than ``PUSH_INTENT_EXPIRY`` is taken over, keeping its id, with
        what the new create sends.
        """
        result = await self._conn.execute(
            text("""
                INSERT INTO contact_push_intents
                    (user_id, contact_id, integration_source,
                     pushed_version, pushed_entries)
                SELECT user_id, id, :integration_source,
                       :pushed_version, CAST(:pushed_entries AS jsonb)
                FROM contacts
                WHERE id = :contact_id AND user_id = :user_id
                ON CONFLICT (contact_id, integration_source) WHERE closed_at IS NULL
                DO UPDATE SET created_at = now(),
                              pushed_version = EXCLUDED.pushed_version,
                              pushed_entries = EXCLUDED.pushed_entries
                WHERE contact_push_intents.created_at < now() - CAST(:expiry AS interval)
                RETURNING id
            """),
            {
                "contact_id": contact_id,
                "integration_source": integration_source,
                "user_id": user_id,
                "pushed_version": pushed.version,
                "pushed_entries": json.dumps(pushed.entries),
                "expiry": PUSH_INTENT_EXPIRY,
            },
        )
        intent_id: UUID | None = result.scalar_one_or_none()
        return intent_id

    async def close_intent(self, intent_id: UUID, *, user_id: str) -> ClosedIntent:
        """Close the intent, telling whether its contact is still there.

        The contact is locked first, as a merge or a deletion locks it before
        the intent: until the caller commits, the contact can be neither merged
        nor deleted, so a link saved meanwhile is not left on a contact that is
        going. The intent of a deleted contact stays open: the create may have
        made a second record, and nothing else would tell that nobody wants it.
        """
        params = {"intent_id": intent_id, "user_id": user_id}
        await self._conn.execute(
            text("""
                SELECT 1
                FROM contacts
                WHERE user_id = :user_id
                  AND id = (
                      SELECT contact_id FROM contact_push_intents
                      WHERE id = :intent_id AND user_id = :user_id
                  )
                FOR KEY SHARE
            """),
            params,
        )
        result = await self._conn.execute(
            text("""
                SELECT contact_id, closed_at
                FROM contact_push_intents
                WHERE id = :intent_id AND user_id = :user_id
                FOR UPDATE
            """),
            params,
        )
        row = result.fetchone()
        if row is None or (row.contact_id is not None and row.closed_at is not None):
            return ClosedIntent.ALREADY_CLOSED
        if row.contact_id is None:
            return ClosedIntent.CONTACT_DELETED
        await self._conn.execute(
            text("""
                UPDATE contact_push_intents
                SET closed_at = now()
                WHERE id = :intent_id AND user_id = :user_id
            """),
            params,
        )
        return ClosedIntent.CONTACT_WAITING

    async def find_creates(
        self, intent_ids: Sequence[UUID], *, integration_source: str, user_id: str
    ) -> dict[UUID, KnownCreate]:
        """The creates among ``intent_ids`` that ``user_id``'s data remembers."""
        result = await self._conn.execute(
            text("""
                SELECT id, contact_id, closed_at IS NOT NULL AS finished,
                       pushed_version, pushed_entries
                FROM contact_push_intents
                WHERE user_id = :user_id
                  AND integration_source = :integration_source
                  AND id = ANY(:intent_ids)
            """),
            {
                "user_id": user_id,
                "integration_source": integration_source,
                "intent_ids": list(intent_ids),
            },
        )
        return {
            row.id: KnownCreate(
                row.contact_id,
                row.finished,
                PushedContent(row.pushed_version, row.pushed_entries),
            )
            for row in result.fetchall()
        }
