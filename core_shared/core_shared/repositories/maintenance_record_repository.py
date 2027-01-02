"""The gear item each Snipe-IT maintenance record is for, as its sync row says."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from core_shared.sync_base import parse_reference_data

# ``reference_data`` key of the gear item a maintenance record was last agreed
# to be for. Comparing it with the journal's list and the record's asset tells
# an item removed from the journal from a record moved to another asset.
RECORD_GEAR_ITEM_KEY: Final = "gear_item_id"

# ``external_identity`` of a followed record that left its bulk and is in none now.
_NO_BATCH: Final = ""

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

# ``reference_data`` key set on a record the app created, which its journal may hold as
# an alias. False on one a push found in Snipe-IT, which may have been entered by hand.
RECORD_CREATED_KEY: Final = "created_by_app"

# How a journal holds a record: the one it was imported from, one it also answers
# for (``journal_merged_aliases``), or one it created.
type RecordHold = Literal["link", "alias", "pushed"]


def record_gear_item(reference_data: str | None) -> str | None:
    """The gear item a maintenance's sync row says its record is for."""
    gear_item_id = parse_reference_data(reference_data).get(RECORD_GEAR_ITEM_KEY)
    return gear_item_id if isinstance(gear_item_id, str) else None


def followed_gear_item(
    reference_data: str | None, listed: Collection[str]
) -> str | None:
    """The gear item a journal listing ``listed`` last took its record to be for.

    A pull that moved the journal to another item could only send the move, not
    see it applied. Once the journal lists that item and not the one before, it
    was.
    """
    remembered = record_gear_item(reference_data)
    pulled = parse_reference_data(reference_data).get(RECORD_PULLED_GEAR_ITEM_KEY)
    if isinstance(pulled, str) and pulled in listed and remembered not in listed:
        return pulled
    return remembered


