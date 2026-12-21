"""Which contact already answers for an external record, asked before creating one.

Every inbound contact path asks :class:`ContactIdentityResolver` first, and only
an :class:`Unknown` record may become a new contact. That is what makes a merge
final: a merged-away record is still linked, or still aliased, to the contact
that absorbed it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from core_shared.models.sync_metadata import PRIMARY_LINK_FIRST


@dataclass(frozen=True)
class PrimaryLink:
    """The contact's own record: the source's changes apply in full."""

    contact_id: int


@dataclass(frozen=True)
class SecondaryLink:
    """A record a merge moved in, still linked: it may only fill empty fields."""

    contact_id: int


@dataclass(frozen=True)
class Aliased:
    """A record a merge absorbed, no longer linked: it may only fill empty fields."""

    contact_id: int


@dataclass(frozen=True)
class Unknown:
    """No contact answers for the record."""


ContactOwnership = PrimaryLink | SecondaryLink | Aliased | Unknown


class ContactIdentityResolver:
    """Finds the contact that answers for an external record.

    Args:
        connection: An async connection (backend, Immich) or session (Google).
    """

    def __init__(self, connection: AsyncConnection | AsyncSession) -> None:
        self._conn = connection

    async def resolve(
        self, *, user_id: str, integration_source: str, external_id: str
    ) -> ContactOwnership:
        """Which of ``user_id``'s contacts answers for one record."""
        owners = await self.resolve_many(
            user_id=user_id,
            integration_source=integration_source,
            external_ids=[external_id],
        )
        return owners[external_id]

    async def resolve_many(
        self, *, user_id: str, integration_source: str, external_ids: Sequence[str]
    ) -> dict[str, ContactOwnership]:
        """The answer for every one of ``external_ids``.

        Links and aliases are read in one statement, so a merge committing
        meanwhile cannot hide a record between the two. A link wins over an
        alias. A secondary standing in for a missing primary is the primary:
        pushes go to it, so its edits must come back.
        """
        owners: dict[str, ContactOwnership] = dict.fromkeys(external_ids, Unknown())
        if not owners:
            return owners
        result = await self._conn.execute(
            text(f"""
                SELECT link.external_id, link.internal_id AS contact_id,
                       CASE
                           WHEN link.merged_from_contact_id IS NOT NULL
                                AND link.id <> (
                                    SELECT id
                                    FROM sync_metadata
                                    WHERE user_id = link.user_id
                                      AND integration_source = link.integration_source
                                      AND internal_id = link.internal_id
                                    ORDER BY {PRIMARY_LINK_FIRST}
                                    LIMIT 1
                                )
                           THEN 'secondary'
                           ELSE 'primary'
                       END AS ownership
                FROM sync_metadata link
                WHERE link.user_id = :user_id
                  AND link.integration_source = :integration_source
                  AND link.external_id = ANY(:external_ids)
                  AND link.internal_id IS NOT NULL
                UNION ALL
                SELECT alias.external_id, alias.contact_id, 'alias'
                FROM contact_merged_aliases alias
                WHERE alias.user_id = :user_id
                  AND alias.integration_source = :integration_source
                  AND alias.external_id = ANY(:external_ids)
            """),
            {
                "user_id": user_id,
                "integration_source": integration_source,
                "external_ids": list(owners),
            },
        )
        for row in result.fetchall():
            owner = _to_ownership(row)
            if isinstance(owner, Aliased) and owners[row.external_id] != Unknown():
                continue
            owners[row.external_id] = owner
        return owners


def _to_ownership(row: Row[Any]) -> ContactOwnership:
    match row.ownership:
        case "primary":
            return PrimaryLink(row.contact_id)
        case "secondary":
            return SecondaryLink(row.contact_id)
        case "alias":
            return Aliased(row.contact_id)
        case other:
            raise ValueError(f"Unexpected contact ownership: {other!r}")
