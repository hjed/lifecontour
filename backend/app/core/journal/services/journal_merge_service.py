"""Service for merging journals."""

import dataclasses
from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from core_shared.merged_alias_keys import merged_alias_key
from core_shared.models.history import Provenance
from core_shared.models.journals import (
    EventDateRange,
    FitnessMergeMode,
    GearUsageItem,
    Journal,
    JournalNotFoundError,
)
from core_shared.models.journals.exceptions import (
    GearUsageDataValidationError,
    JournalMergeConflictError,
    JournalValidationError,
)
from core_shared.repositories.maintenance_record_repository import (
    MaintenanceRecordRepository,
)
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAliasRepository,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.integrations.adapters.sql.external_record_repository import (
    SqlExternalRecordRepository,
)
from app.core.integrations.adapters.sql.sync_metadata_repository import (
    SyncMetadataRepository,
)
from app.core.journal.adapters.sql.gear_maintenance_data_repository import (
    SqlGearMaintenanceDataRepository,
)
from app.core.journal.adapters.sql.gear_usage_data_repository import (
    SqlGearUsageDataRepository,
)
from app.core.journal.adapters.sql.journal_repository import _JOURNAL_TYPE_TABLE_MAP
from app.core.journal.models.events import (
    JournalDeleted,
    JournalUpdated,
    format_event_date_range,
)
from app.core.journal.models.repositories import JournalRepository
from app.core.journal.services.journal_type_data_helpers import refuse_unknown_gear
from app.core.journal.services.maintenance_record_merge import MaintenanceRecordMerge
from app.core.journal.services.type_data_coercion import coerce_type_data_override
from app.core.tasks.services.task_journal_merge_service import (
    TaskJournalMergeService,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import transactional

logger = structlog.get_logger(__name__)

FITNESS_TABLE = "journal_fitness_data"
GEAR_USAGE_TABLE = "journal_gear_usage_data"
GEAR_MAINTENANCE_TABLE = "journal_gear_maintenance_data"

STRAVA_SOURCE = "strava"
STRAVA_ACTIVITY_ENTITY_TYPE = "activity"

# Metrics that describe a quantity of activity, so two rows' values add up.
_FITNESS_SUMMED_COLUMNS = (
    "distance",
    "duration",
    "elevation_gain",
    "elevation_loss",
    "calories",
)


def _record_date_move(
    target: Journal,
    moved_to: EventDateRange,
    *,
    changed_fields: dict[str, Any],
) -> None:
    """Move the target's dates and record the move as an ``(old, new)`` pair.

    **The pair is the point, and it used to be a mapping** of the new range
    alone. Two things read this key and neither could use that shape: the
    history projection skips any value that is not a two-element sequence, so a
    merge's date change produced no history row at all; and the daily summary's
    invalidation needs the range the journal *left* in order to mark the day it
    is no longer on — without it, the day the merged journal moved off keeps a
    summary that still counts it. Both now work, and the wire form is
    ``format_event_date_range``'s, so writer and reader agree by construction.

    Raised by review on ITER18-005 Phase 7a.
    """
    was = target.event_date_range
    target.event_date_range = moved_to
    changed_fields["event_date_range"] = (
        format_event_date_range(was),
        format_event_date_range(moved_to),
    )


def _merged_gear_usage_item(
    target: GearUsageItem, source: GearUsageItem, *, source_wins: bool
) -> GearUsageItem:
    """One gear item both merged journals list, its dates merged field by field."""

    def pick(
        target_value: datetime | None, source_value: datetime | None
    ) -> datetime | None:
        if source_value is not None and (target_value is None or source_wins):
            return source_value
        return target_value

    try:
        return dataclasses.replace(
            target,
            checkout_date=pick(target.checkout_date, source.checkout_date),
            checkin_date=pick(target.checkin_date, source.checkin_date),
        )
    except GearUsageDataValidationError:
        # The stitched window ends before it starts: keep the survivor's own.
        return (
            dataclasses.replace(
                target,
                checkout_date=source.checkout_date,
                checkin_date=source.checkin_date,
            )
            if source_wins
            else target
        )


async def _drop_event_links_to(
    journal_id: int, records: list[ExternalRecord], transaction: AsyncConnection
) -> None:
    """Remove the journal's calendar links that name an aliased record.

    A record is the survivor's live or as an alias, never both. A link the
    registry does not list — Strava's synthetic-calendar ``strava:<id>`` —
    can move across while the record's canonical link is dropped as a rival;
    left in place, it would route the absorbed record's next sync to the
    survivor and apply it there.
    """
    aliased = {(r.integration_source, r.external_id) for r in records}
    result = await transaction.execute(
        text("""
            SELECT l.calendar_id, l.external_event_id,
                   COALESCE(
                       c.integration_source,
                       CASE WHEN c.google_calendar_id IS NOT NULL THEN 'google' END
                   ) AS integration_source
            FROM journal_external_event_links l
            JOIN calendars c ON c.id = l.calendar_id
            WHERE l.journal_id = :journal_id AND l.external_event_id IS NOT NULL
        """),
        {"journal_id": journal_id},
    )
    for row in result.fetchall():
        key = merged_alias_key(row.integration_source, row.external_event_id)
        if key is None or (key.integration_source, key.external_id) not in aliased:
            continue
        await transaction.execute(
            text("""
                DELETE FROM journal_external_event_links
                WHERE journal_id = :journal_id AND calendar_id = :calendar_id
            """),
            {"journal_id": journal_id, "calendar_id": row.calendar_id},
        )


# Flags a merge keeps set when either journal sets them, whichever survives.
_STICKY_TRUE_COLUMNS: frozenset[tuple[str, str]] = frozenset(
    {("journal_calendar_info", "private_description")}
)


def surviving_maintained_gear(
    target: tuple[UUID, ...],
    source: tuple[UUID, ...],
    *,
    source_wins: bool,
    chosen: UUID | None,
) -> tuple[UUID, ...]:
    """The gear of both merged GEAR_MAINTENANCE entries, each item once.

    ``chosen``, the caller's pick if it made one, comes first, then the
    survivor's gear.
    """
    preferred, other = (source, target) if source_wins else (target, source)
    picked = () if chosen is None else (chosen,)
    return tuple(dict.fromkeys((*picked, *preferred, *other)))


class JournalMergeService:
    """Service for handling journal merges in Phase 1."""

    def __init__(
        self,
        journal_repo: JournalRepository,
        event_publisher: OutboxEventPublisher,
        task_merge_service: TaskJournalMergeService,
    ):
        self.journal_repo = journal_repo
        self.event_publisher = event_publisher
        # The tasks domain's own service, not its repository. A merge has to
        # move task links, and the tasks it moves have to say so in their own
        # history — so the journal domain asks the tasks domain to do both
        # rather than performing the write and constructing another domain's
        # events itself.
        self.task_merge_service = task_merge_service
        # Column types describe the schema, not any one journal, so they are
        # worth keeping for as long as this service lives.
        self._column_type_cache: dict[str, dict[str, str]] = {}

    def has_base_conflicts(self, target: Journal, source: Journal) -> bool:
        """Check whether two journals have conflicting base fields.

        Returns True if title, content, or event_date_range differ between the
        two journals when **both** have non-empty values for those fields.
        This mirrors the conflict detection in the frontend MergeResolutionDialog.
        """
        # Title conflict: both non-empty and different
        if source.title and target.title and source.title != target.title:
            return True

        # Content conflict: both non-empty and different
        if source.content and target.content and source.content != target.content:
            return True

        # Date range conflict: both non-null and different
        if (
            source.event_date_range
            and target.event_date_range
            and source.event_date_range != target.event_date_range
        ):
            return True

        return False

    @transactional
    async def merge_journals(
        self,
        target_id: int,
        source_id: int,
        transaction: AsyncConnection,
        overrides: dict[str, Any] | None = None,
        fitness_merge_mode: FitnessMergeMode = FitnessMergeMode.REPLACE,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> Journal:
        """
        Merge source_id journal into target_id journal.
        Returns the merged target journal.
        Deletes the source journal.

        ``fitness_merge_mode`` decides what happens when both journals carry
        fitness data. The default treats them as rival descriptions of one
        activity; ``ADDITIVE`` treats them as two parts of one outing, summing
        the metrics and keeping both journals' integration links.

        ``source`` and ``changed_by`` say who is merging. They reach the **task**
        events step 0 publishes, so a merge performed in the browser and one
        performed over MCP are distinguishable on the tasks they moved, and the
        survivor's ``JournalUpdated``, so the title and notes a merge folded in
        are recorded in its history as the merger's change. Every
        surface passes a real actor; the defaults exist because the alternative
        is a required argument on a method whose callers are three layers away
        from the question.
        """
        if target_id == source_id:
            raise JournalMergeConflictError("Cannot merge a journal into itself")

        target = await self.journal_repo.find_by_id(target_id)
        source_journal = await self.journal_repo.find_by_id(source_id)

        self._validate_merge_preconditions(
            target, source_journal, target_id, source_id, transaction
        )

        # for type checking, we can assert target and source_journal are not None here
        # because _validate_merge_preconditions raises if they are
        assert target is not None
        assert source_journal is not None

        # Prevent cycles: if target is a descendant of source, reject
        ancestors = await self.journal_repo.get_ancestors(target_id)
        if any(a.id == source_id for a in ancestors):
            raise JournalMergeConflictError(
                "Target journal cannot be a descendant of the source journal"
            )

        changed_fields: dict[str, Any] = {}
        overrides = overrides or {}

        # 0. Re-point task links, before any other write.
        #
        # It has to happen before the source is deleted: a task's two anchors are
        # ON DELETE RESTRICT, so a task left pointing at the source would fail
        # the merge outright, and its intermediate links cascade, so they would
        # be destroyed rather than moved. Merge is deliberately never blocked by
        # a task.
        #
        # It happens *first* because of what it locks. The repository takes
        # ``FOR UPDATE`` on both journals in ascending id order, and every write
        # below — starting with ``journal_repo.save(target)`` — locks a journal
        # row too. Re-pointing later would mean this transaction had already
        # taken the target's lock out of that order, so two merges in opposite
        # directions (A into B, B into A) could hold each other's target and
        # deadlock. Taking both locks up front, in one order, is what makes the
        # ordering claim true rather than merely intended.
        #
        # It also publishes, per task it moved, which is why the tasks domain
        # owns this call rather than the journal domain calling the anchor
        # repository directly. Being first makes those events precede the
        # ``JournalUpdated`` and ``JournalDeleted`` below in the outbox, which is
        # the order the writes happened in.
        #
        # The watch comes before even that: it holds the journals' series, which
        # a completion locks ahead of its journals.
        event_watch = await self.task_merge_service.watch_events(
            source_journal_id=source_id,
            target_journal_id=target_id,
            user_id=target.user_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )
        await self.task_merge_service.repoint_journal_links(
            source_journal_id=source_id,
            target_journal_id=target_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )

        # What the source was imported from, read before anything moves: the
        # moves below drop whatever link the target cannot take over, and the
        # records they drop are the ones step 9 keeps as merged aliases. Read
        # under the locks step 0 took, so a merge into the source that commits
        # first is in it.
        absorbed_records = await SqlExternalRecordRepository(
            transaction
        ).external_records_for_journal(source_id)

        maintenance_record_merge = MaintenanceRecordMerge(
            transaction, user_id=target.user_id
        )
        record_merge = await maintenance_record_merge.plan(target_id, source_id)

        # Determine default base survivor based on manual journal precedence
        default_survivor, default_loser = await self._determine_precedence(
            target_id, source_id, target, source_journal, transaction
        )

        # 1. Base Fields (Overrides > Precedence > Concatenate content)
        self._apply_base_field_overrides(
            target,
            source_journal,
            default_survivor,
            default_loser,
            overrides,
            changed_fields,
        )

        # Save target core fields regardless to ensure they are updated
        await self.journal_repo.save(target)

        # 2. Re-parent hierarchy
        await self._reparent_hierarchy(target_id, source_id, transaction)

        # 3. Move routes
        await self._move_routes(target_id, source_id, transaction)

        # 4. Move tags (ignore duplicates)
        await self._move_tags(target_id, source_id, transaction)

        # 5. Move Contact Relationships
        await self._move_contact_relationships(target_id, source_id, transaction)

        # 6. Move External Links (deduplicate)
        await self._move_external_links(target_id, source_id, transaction)
        await self._move_series_memberships(target_id, source_id, transaction)

        # 7. Re-point integration links in the canonical link store
        await self._repoint_integration_links(
            target_id, source_id, target.user_id, fitness_merge_mode, transaction
        )
        await self._repoint_gear_usage_pairs(
            target_id, source_id, target.user_id, transaction
        )

        # 8. Type Data Scalable merge
        await self._merge_type_data(
            target_id,
            source_id,
            default_survivor,
            source_journal,
            overrides,
            changed_fields,
            fitness_merge_mode,
            transaction,
        )

        # 9. Keep every absorbed record the target did not take over as a
        # merged alias, so the next sync recognises it instead of importing it
        # again as a new journal.
        await self._keep_absorbed_records_as_aliases(
            target_id, source_id, target.user_id, absorbed_records, transaction
        )
        await maintenance_record_merge.apply(record_merge, target_id, source_id)

        # 10. Resolve related Review Items
        await self._resolve_review_items(
            target_id, source_id, target.user_id, transaction
        )

        # 11. Settle the recurring tasks of both events, now that the survivor
        # has its final state.
        await event_watch.settle_merge(target_id)

        # 12. The lists associated with the absorbed journal follow the survivor.
        # After every task lock the merge takes, and before the journal goes:
        # journals, tasks, lists, as a journal delete takes them. Both journals
        # are this owner's, checked above.
        await self.task_merge_service.repoint_list_associations(
            source_journal_id=source_id,
            target_journal_id=target_id,
            user_id=target.user_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )

        # 13. Publish Events & Cleanup Source
        await self._publish_events_and_cleanup(
            target_id,
            source_id,
            source_journal,
            changed_fields,
            transaction,
            provenance=source,
            changed_by=changed_by,
        )

        logger.info(
            "Journals merged successfully", target_id=target_id, source_id=source_id
        )
        return target

    def _validate_merge_preconditions(
        self,
        target: Journal | None,
        source: Journal | None,
        target_id: int,
        source_id: int,
        transaction: AsyncConnection,
    ) -> None:
        if not target:
            raise JournalNotFoundError(target_id)
        if not source:
            raise JournalNotFoundError(source_id)

        if target.user_id != source.user_id:
            raise JournalMergeConflictError(
                "Cannot merge journals belonging to different users"
            )

        if (
            hasattr(self.journal_repo, "conn")
            and self.journal_repo.conn is not transaction
        ):
            raise RuntimeError(
                "Merge failed: Repository connection does not match the provided transaction"
            )

    async def _determine_precedence(
        self,
        target_id: int,
        source_id: int,
        target: Journal,
        source: Journal,
        transaction: AsyncConnection,
    ) -> tuple[Journal, Journal]:
        source_cal_res = await transaction.execute(
            text("SELECT 1 FROM journal_calendar_info WHERE journal_id = :id"),
            {"id": source_id},
        )
        target_cal_res = await transaction.execute(
            text("SELECT 1 FROM journal_calendar_info WHERE journal_id = :id"),
            {"id": target_id},
        )
        source_is_event = source_cal_res.fetchone() is not None
        target_is_event = target_cal_res.fetchone() is not None

        if target_is_event and not source_is_event:
            return source, target
        return target, source

    def _apply_base_field_overrides(
        self,
        target: Journal,
        source: Journal,
        default_survivor: Journal,
        default_loser: Journal,
        overrides: dict[str, Any],
        changed_fields: dict[str, Any],
    ) -> None:
        self._apply_title_override(
            target,
            source,
            default_survivor,
            default_loser,
            overrides.get("title"),
            changed_fields,
        )
        self._apply_date_range_override(
            target,
            source,
            default_survivor,
            default_loser,
            overrides.get("event_date_range"),
            changed_fields,
        )
        self._apply_content_override(
            target, source, overrides.get("content"), changed_fields
        )

    def _apply_title_override(
        self,
        target: Journal,
        source: Journal,
        default_survivor: Journal,
        default_loser: Journal,
        new_title: Any,
        changed_fields: dict[str, Any],
    ) -> None:
        was = target.title
        if new_title:
            if target.title != new_title:
                target.title = new_title
        else:
            if source.title and target.title and source.title != target.title:
                if target.title != default_survivor.title:
                    target.title = default_survivor.title
                logger.debug(
                    "Merge title conflict resolved",
                    kept=target.title,
                    discarded=default_loser.title,
                )
            elif source.title and not target.title:
                target.title = source.title
        if target.title != was:
            changed_fields["title"] = (was, target.title)

    def _apply_date_range_override(
        self,
        target: Journal,
        source: Journal,
        default_survivor: Journal,
        default_loser: Journal,
        new_date_range: Any,
        changed_fields: dict[str, Any],
    ) -> None:
        if new_date_range:
            from datetime import datetime

            if isinstance(new_date_range, dict):
                start_dt = new_date_range["start"]
                if isinstance(start_dt, str):
                    start_dt = datetime.fromisoformat(start_dt)
                end_dt = new_date_range["end"]
                if isinstance(end_dt, str):
                    end_dt = datetime.fromisoformat(end_dt)
                new_event_date_range = type(target.event_date_range)(
                    start=start_dt, end=end_dt
                )
            else:
                new_event_date_range = new_date_range

            if target.event_date_range != new_event_date_range:
                _record_date_move(
                    target, new_event_date_range, changed_fields=changed_fields
                )
        else:
            if (
                source.event_date_range
                and target.event_date_range
                and source.event_date_range != target.event_date_range
            ):
                if target.event_date_range != default_survivor.event_date_range:
                    _record_date_move(
                        target,
                        default_survivor.event_date_range,
                        changed_fields=changed_fields,
                    )
                logger.debug(
                    "Merge date conflict resolved",
                    kept=str(target.event_date_range),
                    discarded=str(default_loser.event_date_range),
                )
            elif source.event_date_range and not target.event_date_range:
                _record_date_move(
                    target, source.event_date_range, changed_fields=changed_fields
                )

    def _apply_content_override(
        self,
        target: Journal,
        source: Journal,
        new_content: Any,
        changed_fields: dict[str, Any],
    ) -> None:
        was = target.content
        if new_content:
            if target.content != new_content:
                target.content = new_content
        else:
            if source.content and target.content and source.content != target.content:
                target.content = f"{target.content}\n\n---\n\n{source.content}"
            elif source.content and not target.content:
                target.content = source.content
        if target.content != was:
            changed_fields["content"] = (was, target.content)

    async def _reparent_hierarchy(
        self, target_id: int, source_id: int, transaction: AsyncConnection
    ) -> None:
        await transaction.execute(
            text(
                "UPDATE journals SET parent_id = :target_id WHERE parent_id = :source_id AND id != :target_id"
            ),
            {"target_id": target_id, "source_id": source_id},
        )

    async def _move_routes(
        self, target_id: int, source_id: int, transaction: AsyncConnection
    ) -> None:
        await transaction.execute(
            text(
                "UPDATE routes SET journal_id = :target_id WHERE journal_id = :source_id"
            ),
            {"target_id": target_id, "source_id": source_id},
        )

    async def _move_tags(
        self, target_id: int, source_id: int, transaction: AsyncConnection
    ) -> None:
        await transaction.execute(
            text("""
                INSERT INTO journal_tag_assignments (journal_id, tag_id)
                SELECT :target_id, tag_id FROM journal_tag_assignments WHERE journal_id = :source_id
                ON CONFLICT (journal_id, tag_id) DO NOTHING
            """),
            {"target_id": target_id, "source_id": source_id},
        )

    async def _move_contact_relationships(
        self, target_id: int, source_id: int, transaction: AsyncConnection
    ) -> None:
        # Both statements cover every relationship_type (PARTICIPANT, INVITEE,
        # MENTION, ABOUT), not just participants.
        #
        # Backfill first: existing target rows keep their own status/role, but pick
        # up the source's values wherever the target left them unset.
        await transaction.execute(
            text("""
                UPDATE journal_contact_relationships target_rels
                SET status = COALESCE(target_rels.status, source_rels.status),
                    role = COALESCE(target_rels.role, source_rels.role)
                FROM journal_contact_relationships source_rels
                WHERE target_rels.journal_id = :target_id
                AND source_rels.journal_id = :source_id
                AND target_rels.contact_id = source_rels.contact_id
                AND target_rels.relationship_type = source_rels.relationship_type
            """),
            {"target_id": target_id, "source_id": source_id},
        )
        # Then carry over the relationships the target does not have at all, status
        # and role included.
        await transaction.execute(
            text("""
                INSERT INTO journal_contact_relationships
                    (journal_id, contact_id, relationship_type, status, role)
                SELECT :target_id, contact_id, relationship_type, status, role
                FROM journal_contact_relationships source_rels
                WHERE journal_id = :source_id
                AND NOT EXISTS (
                    SELECT 1 FROM journal_contact_relationships target_rels
                    WHERE target_rels.journal_id = :target_id
                    AND target_rels.contact_id = source_rels.contact_id
                    AND target_rels.relationship_type = source_rels.relationship_type
                )
            """),
            {"target_id": target_id, "source_id": source_id},
        )

    async def _move_external_links(
        self, target_id: int, source_id: int, transaction: AsyncConnection
    ) -> None:
        await transaction.execute(
            text("""
                WITH removed AS (
                    DELETE FROM journal_external_event_links
                    WHERE journal_id = :source_id
                    RETURNING calendar_id, external_event_id, external_version,
                            sync_capability, sync_status, external_identity,
                            recurring_event_id, created_at, updated_at
                )
                INSERT INTO journal_external_event_links
                    (journal_id, calendar_id, external_event_id, external_version,
                     sync_capability, sync_status, external_identity,
                     recurring_event_id, created_at, updated_at)
                SELECT :target_id, calendar_id, external_event_id, external_version,
                       sync_capability, sync_status, external_identity,
                       recurring_event_id, created_at, updated_at
                FROM removed
                ON CONFLICT (journal_id, calendar_id) DO NOTHING
            """),
            {"target_id": target_id, "source_id": source_id},
        )

    @staticmethod
    async def _keep_absorbed_records_as_aliases(
        target_id: int,
        source_id: int,
        owner_id: str,
        absorbed_records: list[ExternalRecord],
        transaction: AsyncConnection,
    ) -> None:
        """Alias each of the source's inbound records the target does not hold.

        A record is lost whenever its link could not move — one link per
        calendar, a replace merge's rival activity — and the reason does not
        matter here: comparing what the source held with what the target now
        holds catches every store the registry knows, including ones added
        after this was written. The source's own aliases come along too, so a
        merged journal merged again keeps answering for everything it absorbed.
        """
        alias_repo = MergedAliasRepository(transaction)
        await alias_repo.repoint_aliases(
            source_journal_id=source_id, target_journal_id=target_id
        )

        target_records = await SqlExternalRecordRepository(
            transaction
        ).external_records_for_journal(target_id)
        live = {
            (record.integration_source, record.external_id) for record in target_records
        }
        # An identity the target still holds live already resolves to it, and
        # live wins: copied onto an alias as well, it would have another
        # calendar's copy of that event skipped as absorbed instead of linked.
        live_identities = {
            record.external_identity
            for record in target_records
            if record.external_identity is not None
        }
        lost = [
            dataclasses.replace(record, external_identity=None)
            if record.external_identity in live_identities
            else record
            for record in absorbed_records
            if (record.integration_source, record.external_id) not in live
        ]
        if not lost:
            return
        # Serialise with a sync about to create a journal for one of these:
        # it either committed first, or reads the aliases once this commits.
        await alias_repo.lock_records(user_id=owner_id, records=lost)
        await alias_repo.record_aliases(
            journal_id=target_id, user_id=owner_id, records=lost
        )
        await _drop_event_links_to(target_id, lost, transaction)
        logger.info(
            "Merge kept absorbed records as aliases",
            target_id=target_id,
            source_id=source_id,
            aliases=[(r.integration_source, r.external_id) for r in lost],
        )

    async def _move_series_memberships(
        self, target_id: int, source_id: int, transaction: AsyncConnection
    ) -> None:
        """Keep the survivor in every series the absorbed journal belonged to.

        Memberships cascade when the source is deleted, so a series only the
        source was in would otherwise lose the journal the merge kept.
        """
        await transaction.execute(
            text("""
                WITH removed AS (
                    DELETE FROM journal_series_members
                    WHERE journal_id = :source_id
                    RETURNING series_id
                )
                INSERT INTO journal_series_members (series_id, journal_id)
                SELECT series_id, :target_id FROM removed
                ON CONFLICT (series_id, journal_id) DO NOTHING
            """),
            {"target_id": target_id, "source_id": source_id},
        )

    async def _repoint_integration_links(
        self,
        target_id: int,
        source_id: int,
        owner_id: str,
        fitness_merge_mode: FitnessMergeMode,
        transaction: AsyncConnection,
    ) -> None:
        """Move the source's canonical integration links onto the target.

        ``sync_metadata`` has no ``ON DELETE CASCADE``, so without this the
        deleted source leaves link rows pointing at an id that no longer
        resolves. An additive merge keeps a same-service collision as two links
        (both Strava activities stay reachable); a replace merge drops the
        source's, as contact merge does.

        A Strava activity id can also reach a journal without a sync row behind
        it — typed into the fitness editor by hand — so both journals'
        ``journal_fitness_data`` ids are folded in: the target's so a replace
        merge recognises the source's Strava link as the rival it is, the
        source's so an additive merge does not lose it when the source's
        fitness row is deleted further down.
        """
        is_additive = fitness_merge_mode is FitnessMergeMode.ADDITIVE
        sync_metadata_repo = SyncMetadataRepository(transaction)

        target_activity_id = await self._fitness_strava_activity_id(
            target_id, transaction
        )
        source_activity_id = await self._fitness_strava_activity_id(
            source_id, transaction
        )

        collisions = await sync_metadata_repo.repoint_journal_links(
            source_id,
            target_id,
            transaction,
            user_id=owner_id,
            keep_colliding_source_links=is_additive,
            extra_target_links=(
                {STRAVA_SOURCE: target_activity_id} if target_activity_id else None
            ),
        )

        if (
            is_additive
            and source_activity_id
            and source_activity_id != target_activity_id
        ):
            await sync_metadata_repo.link_journal_if_unlinked(
                target_id,
                STRAVA_SOURCE,
                user_id=owner_id,
                external_id=source_activity_id,
                external_entity_type=STRAVA_ACTIVITY_ENTITY_TYPE,
                transaction=transaction,
            )

        if collisions:
            logger.info(
                "Merge reconciled same-service integration links",
                target_id=target_id,
                source_id=source_id,
                kept_both=is_additive,
                collisions=[collision.as_dict() for collision in collisions],
            )

    @staticmethod
    async def _fitness_strava_activity_id(
        journal_id: int, transaction: AsyncConnection
    ) -> str | None:
        """The Strava activity named by a journal's fitness row, if any."""
        result = await transaction.execute(
            text(
                f"SELECT strava_activity_id FROM {FITNESS_TABLE} "
                "WHERE journal_id = :journal_id"
            ),
            {"journal_id": journal_id},
        )
        row = result.fetchone()
        if row is None:
            return None
        activity_id: str | None = row.strava_activity_id
        return activity_id

    async def _merge_type_data(
        self,
        target_id: int,
        source_id: int,
        default_survivor: Journal,
        source: Journal,
        overrides: dict[str, Any],
        changed_fields: dict[str, Any],
        fitness_merge_mode: FitnessMergeMode,
        transaction: AsyncConnection,
    ) -> None:
        maintenance_overrides = await self._type_data_overrides_for(
            GEAR_MAINTENANCE_TABLE, overrides, transaction
        )
        if "gear_item_ids" in maintenance_overrides:
            raise JournalValidationError(
                "gear_item_ids", "Cannot be chosen in a merge; edit the merged journal"
            )
        maintenance_repo = SqlGearMaintenanceDataRepository(transaction)
        target_gear = await maintenance_repo.list_gear_item_ids(target_id)
        source_gear = await maintenance_repo.list_gear_item_ids(source_id)
        if "gear_item_id" in maintenance_overrides:
            maintenance_overrides["gear_item_id"] = coerce_type_data_override(
                "gear_item_id", maintenance_overrides["gear_item_id"], "uuid"
            )
        chosen = maintenance_overrides.get("gear_item_id")
        if chosen is not None and chosen not in target_gear + source_gear:
            await refuse_unknown_gear(target_id, (chosen,), maintenance_repo)

        table_names = set(_JOURNAL_TYPE_TABLE_MAP.values())
        for table_name in table_names:
            source_row_res = await transaction.execute(
                text(f"SELECT * FROM {table_name} WHERE journal_id = :source_id"),
                {"source_id": source_id},
            )
            source_row = source_row_res.fetchone()
            if not source_row:
                continue

            target_row_res = await transaction.execute(
                text(f"SELECT * FROM {table_name} WHERE journal_id = :target_id"),
                {"target_id": target_id},
            )
            target_row = target_row_res.fetchone()

            if not target_row:
                # A moved GEAR_USAGE entry takes its items along: their
                # journal_id cascades on update.
                await self._transfer_new_type_data(
                    table_name,
                    target_id,
                    source_id,
                    source_row,
                    overrides,
                    changed_fields,
                    transaction,
                )
            elif table_name == GEAR_USAGE_TABLE:
                await self._merge_gear_usage_items(
                    target_id,
                    source_id,
                    source_wins=default_survivor is source,
                    changed_fields=changed_fields,
                    transaction=transaction,
                )
            else:
                await self._merge_existing_type_data(
                    table_name,
                    target_id,
                    source_id,
                    target_row,
                    source_row,
                    default_survivor,
                    source,
                    overrides,
                    changed_fields,
                    fitness_merge_mode,
                    transaction,
                )

            if table_name == GEAR_MAINTENANCE_TABLE:
                await self._merge_maintained_gear(
                    target_id,
                    target_gear,
                    source_gear,
                    source_wins=default_survivor is source,
                    overrides=maintenance_overrides,
                    transaction=transaction,
                )
                merged_gear = await maintenance_repo.list_gear_item_ids(target_id)
                if target_row and target_gear != merged_gear:
                    changed_fields[f"{GEAR_MAINTENANCE_TABLE}_updated"] = True
                await MaintenanceRecordRepository(transaction).hand_over_listed_gear(
                    source_id,
                    target_id,
                    merged_gear,
                    user_id=default_survivor.user_id,
                )

    async def _merge_maintained_gear(
        self,
        target_id: int,
        target_gear: tuple[UUID, ...],
        source_gear: tuple[UUID, ...],
        *,
        source_wins: bool,
        overrides: dict[str, Any],
        transaction: AsyncConnection,
    ) -> None:
        """Make the merged GEAR_MAINTENANCE entry list the surviving gear."""
        chosen = overrides.get("gear_item_id")
        if "gear_item_id" in overrides and chosen is None:
            raise JournalValidationError("gear_item_id", "Required")

        await SqlGearMaintenanceDataRepository(transaction).replace_gear_items(
            target_id,
            surviving_maintained_gear(
                target_gear, source_gear, source_wins=source_wins, chosen=chosen
            ),
        )

    @staticmethod
    async def _repoint_gear_usage_pairs(
        target_id: int, source_id: int, owner_id: str, transaction: AsyncConnection
    ) -> None:
        """Move the source's Snipe-IT checkout/check-in pairs onto the target.

        A pair is keyed ``{source}:{asset}:{journal}`` with the journal as its
        ``internal_uuid``, so the canonical link move does not touch it. Left on
        the deleted source, a pair still checked out would be checked in by the
        deletion while the merged journal still lists the gear. A pair the
        target already has for that asset stays with the source: the target's
        own is the one that stands, and the source's check-in stays with it.
        Only the owner's pairs move or count as the target's.
        """
        # The pair's asset is the middle of its ``{source}:{asset}:{journal}``
        # key; a check-in moves only with its checkout, never without it.
        await transaction.execute(
            text(
                """
                UPDATE sync_metadata s
                SET internal_uuid = :target_uuid,
                    external_id = regexp_replace(
                        s.external_id, ':' || :source_uuid || '$', ':' || :target_uuid
                    ),
                    updated_at = now()
                WHERE s.user_id = :owner_id
                  AND s.integration_source IN ('snipeit_checkout', 'snipeit_checkin')
                  AND s.internal_uuid = :source_uuid
                  AND NOT EXISTS (
                      SELECT 1 FROM sync_metadata t
                      WHERE t.user_id = :owner_id
                        AND t.integration_source = 'snipeit_checkout'
                        AND t.external_id = 'snipeit_checkout:'
                            || split_part(s.external_id, ':', 2)
                            || ':' || :target_uuid
                  )
                """
            ),
            {
                "owner_id": owner_id,
                "source_uuid": str(source_id),
                "target_uuid": str(target_id),
            },
        )

    @staticmethod
    async def _merge_gear_usage_items(
        target_id: int,
        source_id: int,
        *,
        source_wins: bool,
        changed_fields: dict[str, Any],
        transaction: AsyncConnection,
    ) -> None:
        """Keep every gear item either journal recorded on the target.

        The source's other items follow the target's, in their order. A gear
        item both list has each date merged as every merged field is: the
        source's is taken when the target has none, or when the source is the
        survivor — a missing date never erases the other side's. Should that
        stitch a window ending before it starts, the survivor's own is kept.
        """
        repo = SqlGearUsageDataRepository(transaction)
        target = await repo.find_by_journal_id(target_id)
        source = await repo.find_by_journal_id(source_id)
        if target is None or source is None:
            return
        merged = target
        for item in source.items:
            existing = merged.item(item.gear_item_id)
            if existing is None:
                merged = merged.with_item(
                    dataclasses.replace(item, created_at=None, updated_at=None)
                )
                continue
            merged = merged.with_item(
                _merged_gear_usage_item(existing, item, source_wins=source_wins)
            )
        if merged.items != target.items:
            await repo.save(merged)
            changed_fields[f"{GEAR_USAGE_TABLE}_updated"] = True
        await repo.delete(source_id)

    @staticmethod
    def _combine_fitness_metrics(target_dict: Any, source_dict: Any) -> dict[str, Any]:
        """Combine two fitness rows as two parts of one outing.

        Quantities of activity sum, the peak heart rate is the higher of the
        two, and the average heart rate is weighted by how long each part
        lasted (an even split when either duration is missing, since there is
        nothing to weight by).

        A missing value means "not recorded", never zero: where only one side
        has a number, that number is the answer, and where neither does the
        column is left out entirely so the caller writes nothing.

        Columns absent from the returned mapping — ``strava_activity_id``, the
        timestamps — keep the ordinary merge behaviour. The source's Strava id
        is not lost by that: it carries over as a ``sync_metadata`` link.
        """
        combined: dict[str, Any] = {}

        for col in _FITNESS_SUMMED_COLUMNS:
            values = [
                value
                for value in (target_dict.get(col), source_dict.get(col))
                if value is not None
            ]
            if values:
                combined[col] = sum(values)

        max_heart_rates = [
            value
            for value in (
                target_dict.get("heart_rate_max"),
                source_dict.get("heart_rate_max"),
            )
            if value is not None
        ]
        if max_heart_rates:
            combined["heart_rate_max"] = max(max_heart_rates)

        average = JournalMergeService._combine_average_heart_rate(
            target_dict, source_dict
        )
        if average is not None:
            combined["heart_rate_avg"] = average

        return combined

    @staticmethod
    def _combine_average_heart_rate(target_dict: Any, source_dict: Any) -> int | None:
        """Average two heart rates, weighted by each part's duration."""
        parts = [
            (target_dict.get("heart_rate_avg"), target_dict.get("duration")),
            (source_dict.get("heart_rate_avg"), source_dict.get("duration")),
        ]
        recorded: list[tuple[int, int | None]] = [
            (rate, duration) for rate, duration in parts if rate is not None
        ]

        if not recorded:
            return None
        if len(recorded) == 1:
            return recorded[0][0]

        durations = [duration for _, duration in recorded]
        if (
            any(duration is None for duration in durations)
            or sum(duration or 0 for duration in durations) == 0
        ):
            # Nothing to weight by — a duration was never recorded, or every
            # part is zero-length — so treat the parts as equally long. A
            # recorded zero is a real weight and only lands here when it is the
            # only one, which would otherwise divide by zero.
            weights = [1] * len(recorded)
        else:
            weights = [duration or 0 for duration in durations]

        total_weight = sum(weights)
        weighted_sum = sum(
            rate * weight for (rate, _), weight in zip(recorded, weights, strict=True)
        )
        return round(weighted_sum / total_weight)

    async def _transfer_new_type_data(
        self,
        table_name: str,
        target_id: int,
        source_id: int,
        source_row: Any,
        overrides: dict[str, Any],
        changed_fields: dict[str, Any],
        transaction: AsyncConnection,
    ) -> None:
        """Move the source's row onto the target, which has none for this type.

        Nothing is being reconciled here — there is no rival row — but the
        caller's overrides still decide what the surviving row says. The merge
        panel never sends any for this branch (a type only one journal has is
        not a conflict), while a REST payload or the ``merge_journals`` MCP tool
        may, and dropping them would silently discard what the caller asked for.
        """
        await transaction.execute(
            text(
                f"UPDATE {table_name} SET journal_id = :target_id WHERE journal_id = :source_id"
            ),
            {"target_id": target_id, "source_id": source_id},
        )
        changed_fields[f"{table_name}_added"] = True

        await self._override_transferred_type_data(
            table_name, target_id, source_row, overrides, transaction
        )

    async def _override_transferred_type_data(
        self,
        table_name: str,
        target_id: int,
        source_row: Any,
        overrides: dict[str, Any],
        transaction: AsyncConnection,
    ) -> None:
        """Apply the caller's overrides to the row just moved onto the target.

        Only the moved row's own columns are considered, so an override naming
        something the table does not have is ignored rather than reaching the
        SQL — the same way the two-row branch treats one.
        """
        type_overrides = await self._type_data_overrides_for(
            table_name, overrides, transaction
        )
        if not type_overrides:
            return

        source_dict = source_row._mapping
        updates: list[str] = []
        update_params: dict[str, Any] = {"target_id": target_id}

        for col in source_dict.keys():
            if col in ("id", "journal_id") or col not in type_overrides:
                continue
            if type_overrides[col] == source_dict[col]:
                continue
            updates.append(f"{col} = :{col}")
            update_params[col] = type_overrides[col]

        self._apply_all_day_invariant(table_name, source_dict, updates, update_params)

        await self._execute_type_row_update(
            table_name, updates, update_params, transaction
        )

    async def _column_types(
        self, table_name: str, transaction: AsyncConnection
    ) -> dict[str, str]:
        """Map each column of ``table_name`` to its Postgres data type.

        Cached per merge: a journal has at most one row per type table, so the
        lookup runs once for each table that actually carries overrides.
        """
        cached = self._column_type_cache.get(table_name)
        if cached is not None:
            return cached

        result = await transaction.execute(
            text("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = :table_name
            """),
            {"table_name": table_name},
        )
        column_types = {row.column_name: row.data_type for row in result.fetchall()}
        self._column_type_cache[table_name] = column_types
        return column_types

    async def _type_data_overrides_for(
        self,
        table_name: str,
        overrides: dict[str, Any],
        transaction: AsyncConnection,
    ) -> dict[str, Any]:
        """The caller's overrides for ``table_name``, typed by their columns.

        Both casings of a type key map to the same table ("FITNESS" and
        "fitness"), and callers legitimately use either: the enum name in
        hand-written payloads, the lowercase enum value the read API returns
        and the merge panel echoes back. Accept both rather than dropping half
        the overrides on the floor.

        Overrides arrive as JSON, so a clock time is the string '19:30:00'
        while its column is a TIME. asyncpg encodes each parameter against the
        column's type and refuses the string, so give every override the type
        its column takes before it reaches an UPDATE.
        """
        type_data_overrides = overrides.get("type_data") or {}
        type_overrides: dict[str, Any] = {}
        for type_key, table in _JOURNAL_TYPE_TABLE_MAP.items():
            if table == table_name:
                type_overrides.update(type_data_overrides.get(type_key, {}))

        if not type_overrides:
            return {}

        column_types = await self._column_types(table_name, transaction)
        return {
            col: coerce_type_data_override(col, value, column_types.get(col))
            for col, value in type_overrides.items()
        }

    @staticmethod
    def _apply_all_day_invariant(
        table_name: str,
        current_row: Any,
        updates: list[str],
        update_params: dict[str, Any],
    ) -> None:
        """An all-day event carries no clock times, whichever side made it one.

        ``current_row`` is the row as it stands before this merge writes to it,
        so the invariant is judged on the full merged state rather than on the
        columns that happen to be changing.
        """
        if table_name != "journal_calendar_info":
            return

        merged_state = {
            **current_row,
            **{k: v for k, v in update_params.items() if k != "target_id"},
        }
        if not merged_state.get("is_all_day"):
            return

        for col in ("start_time", "end_time"):
            if merged_state.get(col) is None:
                continue
            if col not in update_params:
                updates.append(f"{col} = :{col}")
            update_params[col] = None

    @staticmethod
    async def _execute_type_row_update(
        table_name: str,
        updates: list[str],
        update_params: dict[str, Any],
        transaction: AsyncConnection,
    ) -> bool:
        """Write the collected column changes onto the target's row.

        Returns whether there was anything to write.
        """
        if not updates:
            return False

        # Deduplicate just in case
        unique_updates: list[str] = []
        for update in updates:
            if update not in unique_updates:
                unique_updates.append(update)

        set_clause = ", ".join(unique_updates)
        await transaction.execute(
            text(f"UPDATE {table_name} SET {set_clause} WHERE journal_id = :target_id"),
            update_params,
        )
        return True

    async def _merge_existing_type_data(
        self,
        table_name: str,
        target_id: int,
        source_id: int,
        target_row: Any,
        source_row: Any,
        default_survivor: Journal,
        source: Journal,
        overrides: dict[str, Any],
        changed_fields: dict[str, Any],
        fitness_merge_mode: FitnessMergeMode,
        transaction: AsyncConnection,
    ) -> None:
        source_dict = source_row._mapping
        target_dict = target_row._mapping
        updates = []
        update_params: dict[str, Any] = {"target_id": target_id}

        type_overrides = await self._type_data_overrides_for(
            table_name, overrides, transaction
        )

        combined = (
            self._combine_fitness_metrics(target_dict, source_dict)
            if table_name == FITNESS_TABLE
            and fitness_merge_mode is FitnessMergeMode.ADDITIVE
            else {}
        )

        for col in source_dict.keys():
            if col in ("id", "journal_id"):
                continue

            if col in type_overrides:
                if type_overrides[col] != target_dict[col]:
                    updates.append(f"{col} = :{col}")
                    update_params[col] = type_overrides[col]
                continue

            if col in combined:
                if combined[col] != target_dict[col]:
                    updates.append(f"{col} = :{col}")
                    update_params[col] = combined[col]
                continue

            s_val = source_dict[col]
            t_val = target_dict[col]

            if (table_name, col) in _STICKY_TRUE_COLUMNS:
                # Notes either side kept off the calendar stay off it: the
                # merged journal would push them on its next edit otherwise.
                if s_val and not t_val:
                    updates.append(f"{col} = :{col}")
                    update_params[col] = True
                continue

            if s_val is not None and (
                t_val is None or (default_survivor is source and t_val != s_val)
            ):
                updates.append(f"{col} = :{col}")
                update_params[col] = s_val

        self._apply_all_day_invariant(table_name, target_dict, updates, update_params)

        if await self._execute_type_row_update(
            table_name, updates, update_params, transaction
        ):
            changed_fields[f"{table_name}_updated"] = True

        await transaction.execute(
            text(f"DELETE FROM {table_name} WHERE journal_id = :source_id"),
            {"source_id": source_id},
        )

    async def _publish_events_and_cleanup(
        self,
        target_id: int,
        source_id: int,
        source: Journal,
        changed_fields: dict[str, Any],
        transaction: AsyncConnection,
        *,
        provenance: Provenance,
        changed_by: str,
    ) -> None:
        await self.event_publisher.publish(
            JournalUpdated(
                target_id,
                changed_fields or {"relationships_merged": True},
                source=provenance,
                changed_by=changed_by,
                transaction=transaction,
            )
        )

        await self.journal_repo.delete(source_id)

        await self.event_publisher.publish(
            JournalDeleted(
                source_id,
                user_id=source.user_id,
                external_identifiers={},
                # The days the absorbed journal occupied. Nothing can read them
                # after this: the row is gone, and the summaries for those days
                # would otherwise keep counting a journal that no longer exists.
                # Raised by review on ITER18-005 Phase 7a.
                event_date_range=source.event_date_range,
                transaction=transaction,
            )
        )

    async def _resolve_review_items(
        self,
        target_id: int,
        source_id: int,
        user_id: str,
        transaction: AsyncConnection,
    ) -> None:
        await transaction.execute(
            text("""
                UPDATE journal_review_items
                SET status = 'resolved', updated_at = NOW()
                WHERE status = 'pending'
                  AND user_id = :user_id
                  AND ((source_journal_id = :target_id AND candidate_journal_id = :source_id)
                    OR (source_journal_id = :source_id AND candidate_journal_id = :target_id))
            """),
            {"target_id": target_id, "source_id": source_id, "user_id": user_id},
        )


def journal_merge_service_on(
    connection: AsyncConnection, event_publisher: OutboxEventPublisher
) -> JournalMergeService:
    """A ``JournalMergeService`` over real adapters on one connection, outside Dishka.

    For the production paths that build the merge by hand — the MCP merge tool
    and the inbound sync's duplicate merge — so the tasks domain's half is
    wired the same way at each, publishing through the caller's publisher.
    Dishka's ``JournalProvider`` remains the normal route.
    """
    from app.core.journal.adapters.sql.journal_repository import (
        SqlJournalRepository,
    )
    from app.core.tasks.adapters.sql.task_anchor_repository import (
        SqlTaskAnchorRepository,
    )
    from app.core.tasks.adapters.sql.task_list_repository import (
        SqlTaskListRepository,
    )
    from app.core.tasks.services.task_event_cancellation_service import (
        task_event_cancellation_on,
    )

    return JournalMergeService(
        SqlJournalRepository(connection),
        event_publisher,
        TaskJournalMergeService(
            task_anchor_repo=SqlTaskAnchorRepository(connection),
            task_list_repo=SqlTaskListRepository(connection),
            task_event_cancellation=task_event_cancellation_on(
                connection, event_publisher
            ),
            event_publisher=event_publisher,
        ),
    )
