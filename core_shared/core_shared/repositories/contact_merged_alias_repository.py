"""The one way in to ``contact_merged_aliases``: record, move and find aliases.

A contact merge records every external record the merged-away contact held
(see ``MergedContactAlias``). An importer that meets one of those records
again asks :meth:`ContactMergedAliasRepository.find_alias` before it creates a
contact, and routes the record to the contact that absorbed it. That is what
stops a sync undoing a contact merge, even after the record's link is gone.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession


@dataclass(frozen=True)
class ContactRecord:
    """An external record a contact is linked to, as ``sync_metadata`` names it."""

    integration_source: str
    external_id: str


@dataclass(frozen=True)
class MergedContactAlias:
    """An absorbed record and the contact that now answers for it."""

    contact_id: int
    user_id: str
    integration_source: str
    external_id: str
    merged_contact_id: int


_COLUMNS = "contact_id, user_id, integration_source, external_id, merged_contact_id"


class ContactMergedAliasRepository:
    """Read and write contact merged aliases.

    Args:
        connection: An async connection (backend) or session (workers).
    """

    def __init__(self, connection: AsyncConnection | AsyncSession) -> None:
        self._conn = connection

    async def find_alias(
        self, *, user_id: str, integration_source: str, external_id: str
    ) -> MergedContactAlias | None:
        """The alias for this record of ``user_id``'s, if a merge absorbed it."""
        result = await self._conn.execute(
            text(f"""
                SELECT {_COLUMNS}
                FROM contact_merged_aliases
                WHERE user_id = :user_id
                  AND integration_source = :integration_source
                  AND external_id = :external_id
            """),
            {
                "user_id": user_id,
                "integration_source": integration_source,
                "external_id": external_id,
            },
        )
        row = result.fetchone()
        return _to_alias(row) if row else None

    async def aliases_for_contact(self, contact_id: int) -> list[MergedContactAlias]:
        """Every alias a contact holds, oldest first."""
        result = await self._conn.execute(
            text(f"""
                SELECT {_COLUMNS}
                FROM contact_merged_aliases
                WHERE contact_id = :contact_id
                ORDER BY id
            """),
            {"contact_id": contact_id},
        )
        return [_to_alias(row) for row in result.fetchall()]

    async def record_aliases(
        self,
        *,
        contact_id: int,
        merged_contact_id: int,
        user_id: str,
        records: Sequence[ContactRecord],
    ) -> None:
        """Make ``contact_id`` answer for the ``records`` ``merged_contact_id`` held.

        A record already aliased keeps the contact it has: an alias is only
        ever re-pointed by merging that contact, never by a second record.
        """
        for record in records:
            await self._conn.execute(
                text("""
                    INSERT INTO contact_merged_aliases
                        (contact_id, user_id, integration_source, external_id,
                         merged_contact_id)
                    VALUES (:contact_id, :user_id, :integration_source,
                            :external_id, :merged_contact_id)
                    ON CONFLICT (user_id, integration_source, external_id)
                    DO NOTHING
                """),
                {
                    "contact_id": contact_id,
                    "user_id": user_id,
                    "integration_source": record.integration_source,
                    "external_id": record.external_id,
                    "merged_contact_id": merged_contact_id,
                },
            )

    async def repoint_aliases(
        self, *, source_contact_id: int, target_contact_id: int, user_id: str
    ) -> None:
        """Move a merged-away contact's aliases onto the contact absorbing it."""
        await self._conn.execute(
            text("""
                UPDATE contact_merged_aliases
                SET contact_id = :target_contact_id
                WHERE contact_id = :source_contact_id AND user_id = :user_id
            """),
            {
                "source_contact_id": source_contact_id,
                "target_contact_id": target_contact_id,
                "user_id": user_id,
            },
        )


def _to_alias(row: Row[Any]) -> MergedContactAlias:
    return MergedContactAlias(
        contact_id=row.contact_id,
        user_id=row.user_id,
        integration_source=row.integration_source,
        external_id=row.external_id,
        merged_contact_id=row.merged_contact_id,
    )
