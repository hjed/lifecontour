"""The gear item each Snipe-IT maintenance record is for, as its sync row says."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Final, Literal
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

# ``reference_data`` key naming the journal that listed the row's gear item. Only
# that journal can have removed it: one a merge gave the record to may never have
# had the item.
RECORD_LISTED_BY_KEY: Final = "listed_by_journal_id"

# ``reference_data`` key set while a record is being deleted from Snipe-IT because
# its item was removed. Left set, the delete may have happened without an answer.
RECORD_REMOVAL_STARTED_KEY: Final = "removal_started"

# ``reference_data`` key naming the journal whose edits a record held as an alias
# takes. One a merge absorbed has details from before the merge: until this names
# the journal now holding it, its row's base is not one that journal has agreed to.
RECORD_FOLLOWED_JOURNAL_KEY: Final = "followed_journal_id"

# How a journal holds a record: the one it was imported from, one it also answers
# for (``journal_merged_aliases``), or one it created.
type RecordHold = Literal["link", "alias", "pushed"]


@dataclass(frozen=True)
class HeldRecord:
    """A record a journal holds, with what its sync row says, if it has one."""

    external_id: str
    held_as: RecordHold
    version_hash: str | None
    reference_data: str | None


class MaintenanceRecordRepository:
    """Read a journal's maintenance records and the gear item each is for.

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

    async def list_gear_assets(
        self, journal_id: int, *, user_id: str
    ) -> list[tuple[str, str | None]]:
        """Each gear item a journal lists, in order, with its Snipe-IT asset id."""
        result = await self._conn.execute(
            text("""
                SELECT CAST(item.gear_item_id AS text) AS gear_item_id,
                       asset.external_id AS asset_id
                FROM journal_gear_maintenance_items item
                JOIN journals j ON j.id = item.journal_id
                LEFT JOIN sync_metadata asset
                  ON asset.user_id = j.user_id
                 AND asset.integration_source = 'snipeit'
                 AND asset.internal_uuid = CAST(item.gear_item_id AS text)
                WHERE item.journal_id = :journal_id
                  AND j.user_id = :user_id
                ORDER BY item.position, item.gear_item_id
            """),
            {"journal_id": journal_id, "user_id": user_id},
        )
        return [(row.gear_item_id, row.asset_id) for row in result]

    async def find_asset_gear(self, asset_id: int, *, user_id: str) -> str | None:
        """The gear item synced from a Snipe-IT asset."""
        gear_item_id: str | None = await self._conn.scalar(
            text("""
                SELECT internal_uuid
                FROM sync_metadata
                WHERE user_id = :user_id
                  AND integration_source = 'snipeit'
                  AND external_id = CAST(:asset_id AS text)
            """),
            {"user_id": user_id, "asset_id": str(asset_id)},
        )
        return gear_item_id

    async def is_gear_removed(
        self, gear_item_id: str, journal_id: int, *, user_id: str
    ) -> bool:
        """Whether a live journal does not list an item the user still has."""
        found = await self._conn.scalar(
            text("""
                SELECT 1
                FROM journals j
                JOIN gear_items g ON g.user_id = j.user_id
                WHERE j.id = :journal_id
                  AND j.user_id = :user_id
                  AND CAST(g.id AS text) = :gear_item_id
                  AND NOT EXISTS (
                      SELECT 1 FROM journal_gear_maintenance_items item
                      WHERE item.journal_id = j.id AND item.gear_item_id = g.id
                  )
            """),
            {
                "gear_item_id": gear_item_id,
                "journal_id": journal_id,
                "user_id": user_id,
            },
        )
        return found is not None

    async def note_listed_gear(
        self, external_id: str, gear_item_id: str, journal_id: int, *, user_id: str
    ) -> None:
        """Record the gear item a record is for, if the journal lists it."""
        await self._conn.execute(
            text("""
                UPDATE sync_metadata m
                SET reference_data = (
                    CASE WHEN m.reference_data IS JSON OBJECT
                         THEN m.reference_data::jsonb
                         ELSE '{}'::jsonb
                    END || jsonb_build_object(
                        CAST(:key AS text), CAST(:gear_item_id AS text),
                        CAST(:listed_by_key AS text), item.journal_id
                    )
                )::text
                FROM journal_gear_maintenance_items item
                JOIN journals j ON j.id = item.journal_id
                WHERE m.user_id = :user_id
                  AND m.integration_source = 'snipeit_maintenance'
                  AND m.external_id = :external_id
                  AND j.user_id = m.user_id
                  AND item.journal_id = :journal_id
                  AND CAST(item.gear_item_id AS text) = :gear_item_id
            """),
            {
                "user_id": user_id,
                "external_id": external_id,
                "gear_item_id": gear_item_id,
                "journal_id": journal_id,
                "key": RECORD_GEAR_ITEM_KEY,
                "listed_by_key": RECORD_LISTED_BY_KEY,
            },
        )

    async def hand_over_listed_gear(
        self,
        from_journal_id: int,
        to_journal_id: int,
        gear_item_ids: Collection[UUID],
        *,
        user_id: str,
    ) -> None:
        """Have records of these items name the journal a merge moved them to."""
        await self._conn.execute(
            text("""
                UPDATE sync_metadata
                SET reference_data = (
                    reference_data::jsonb || jsonb_build_object(
                        CAST(:listed_by_key AS text), CAST(:to_journal_id AS integer)
                    )
                )::text
                WHERE user_id = :user_id
                  AND integration_source = 'snipeit_maintenance'
                  AND CASE WHEN reference_data IS JSON OBJECT
                           THEN reference_data::jsonb
                                    ->> CAST(:listed_by_key AS text) = :from_journal_id
                                AND reference_data::jsonb ->> CAST(:key AS text)
                                    = ANY(CAST(:gear_item_ids AS text[]))
                      END
            """),
            {
                "user_id": user_id,
                "from_journal_id": str(from_journal_id),
                "to_journal_id": to_journal_id,
                "gear_item_ids": [str(item) for item in gear_item_ids],
                "key": RECORD_GEAR_ITEM_KEY,
                "listed_by_key": RECORD_LISTED_BY_KEY,
            },
        )

    async def forget_listed_gear(
        self, journal_id: int, gear_item_ids: Collection[UUID], *, user_id: str
    ) -> None:
        """Stop records of these items naming a journal as having listed them.

        For items that left a journal without the user removing them.
        """
        await self._conn.execute(
            text("""
                UPDATE sync_metadata
                SET reference_data = (
                    reference_data::jsonb - CAST(:listed_by_key AS text)
                )::text
                WHERE user_id = :user_id
                  AND integration_source = 'snipeit_maintenance'
                  AND CASE WHEN reference_data IS JSON OBJECT
                           THEN reference_data::jsonb
                                    ->> CAST(:listed_by_key AS text) = :journal_id
                                AND reference_data::jsonb ->> CAST(:key AS text)
                                    = ANY(CAST(:gear_item_ids AS text[]))
                      END
            """),
            {
                "user_id": user_id,
                "journal_id": str(journal_id),
                "gear_item_ids": [str(item) for item in gear_item_ids],
                "key": RECORD_GEAR_ITEM_KEY,
                "listed_by_key": RECORD_LISTED_BY_KEY,
            },
        )

    async def release_record(
        self,
        external_id: str,
        *,
        user_id: str,
        calendar_id: str,
        heir: str | None = None,
    ) -> str | None:
        """Forget a record Snipe-IT no longer has, whichever journal holds it.

        When it is the one a journal was imported from, one of that journal's
        aliases becomes its link, keeping what identifies the import: ``heir``,
        or the oldest when ``heir`` is not one of them.

        Returns:
            The external id of the alias that became the link, if one did.
        """
        scope = {
            "external_id": external_id,
            "user_id": user_id,
        }
        await self._conn.execute(
            text("""
                DELETE FROM journal_merged_aliases
                WHERE user_id = :user_id
                  AND integration_source = 'snipeit_maintenance'
                  AND external_id = :external_id
            """),
            scope,
        )
        promoted: str | None = await self._conn.scalar(
            text("""
                WITH heir AS (
                    SELECT alias.id, alias.external_id, alias.journal_id
                    FROM journal_merged_aliases alias
                    JOIN journal_external_event_links link
                      ON link.journal_id = alias.journal_id
                     AND link.calendar_id = :calendar_id
                     AND link.external_event_id = :external_id
                    WHERE alias.user_id = :user_id
                      AND alias.integration_source = 'snipeit_maintenance'
                    ORDER BY alias.external_id = CAST(:heir AS text) DESC NULLS LAST,
                             alias.id
                    LIMIT 1
                ),
                relinked AS (
                    UPDATE journal_external_event_links link
                    SET external_event_id = heir.external_id,
                        external_version = NULL,
                        reference_data = NULL,
                        updated_at = now()
                    FROM heir
                    WHERE link.journal_id = heir.journal_id
                      AND link.calendar_id = :calendar_id
                    RETURNING heir.id
                )
                DELETE FROM journal_merged_aliases alias
                USING relinked
                WHERE alias.id = relinked.id
                RETURNING alias.external_id
            """),
            {**scope, "calendar_id": UUID(calendar_id), "heir": heir},
        )
        await self._conn.execute(
            text("""
                DELETE FROM journal_external_event_links
                WHERE calendar_id = :calendar_id
                  AND external_event_id = :external_id
            """),
            {"calendar_id": UUID(calendar_id), "external_id": external_id},
        )
        await self._conn.execute(
            text("""
                DELETE FROM sync_metadata
                WHERE user_id = :user_id
                  AND integration_source = 'snipeit_maintenance'
                  AND external_id = :external_id
            """),
            scope,
        )
        return promoted

    async def find_link(
        self, journal_id: int, *, user_id: str, calendar_id: str
    ) -> str | None:
        """The external id of the record a journal was imported from."""
        external_id: str | None = await self._conn.scalar(
            text("""
                SELECT link.external_event_id
                FROM journal_external_event_links link
                JOIN journals j ON j.id = link.journal_id
                WHERE link.journal_id = :journal_id
                  AND link.calendar_id = :calendar_id
                  AND j.user_id = :user_id
            """),
            {
                "journal_id": journal_id,
                "calendar_id": UUID(calendar_id),
                "user_id": user_id,
            },
        )
        return external_id

    async def find_named_journal(self, external_id: str, *, user_id: str) -> int | None:
        """The live journal a record's sync row names, if any."""
        journal_id: int | None = await self._conn.scalar(
            text("""
                SELECT j.id
                FROM sync_metadata m
                JOIN journals j
                  ON j.user_id = m.user_id
                 AND j.id = CASE WHEN m.internal_uuid ~ '^[0-9]+$'
                                 THEN CAST(m.internal_uuid AS bigint) END
                WHERE m.user_id = :user_id
                  AND m.integration_source = 'snipeit_maintenance'
                  AND m.external_id = :external_id
            """),
            {"user_id": user_id, "external_id": external_id},
        )
        return journal_id

    async def list_journal_records(
        self, journal_id: int, *, user_id: str, calendar_id: str
    ) -> list[HeldRecord]:
        """Every record a journal holds: its link, its aliases, then its pushes."""
        link = await self.find_link(
            journal_id, user_id=user_id, calendar_id=calendar_id
        )
        result = await self._conn.execute(
            text("""
                SELECT held.external_id, held.held_as,
                       m.version_hash, m.reference_data
                FROM (
                    SELECT CAST(:link AS text) AS external_id,
                           'link' AS held_as, 0 AS rank, 0 AS id
                    WHERE CAST(:link AS text) IS NOT NULL
                    UNION ALL
                    SELECT external_id, 'alias', 1, id
                    FROM journal_merged_aliases
                    WHERE journal_id = :journal_id
                      AND user_id = :user_id
                      AND integration_source = 'snipeit_maintenance'
                    UNION ALL
                    SELECT external_id, 'pushed', 2, id
                    FROM sync_metadata
                    WHERE user_id = :user_id
                      AND integration_source = 'snipeit_maintenance'
                      AND internal_uuid = CAST(:journal_id AS text)
                ) held
                LEFT JOIN sync_metadata m
                  ON m.user_id = :user_id
                 AND m.integration_source = 'snipeit_maintenance'
                 AND m.external_id = held.external_id
                ORDER BY held.rank, held.id
            """),
            {"journal_id": journal_id, "user_id": user_id, "link": link},
        )
        return [
            HeldRecord(
                row.external_id, row.held_as, row.version_hash, row.reference_data
            )
            for row in result
        ]

    async def remember_gear_items(
        self, asset_by_maintenance: Mapping[int, int], *, user_id: str, calendar_id: str
    ) -> int:
        """Record the gear item of each listed record whose row names none of its
        journal's gear, and that the journal lists it.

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
        # A merge holds its journals while it drops gear, so it is waited for
        # before their gear is read.
        await self._conn.execute(
            text("""
                SELECT j.id FROM journals j
                WHERE j.user_id = :user_id
                  AND EXISTS (
                      SELECT 1 FROM journal_gear_maintenance_items item
                      WHERE item.journal_id = j.id
                  )
                ORDER BY j.id
                FOR SHARE OF j
            """),
            {"user_id": user_id},
        )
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
                ),
                settled AS (
                    SELECT record.id, holder.journal_id,
                           record.reference_data,
                           (
                               SELECT held.gear_item_id FROM held
                               WHERE held.id = record.id
                                 AND held.gear_item_id IN (
                                     record.reference_data ->> CAST(:key AS text),
                                     record.gear_item_id
                                 )
                               ORDER BY held.gear_item_id
                                   = record.reference_data ->> CAST(:key AS text)
                                   DESC NULLS LAST
                               LIMIT 1
                           ) AS gear_item_id
                    FROM record
                    JOIN holder ON holder.id = record.id
                )
                UPDATE sync_metadata m
                SET reference_data = (
                    CASE WHEN m.reference_data IS JSON OBJECT
                         THEN m.reference_data::jsonb
                         ELSE '{}'::jsonb
                    END || jsonb_build_object(
                        CAST(:key AS text), settled.gear_item_id,
                        CAST(:listed_by_key AS text), settled.journal_id
                    )
                )::text
                FROM settled
                WHERE m.id = settled.id
                  AND settled.gear_item_id IS NOT NULL
                  AND (settled.reference_data ->> CAST(:key AS text),
                       settled.reference_data ->> CAST(:listed_by_key AS text))
                      IS DISTINCT FROM
                      (settled.gear_item_id, CAST(settled.journal_id AS text))
                RETURNING m.id
            """),
            {
                "maintenance_ids": list(asset_by_maintenance),
                "asset_ids": list(asset_by_maintenance.values()),
                "user_id": user_id,
                "calendar_id": UUID(calendar_id),
                "key": RECORD_GEAR_ITEM_KEY,
                "listed_by_key": RECORD_LISTED_BY_KEY,
            },
        )
        return len(result.fetchall())
