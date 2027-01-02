"""SQL implementation of the GearMaintenanceDataRepository.

A journal's GEAR_MAINTENANCE entry is its ``journal_gear_maintenance_data`` row;
the gear it lists is ``journal_gear_maintenance_items`` rows, in ``position``
order. The entry's own ``gear_item_id`` mirrors the first item, for a worker not
yet upgraded to read the items.
"""

import dataclasses
import json
from uuid import UUID

from core_shared.models.journals import GearMaintenanceData
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.models.repositories import GearMaintenanceDataRepository


class SqlGearMaintenanceDataRepository(GearMaintenanceDataRepository):
    """SQL implementation of GearMaintenanceDataRepository."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Initialize with database connection."""
        self.connection = connection

    async def find_by_journal_id(self, journal_id: int) -> GearMaintenanceData | None:
        """Find a journal's gear maintenance entry and the gear it lists."""
        query = text(
            """
            SELECT d.journal_id, d.maintenance_type, d.activity_types,
                   d.retirement_reason, d.created_at, d.updated_at,
                   ARRAY(
                       SELECT i.gear_item_id
                       FROM journal_gear_maintenance_items i
                       WHERE i.journal_id = d.journal_id
                       ORDER BY i.position, i.gear_item_id
                   ) AS gear_item_ids
            FROM journal_gear_maintenance_data d
            WHERE d.journal_id = :journal_id
            """
        )
        result = await self.connection.execute(query, {"journal_id": journal_id})
        row = result.fetchone()

        if not row:
            return None

        # Handle JSONB parsing for activity_types
        activity_types = row.activity_types
        if isinstance(activity_types, str):
            activity_types = json.loads(activity_types)

        return GearMaintenanceData(
            journal_id=row.journal_id,
            gear_item_ids=tuple(row.gear_item_ids),
            maintenance_type=row.maintenance_type,
            activity_types=activity_types,
            retirement_reason=row.retirement_reason,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def list_gear_item_ids(self, journal_id: int) -> tuple[UUID, ...]:
        """The gear items a journal's entry lists, in their order."""
        result = await self.connection.execute(
            text(
                """
                SELECT gear_item_id
                FROM journal_gear_maintenance_items
                WHERE journal_id = :journal_id
                ORDER BY position, gear_item_id
                """
            ),
            {"journal_id": journal_id},
        )
        return tuple(result.scalars())

    async def find_unknown_gear(
        self, journal_id: int, gear_item_ids: tuple[UUID, ...]
    ) -> tuple[UUID, ...]:
        """Which of the gear items the journal's owner does not have."""
        result = await self.connection.execute(
            text(
                """
                SELECT g.id
                FROM gear_items g
                JOIN journals j ON j.user_id = g.user_id
                WHERE j.id = :journal_id
                  AND g.id = ANY(:gear_item_ids)
                """
            ),
            {"journal_id": journal_id, "gear_item_ids": list(gear_item_ids)},
        )
        owned = set(result.scalars())
        return tuple(item for item in gear_item_ids if item not in owned)

    async def replace_gear_items(
        self, journal_id: int, gear_item_ids: tuple[UUID, ...]
    ) -> None:
        """Make an existing entry list exactly ``gear_item_ids``."""
        first = next(iter(gear_item_ids), None)
        await self.connection.execute(
            text(
                """
                UPDATE journal_gear_maintenance_data
                SET gear_item_id = :gear_item_id
                WHERE journal_id = :journal_id
                """
            ),
            {"journal_id": journal_id, "gear_item_id": first and str(first)},
        )
        await self._save_items(journal_id, gear_item_ids)

    async def save(self, data: GearMaintenanceData) -> GearMaintenanceData:
        """Save the entry with exactly ``data``'s gear items, in their order."""
        # Convert list to JSON string if needed for SQLAlchemy parameterized queries
        activity_types_json = (
            json.dumps(data.activity_types) if data.activity_types is not None else None
        )

        query = text(
            """
            INSERT INTO journal_gear_maintenance_data (
                journal_id, gear_item_id, maintenance_type, activity_types, retirement_reason, created_at, updated_at
            ) VALUES (
                :journal_id, :gear_item_id, :maintenance_type, CAST(:activity_types AS jsonb), :retirement_reason, COALESCE(:created_at, now()), COALESCE(:updated_at, now())
            )
            ON CONFLICT (journal_id) DO UPDATE SET
                gear_item_id = EXCLUDED.gear_item_id,
                maintenance_type = EXCLUDED.maintenance_type,
                activity_types = EXCLUDED.activity_types,
                retirement_reason = EXCLUDED.retirement_reason,
                updated_at = now()
            RETURNING created_at, updated_at, activity_types
            """
        )

        result = await self.connection.execute(
            query,
            {
                "journal_id": data.journal_id,
                "gear_item_id": str(data.gear_item_id) if data.gear_item_id else None,
                "maintenance_type": data.maintenance_type,
                "activity_types": activity_types_json,
                "retirement_reason": data.retirement_reason,
                "created_at": data.created_at,
                "updated_at": data.updated_at,
            },
        )
        row = result.fetchone()

        if not row:
            raise RuntimeError("Failed to save gear maintenance data")

        await self._save_items(data.journal_id, data.gear_item_ids)

        activity_types = row.activity_types
        if isinstance(activity_types, str):
            activity_types = json.loads(activity_types)

        return dataclasses.replace(
            data,
            created_at=row.created_at,
            updated_at=row.updated_at,
            activity_types=activity_types,
        )

    async def _save_items(
        self, journal_id: int | None, gear_item_ids: tuple[UUID, ...]
    ) -> None:
        params = {
            "journal_id": journal_id,
            "gear_item_ids": [str(item) for item in gear_item_ids],
        }
        await self.connection.execute(
            text(
                """
                DELETE FROM journal_gear_maintenance_items
                WHERE journal_id = :journal_id
                  AND NOT (gear_item_id = ANY(CAST(:gear_item_ids AS uuid[])))
                """
            ),
            params,
        )
        await self.connection.execute(
            text(
                """
                INSERT INTO journal_gear_maintenance_items (
                    journal_id, gear_item_id, position
                )
                SELECT :journal_id, listed.gear_item_id, listed.ordinality - 1
                FROM unnest(CAST(:gear_item_ids AS uuid[]))
                    WITH ORDINALITY AS listed(gear_item_id, ordinality)
                ON CONFLICT (journal_id, gear_item_id) DO UPDATE SET
                    position = EXCLUDED.position,
                    updated_at = now()
                WHERE journal_gear_maintenance_items.position <> EXCLUDED.position
                """
            ),
            params,
        )

    async def delete(self, journal_id: int) -> None:
        """Delete a journal's gear maintenance entry; its items cascade with it."""
        query = text(
            "DELETE FROM journal_gear_maintenance_data WHERE journal_id = :journal_id"
        )
        await self.connection.execute(query, {"journal_id": journal_id})