@dataclass(frozen=True)
class HeldRecord:
    """A record a journal holds, with what its sync row says, if it has one."""

    external_id: str
    held_as: RecordHold
    version_hash: str | None
    reference_data: str | None

    @property
    def listed_by(self) -> int | None:
        """The journal the sync row says listed the record's gear item."""
        journal_id = parse_reference_data(self.reference_data).get(RECORD_LISTED_BY_KEY)
        return journal_id if isinstance(journal_id, int) else None

    @property
    def created_by_app(self) -> bool:
        """Whether the app created the record, rather than imported it."""
        return self.held_as == "pushed" or (
            self.held_as == "alias"
            and parse_reference_data(self.reference_data).get(RECORD_CREATED_KEY)
            is True
        )

    @property
    def found_in_snipeit(self) -> bool:
        """Whether a push found the record in Snipe-IT rather than creating it."""
        return (
            parse_reference_data(self.reference_data).get(RECORD_CREATED_KEY) is False
        )

    def followed_gear_item(self, listed: Collection[str]) -> str | None:
        """See :func:`followed_gear_item`."""
        return followed_gear_item(self.reference_data, listed)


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

    async def list_claimed_gear(self, journal_id: int, *, user_id: str) -> list[str]:
        """Gear whose record a journal's push is creating, or may have created."""
        result = await self._conn.execute(
            text("""
                SELECT asset.internal_uuid
                FROM sync_metadata claim
                JOIN sync_metadata asset
                  ON asset.user_id = claim.user_id
                 AND asset.integration_source = 'snipeit'
                 AND asset.external_id =
                     CASE WHEN claim.reference_data IS JSON OBJECT
                          THEN claim.reference_data::jsonb ->> 'asset_id' END
                WHERE claim.user_id = :user_id
                  AND claim.integration_source = 'snipeit_maintenance_claim'
                  AND claim.internal_uuid = :journal_id
                  AND asset.internal_uuid IS NOT NULL
            """),
            {"journal_id": str(journal_id), "user_id": user_id},
        )
        return list(result.scalars())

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

    async def assign_records(
        self,
        external_ids: Collection[str],
        *,
        pushed_by: int | None,
        followed: int,
        user_id: str,
    ) -> None:
        """Give records the app created to another journal.

        Each keeps its base, so what the journal now says differently is sent.

        Args:
            external_ids: The records.
            pushed_by: The journal to name as their creator; None when it holds
                them as aliases.
            followed: The journal whose edits they take.
            user_id: Owner of the records.
        """
        await self._conn.execute(
            text("""
                UPDATE sync_metadata
                SET internal_uuid = CAST(:pushed_by AS text),
                    reference_data = (
                        jsonb_build_object(CAST(:created_key AS text), true)
                        || CASE WHEN reference_data IS JSON OBJECT
                                THEN reference_data::jsonb
                                ELSE '{}'::jsonb
                           END
                        || jsonb_build_object(
                            CAST(:followed_key AS text), CAST(:followed AS integer)
                        )
                    )::text,
                    updated_at = now()
                WHERE user_id = :user_id
                  AND integration_source = 'snipeit_maintenance'
                  AND external_id = ANY(CAST(:external_ids AS text[]))
            """),
            {
                "user_id": user_id,
                "external_ids": list(external_ids),
                "pushed_by": None if pushed_by is None else str(pushed_by),
                "followed": followed,
                "followed_key": RECORD_FOLLOWED_JOURNAL_KEY,
                "created_key": RECORD_CREATED_KEY,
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
                    SELECT alias.id, alias.external_id, alias.journal_id,
                           alias.external_identity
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
                        external_identity = COALESCE(
                            NULLIF(heir.external_identity, :no_batch),
                            link.external_identity
                        ),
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
            {
                **scope,
                "calendar_id": UUID(calendar_id),
                "heir": heir,
                "no_batch": _NO_BATCH,
            },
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

    async def find_batch_journal(
        self, batch_key: str, *, user_id: str, calendar_id: str
    ) -> int | None:
        """The maintenance journal holding a record of this Snipe-IT bulk."""
        journal_id: int | None = await self._conn.scalar(
            text("""
                SELECT held.journal_id
                FROM (
                    SELECT link.journal_id
                    FROM journal_external_event_links link
                    WHERE link.calendar_id = :calendar_id
                      AND link.external_identity = :batch_key
                    UNION
                    SELECT alias.journal_id
                    FROM journal_merged_aliases alias
                    WHERE alias.user_id = :user_id
                      AND alias.integration_source = 'snipeit_maintenance'
                      AND alias.external_identity = :batch_key
                ) held
                JOIN journals j ON j.id = held.journal_id
                JOIN journal_gear_maintenance_data m ON m.journal_id = j.id
                WHERE j.user_id = :user_id
                ORDER BY held.journal_id
                LIMIT 1
            """),
            {
                "batch_key": batch_key,
                "user_id": user_id,
                "calendar_id": UUID(calendar_id),
            },
        )
        return journal_id

    async def find_link_batch(
        self, journal_id: int, *, user_id: str, calendar_id: str
    ) -> str | None:
        """The bulk of the record a journal follows, if it is one of a bulk."""
        batch_key: str | None = await self._conn.scalar(
            text("""
                SELECT link.external_identity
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
        return batch_key

    async def move_link_batch(
        self,
        journal_id: int,
        batch_key: str | None,
        *,
        user_id: str,
        calendar_id: str,
    ) -> None:
        """Note the bulk the followed record is alike with since it was edited.

        A link imported with no bulk is left so: it is a second, identical
        maintenance, or older than bulks. One whose record is alike with none for
        now is marked instead, so a later edit can give it one.
        """
        await self._conn.execute(
            text("""
                UPDATE journal_external_event_links link
                SET external_identity = :batch_key
                FROM journals j
                WHERE j.id = link.journal_id
                  AND j.user_id = :user_id
                  AND link.journal_id = :journal_id
                  AND link.calendar_id = :calendar_id
                  AND link.external_identity IS NOT NULL
            """),
            {
                "batch_key": batch_key or _NO_BATCH,
                "journal_id": journal_id,
                "calendar_id": UUID(calendar_id),
                "user_id": user_id,
            },
        )

    async def is_edited_since_sync(
        self, journal_id: int, *, user_id: str, calendar_id: str
    ) -> bool:
        """Whether a journal changed after its link last synced, or has no link."""
        unedited: bool | None = await self._conn.scalar(
            text("""
                SELECT j.updated_at <= link.updated_at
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
        return not unedited

    async def mark_link_synced(
        self, journal_id: int, *, user_id: str, calendar_id: str
    ) -> None:
        """Count what this transaction did to a journal as a sync, not an edit."""
        await self._conn.execute(
            text("""
                UPDATE journal_external_event_links link
                SET updated_at = GREATEST(link.updated_at, now())
                FROM journals j
                WHERE j.id = link.journal_id
                  AND j.user_id = :user_id
                  AND link.journal_id = :journal_id
                  AND link.calendar_id = :calendar_id
            """),
            {
                "journal_id": journal_id,
                "calendar_id": UUID(calendar_id),
                "user_id": user_id,
            },
        )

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
