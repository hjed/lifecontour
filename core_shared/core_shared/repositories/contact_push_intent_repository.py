"""The one way in to ``contact_push_intents``: open and close a create."""

from __future__ import annotations

from datetime import timedelta
from enum import Enum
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
        """Remove the intent, telling whether its contact is still there."""
        result = await self._conn.execute(
            text("""
                DELETE FROM contact_push_intents
                WHERE id = :intent_id AND user_id = :user_id
                RETURNING contact_id
            """),
            {"intent_id": intent_id, "user_id": user_id},
        )
        row = result.fetchone()
        if row is None:
            return ClosedIntent.ALREADY_CLOSED
        if row.contact_id is None:
            return ClosedIntent.CONTACT_DELETED
        return ClosedIntent.CONTACT_WAITING
