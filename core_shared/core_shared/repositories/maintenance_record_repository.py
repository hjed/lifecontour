"""The gear item each Snipe-IT maintenance record is for, as its sync row says."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

# ``reference_data`` key of the gear item a maintenance record was last agreed
# to be for. Comparing it with the journal's list and the record's asset tells
# an item removed from the journal from a record moved to another asset.
RECORD_GEAR_ITEM_KEY: Final = "gear_item_id"

# ``reference_data`` key of the gear item the last pull found the record on. Its
# journal follows a move only once the pull's event is applied.
RECORD_PULLED_GEAR_ITEM_KEY: Final = "pulled_gear_item_id"


class MaintenanceRecordRepository:
    """Keep the gear item on ``snipeit_maintenance`` sync rows current.

    Args:
        connection: An async connection (backend) or session (workers).
    """

    def __init__(self, connection: AsyncConnection | AsyncSession) -> None:
        self._conn = connection

    async def list_journal_gear(self, journal_id: int, *, user_id: str) -> list[str]:
        """The gear items a maintenance journal lists, in order."""
        result = await self._conn.execute(
            text("""
                SELECT CAST(item.gear_item_id AS text)
                FROM journal_gear_maintenance_items item
                JOIN journals j ON j.id = item.journal_id
                WHERE item.journal_id = :journal_id
                  AND j.user_id = :user_id
                ORDER BY item.position, item.gear_item_id
            """),
            {"journal_id": journal_id, "user_id": user_id},
        )
        return list(result.scalars())

    async def remember_gear_items(
        self, asset_by_maintenance: Mapping[int, int], *, user_id: str, calendar_id: str
    ) -> int:
        """Record the gear item of each listed record whose row names none of its
        journal's gear.

        Only an item the journal lists is recorded. A record on other gear was
        moved in Snipe-IT, or its item was removed from the journal; its row
        keeps what it says until whichever it was is settled.

        Args:
            asset_by_maintenance: The Snipe-IT asset of each maintenance record.
            user_id: Owner of the records.
            calendar_id: The owner's synthetic maintenance calendar, which an
                import's journal link is on.

        Returns:
            How many rows were changed.
        """
        if not asset_by_maintenance:
            return 0
        result = await self._conn.execute(
            text("""
                WITH record AS (
                    SELECT m.id, m.external_id, m.internal_uuid,
                           asset.internal_uuid AS gear_item_id,
                           CASE WHEN m.reference_data IS JSON OBJECT
                                THEN m.reference_data::jsonb
                                ELSE '{}'::jsonb
                           END AS reference_data
                    FROM unnest(
                        CAST(:maintenance_ids AS bigint[]),
                        CAST(:asset_ids AS bigint[])
                    ) AS listed(maintenance_id, asset_id)
                    JOIN sync_metadata m
                      ON m.user_id = :user_id
                     AND m.integration_source = 'snipeit_maintenance'
                     AND m.external_id = 'snipeit_maint:' || listed.maintenance_id
                    JOIN sync_metadata asset
                      ON asset.user_id = :user_id
                     AND asset.integration_source = 'snipeit'
                     AND asset.external_id = CAST(listed.asset_id AS text)
                ),
                holder AS (
                    SELECT record.id, link.journal_id
                    FROM record
                    JOIN journal_external_event_links link
                      ON link.external_event_id = record.external_id
                     AND link.calendar_id = :calendar_id
                    UNION
                    SELECT record.id, alias.journal_id
                    FROM record
                    JOIN journal_merged_aliases alias
                      ON alias.user_id = :user_id
                     AND alias.integration_source = 'snipeit_maintenance'
                     AND alias.external_id = record.external_id
                    UNION
                    SELECT record.id, j.id
                    FROM record
                    JOIN journals j
                      ON CAST(j.id AS text) = record.internal_uuid
                     AND j.user_id = :user_id
                ),
                held AS (
                    SELECT holder.id, CAST(item.gear_item_id AS text) AS gear_item_id
                    FROM holder
                    JOIN journal_gear_maintenance_items item
                      ON item.journal_id = holder.journal_id
                )
                UPDATE sync_metadata m
                SET reference_data = (
                    CASE WHEN m.reference_data IS JSON OBJECT
                         THEN m.reference_data::jsonb
                         ELSE '{}'::jsonb
                    END || jsonb_build_object(CAST(:key AS text), record.gear_item_id)
                )::text
                FROM record
                WHERE m.id = record.id
                  AND EXISTS (
                      SELECT 1 FROM held
                      WHERE held.id = record.id
                        AND held.gear_item_id = record.gear_item_id
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM held
                      WHERE held.id = record.id
                        AND held.gear_item_id
                            = record.reference_data ->> CAST(:key AS text)
                  )
                RETURNING m.id
            """),
            {
                "maintenance_ids": list(asset_by_maintenance),
                "asset_ids": list(asset_by_maintenance.values()),
                "user_id": user_id,
                "calendar_id": UUID(calendar_id),
                "key": RECORD_GEAR_ITEM_KEY,
            },
        )
        return len(result.fetchall())
