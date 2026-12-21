"""The one way in to ``contact_push_intents``: open and close a create."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Final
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


#: The ``reference_data`` key naming the intent that created a link's record.
CREATED_BY_INTENT_KEY: Final = "created_by_intent"


@dataclass(frozen=True)
class KnownCreate:
    """A create this database remembers, finished or not.

    ``contact_id`` is ``None`` when the contact was deleted before it finished.
    ``opened_at`` is when it began, for one that never finished.
    """

    contact_id: int | None
    opened_at: datetime | None = None


class ContactPushIntentRepository:
    """Open and close push intents (see ``ContactPushIntent``)."""

    def __init__(self, connection: AsyncConnection | AsyncSession) -> None:
        self._conn = connection

    async def open_intent(
        self, *, contact_id: int, integration_source: str, user_id: str
    ) -> UUID | None:
        """Claim the creation of ``user_id``'s contact in ``integration_source``.

        The caller must commit before it calls the service. Returns ``None``
        when another create is open, or the contact no longer exists. An intent
        older than ``PUSH_INTENT_EXPIRY`` is taken over, keeping its id.
        """
        result = await self._conn.execute(
            text("""
                INSERT INTO contact_push_intents
                    (user_id, contact_id, integration_source)
                SELECT user_id, id, :integration_source
                FROM contacts
                WHERE id = :contact_id AND user_id = :user_id
                ON CONFLICT (contact_id, integration_source)
                DO UPDATE SET created_at = now()
                WHERE contact_push_intents.created_at < now() - CAST(:expiry AS interval)
                RETURNING id
            """),
            {
                "contact_id": contact_id,
                "integration_source": integration_source,
                "user_id": user_id,
                "expiry": PUSH_INTENT_EXPIRY,
            },
        )
        intent_id: UUID | None = result.scalar_one_or_none()
        return intent_id

    async def close_intent(self, intent_id: UUID, *, user_id: str) -> ClosedIntent:
        """Remove the intent, telling whether its contact is still there.

        Until the caller commits, the contact cannot be deleted. The intent of
        a deleted contact stays: the create may have made a second record, and
        nothing else would tell that nobody wants it.
        """
        params = {"intent_id": intent_id, "user_id": user_id}
        result = await self._conn.execute(
            text("""
                SELECT contact_id
                FROM contact_push_intents
                WHERE id = :intent_id AND user_id = :user_id
                FOR UPDATE
            """),
            params,
        )
        row = result.fetchone()
        if row is None:
            return ClosedIntent.ALREADY_CLOSED
        if row.contact_id is None:
            return ClosedIntent.CONTACT_DELETED
        await self._conn.execute(
            text("""
                DELETE FROM contact_push_intents
                WHERE id = :intent_id AND user_id = :user_id
            """),
            params,
        )
        return ClosedIntent.CONTACT_WAITING

    async def find_creates(
        self, intent_ids: Sequence[UUID], *, integration_source: str, user_id: str
    ) -> dict[UUID, KnownCreate]:
        """The creates among ``intent_ids`` that ``user_id``'s data remembers.

        A finished one is remembered by the link it saved.
        """
        result = await self._conn.execute(
            text("""
                SELECT CAST(id AS text) AS intent_id, contact_id,
                       created_at AS opened_at
                FROM contact_push_intents
                WHERE user_id = :user_id
                  AND integration_source = :integration_source
                  AND CAST(id AS text) = ANY(:intent_ids)
                UNION ALL
                SELECT intent_id, internal_id, NULL
                FROM (
                    SELECT internal_id,
                           CASE WHEN reference_data IS JSON OBJECT
                                THEN reference_data::jsonb ->> :link_key
                           END AS intent_id
                    FROM sync_metadata
                    WHERE user_id = :user_id
                      AND integration_source = :integration_source
                      AND internal_id IS NOT NULL
                ) link
                WHERE intent_id = ANY(:intent_ids)
            """),
            {
                "user_id": user_id,
                "integration_source": integration_source,
                "intent_ids": [str(intent_id) for intent_id in intent_ids],
                "link_key": CREATED_BY_INTENT_KEY,
            },
        )
        return {
            UUID(row.intent_id): KnownCreate(row.contact_id, row.opened_at)
            for row in result.fetchall()
        }
