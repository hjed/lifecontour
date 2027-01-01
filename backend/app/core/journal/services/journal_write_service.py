"""Composite write service for journals.

Owns the multi-write orchestration that a single journal create/update request
performs (the journal row, its types, the per-type data rows, contact
relationships and the type-data updates). Each public method is decorated with
:func:`app.infrastructure.unit_of_work.transactional` so the *whole* composite
operation commits as ONE unit of work before the HTTP response is sent
(issue #945).

Because ``@transactional`` / ``unit_of_work`` are re-entrant, the underlying
service write methods (``JournalService``, ``JournalContactService``) may also
be decorated: when called from inside a composite method they join the outer
unit of work and only the outermost commit fires, so a mid-request failure
rolls the entire journal write back atomically.

Per-item batch operations (contact-relationship bulk processing) use
:func:`app.infrastructure.unit_of_work.savepoint` so one bad item rolls back
just its SAVEPOINT and the loop continues.
"""

import dataclasses
from collections.abc import Callable, Sequence
from typing import Any, NamedTuple
from uuid import UUID

import structlog
from core_shared.models.history import Provenance
from core_shared.models.journals import (
    Journal,
    JournalContactRelationship,
    JournalContactRelationshipType,
    JournalType,
    JournalValidationError,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.models.exceptions import ContactNotFoundError
from app.core.journal.adapters.sql.album_sync_read_repository import (
    AlbumSyncReadRepository,
)
from app.core.journal.models.journal_tag import JournalTag
from app.core.journal.models.repositories import (
    AbseilingDataRepository,
    AbseilPitchRepository,
    BushwalkingDataRepository,
    CalendarInfoRepository,
    CanoeingDataRepository,
    CanyoningDataRepository,
    CavingDataRepository,
    ClimbingDataRepository,
    CrossCountrySkiingDataRepository,
    DivingDataRepository,
    DownhillSkiingDataRepository,
    FitnessDataRepository,
    GearMaintenanceDataRepository,
    GearUsageDataRepository,
    JoggingDataRepository,
    JournalTagRepository,
    KayakingDataRepository,
    MoodDataRepository,
    OutdoorActivityDataRepository,
    OutdoorPlanningDataRepository,
    OutdoorTrainingDataRepository,
    PlanDataRepository,
    SnorkellingDataRepository,
    TravelDataRepository,
)
from app.core.journal.services import journal_type_data_helpers as helpers
from app.core.journal.services.journal_contact_service import JournalContactService
from app.core.journal.services.journal_patch import JournalPatch
from app.core.journal.services.journal_service import JournalService
from app.core.journal.services.journal_tag_service import JournalTagService
from app.core.journal.services.journal_write_guard import guard_journal_write
from app.core.tasks.services.task_event_cancellation_service import (
    EventWatch,
    TaskEventCancellationService,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import savepoint, transactional

logger = structlog.get_logger()


def to_history_value(value: Any) -> Any:
    """Coerce a type-data field value to a JSON-safe scalar for history/events.

    ``changed_fields`` travels through the outbox and Redis as JSON, so non-JSON
    types on the type-data rows (enums, UUIDs, dates/times) must be reduced to a
    primitive. Scalars and ``None`` pass through unchanged; enums use their value;
    anything date/time-like is ISO-formatted; a tuple is its items, comma-separated,
    or ``None`` when empty; everything else is stringified.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, tuple):
        return ", ".join(str(to_history_value(item)) for item in value) or None
    enum_value = getattr(value, "value", None)
    if enum_value is not None and not callable(enum_value):
        return to_history_value(enum_value)
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        return isoformat()
    return str(value)


def diff_tracked_fields(
    before: Any, after: Any, fields: tuple[str, ...]
) -> dict[str, tuple[Any, Any]]:
    """Diff ``fields`` between two type-data rows into ``{field: (old, new)}`` pairs.

    Either row may be ``None`` (e.g. a row created during the update), in which
    case its side of every field is ``None``. Only fields that actually changed
    are returned, so an update that changes nothing yields ``{}`` (no history).
    """
    changed: dict[str, tuple[Any, Any]] = {}
    for field in fields:
        old = getattr(before, field, None) if before is not None else None
        new = getattr(after, field, None) if after is not None else None
        if old != new:
            changed[field] = (to_history_value(old), to_history_value(new))
    return changed


def diff_collection_rows(
    before_rows: Sequence[Any],
    after_rows: Sequence[Any],
    *,
    key: Callable[[Any], str],
    prefix: str,
    fields: tuple[str, ...],
) -> dict[str, tuple[Any, Any]]:
    """Per-row diff of a nested child collection into prefixed history pairs.

    Each row is identified by a stable natural ``key`` (e.g. a document id or a
    pitch number) so edits to the same logical row read as field changes rather
    than churn. For every changed field of every row the result carries a
    ``{prefix}:{key}:{field} -> (old, new)`` pair, mirroring the route/gear
    ``route:<id>:<field>`` projection convention:

    - a row only in ``after``  -> ``(None, new)`` pairs (created)
    - a row only in ``before`` -> ``(old, None)`` pairs (deleted)
    - a row in both            -> ``(old, new)`` pairs for changed fields only

    Rows whose tracked fields are all unchanged contribute nothing, so a no-op
    update yields ``{}`` (no history). Short surrogate keys keep the qualified
    ``field_name`` within the history column's length.
    """
    before_by = {key(r): r for r in before_rows}
    after_by = {key(r): r for r in after_rows}
    changed: dict[str, tuple[Any, Any]] = {}
    for row_key in sorted(before_by.keys() | after_by.keys()):
        before_row = before_by.get(row_key)
        after_row = after_by.get(row_key)
        for field in fields:
            old = getattr(before_row, field, None) if before_row is not None else None
            new = getattr(after_row, field, None) if after_row is not None else None
            if old != new:
                changed[f"{prefix}:{row_key}:{field}"] = (
                    to_history_value(old),
                    to_history_value(new),
                )
    return changed


# Tracked fields per editable single-row type, used to compute type-data history.
# Every editable journal type with an `update_*_type_data` helper is registered
# here so its type-data edits appear in history. The field names are kept exactly
# in sync with the type-data dataclasses by
# `tests/unit/journal/test_type_data_history_coverage.py`, which fails if a new
# type or field is added without a coverage decision (tracked or excluded). Types
# that are intentionally excluded (and why): PLAN/TRAVEL hold nested child
# collections and PHOTO_ALBUM is Immich-synced (integration/Phase 4); SNORKELLING/
# DIVING/DOWNHILL_SKIING validate existence only (no editable fields); NOTE has no
# type data.
_TYPE_DATA_TRACKED_FIELDS: dict[JournalType, tuple[str, ...]] = {
    JournalType.EVENT: (
        "calendar_id",
        "is_all_day",
        "start_time",
        "end_time",
        "location",
        "timezone",
        "description",
        "sync_invitees",
        "private_description",
        "event_state",
    ),
    JournalType.MOOD_RATING: ("mood_value", "mood_label", "energy_level"),
    JournalType.FITNESS: (
        "heart_rate_avg",
        "heart_rate_max",
        "distance",
        "elevation_gain",
        "elevation_loss",
        "duration",
        "calories",
        "strava_activity_id",
    ),
    JournalType.OUTDOOR_ACTIVITY: (
        "weather_conditions",
        "role",
        "in_leadership_role",
        "participant_notes",
    ),
    JournalType.BUSHWALKING: ("track_grading",),
    JournalType.JOGGING: ("pace",),
    # Abseiling tracks its trip-level scalars; per-pitch (AbseilPitch) history is
    # a nested collection deferred to Phase 4.
    JournalType.ABSEILING_TRIP: (
        # Consolidated template reference for all abseiling-derived journals
        # (ITER16-001); tracked here since it is co-located with the pitch data.
        "template_id",
        "number_of_abseils",
        "total_length",
        "number_of_setups",
        "number_of_rescues",
    ),
    JournalType.CANYONING: (
        "french_grade",
        "water_guage_name",
        "water_guage_level",
        "is_vertical",
        "is_night_canyon",
        "is_white_water",
    ),
    JournalType.CAVING: ("is_vertical", "is_horizontal"),
    JournalType.CANOEING: ("water_type",),
    JournalType.CLIMBING: (
        "climbing_type",
        "grade",
        "length",
        "indoor",
    ),
    JournalType.KAYAKING: ("water_type", "is_white_water", "rapids_grade"),
    JournalType.CROSS_COUNTRY_SKIING: ("snow_conditions",),
    JournalType.OUTDOOR_PLANNING: ("topics", "activity_types"),
    JournalType.OUTDOOR_TRAINING: ("focus_areas",),
    JournalType.GEAR_MAINTENANCE: (
        "gear_item_ids",
        "maintenance_type",
        "activity_types",
        "retirement_reason",
    ),
}


class _CollectionSpec(NamedTuple):
    """How a nested child collection of a journal type is diffed into history.

    ``field_name`` is the collection attribute on the type-data model (kept in
    sync with the model by ``test_type_data_history_coverage.py``); ``prefix`` +
    a short, stable per-row ``key`` form the ``{prefix}:{key}:{field}`` history
    field names (mirroring the route/gear convention); ``fields`` are the per-row
    fields tracked for history.
    """

    field_name: str
    prefix: str
    key: Callable[[Any], str]
    fields: tuple[str, ...]


# Nested child collections whose per-row changes are projected into journal
# history (ITER12-002 Phase 4). Each collection is snapshotted before/after the
# type-data update and diffed by ``diff_collection_rows``. TRAVEL's collections
# are intentionally absent: they have no write path yet (deferred).
_TYPE_DATA_COLLECTIONS: dict[JournalType, tuple[_CollectionSpec, ...]] = {
    JournalType.PLAN: (
        _CollectionSpec(
            field_name="documents",
            prefix="plan:doc",
            key=lambda d: str(d.id),
            fields=("url", "title", "description", "order"),
        ),
    ),
    JournalType.ABSEILING_TRIP: (
        _CollectionSpec(
            field_name="pitches",
            prefix="abseil:pitch",
            key=lambda p: str(p.pitch_number),
            fields=(
                "height",
                "anchor_location",
                "anchor_type",
                "did_rescue",
                "did_setup",
                "notes",
            ),
        ),
    ),
    # Keyed by gear item, which is also a tracked field: adding or removing an
    # item with no dates is still a change (and what tells Snipe-IT to act).
    JournalType.GEAR_USAGE: (
        _CollectionSpec(
            field_name="items",
            prefix="gear_usage:item",
            key=lambda item: str(item.gear_item_id),
            fields=("gear_item_id", "checkout_date", "checkin_date"),
        ),
    ),
}


# Types whose type-data changes integrations react to only through
# ``JournalUpdated``: the Snipe-IT worker checks gear out and in on it and
# ignores ``JournalTypeAdded`` / ``JournalTypeRemoved``. Adding or removing one
# of these types with its data therefore publishes the change as an update too.
_TYPES_ANNOUNCED_AS_UPDATES: frozenset[JournalType] = frozenset(
    {JournalType.GEAR_USAGE}
)


class TypeReplaceReport(NamedTuple):
    """What a replace-all type update actually discarded.

    ``types_removed`` lists the type values that were dropped from the journal.
    ``type_data_discarded`` maps each dropped type to the tracked fields that
    held a value at the time, so a caller can say exactly what was lost instead
    of the data vanishing silently.
    """

    types_removed: list[str]
    type_data_discarded: dict[str, list[str]]


class CompositeUpdateResult(NamedTuple):
    """Outcome of :meth:`JournalWriteService.update_journal_composite`."""

    journal: Journal
    types_removed: list[str]
    type_data_discarded: dict[str, list[str]]


def _is_unpopulated(value: object) -> bool:
    """True for values a type-data column holds when nothing was ever set."""
    return value in (None, "", (), []) or value is False


def expand_type_dependencies(types: set[JournalType]) -> set[JournalType]:
    """Close ``types`` over :meth:`JournalType.get_dependencies` transitively.

    NOTE is implicit (a journal with no typed rows) so it is never part of the
    closure when any other type is present.
    """
    expanded: set[JournalType] = set()
    stack = list(types)
    while stack:
        journal_type = stack.pop()
        if journal_type in expanded:
            continue
        expanded.add(journal_type)
        stack.extend(JournalType.get_dependencies(journal_type))
    if len(expanded) > 1:
        expanded.discard(JournalType.NOTE)
    return expanded


class JournalWriteService:
    """Service orchestrating composite journal writes as a single unit of work."""

    def __init__(
        self,
        journal_service: JournalService,
        journal_contact_service: JournalContactService,
        tag_service: JournalTagService,
        calendar_info_repo: CalendarInfoRepository,
        photo_album_data_repo: AlbumSyncReadRepository,
        mood_data_repo: MoodDataRepository,
        plan_data_repo: PlanDataRepository,
        travel_data_repo: TravelDataRepository,
        fitness_data_repo: FitnessDataRepository,
        outdoor_activity_data_repo: OutdoorActivityDataRepository,
        bushwalking_data_repo: BushwalkingDataRepository,
        jogging_data_repo: JoggingDataRepository,
        abseiling_data_repo: AbseilingDataRepository,
        abseil_pitch_repo: AbseilPitchRepository,
        canyoning_data_repo: CanyoningDataRepository,
        caving_data_repo: CavingDataRepository,
        canoeing_data_repo: CanoeingDataRepository,
        climbing_data_repo: ClimbingDataRepository,
        kayaking_data_repo: KayakingDataRepository,
        skiing_data_repo: CrossCountrySkiingDataRepository,
        snorkelling_data_repo: SnorkellingDataRepository,
        diving_data_repo: DivingDataRepository,
        downhill_skiing_data_repo: DownhillSkiingDataRepository,
        outdoor_planning_data_repo: OutdoorPlanningDataRepository,
        outdoor_training_data_repo: OutdoorTrainingDataRepository,
        gear_maintenance_data_repo: GearMaintenanceDataRepository,
        gear_usage_data_repo: GearUsageDataRepository,
        tag_repo: JournalTagRepository,
        event_publisher: OutboxEventPublisher,
        task_event_cancellation: TaskEventCancellationService,
    ) -> None:
        self.journal_service = journal_service
        self.journal_contact_service = journal_contact_service
        self.tag_service = tag_service
        self.calendar_info_repo = calendar_info_repo
        self.photo_album_data_repo = photo_album_data_repo
        self.mood_data_repo = mood_data_repo
        self.plan_data_repo = plan_data_repo
        self.travel_data_repo = travel_data_repo
        self.fitness_data_repo = fitness_data_repo
        self.outdoor_activity_data_repo = outdoor_activity_data_repo
        self.bushwalking_data_repo = bushwalking_data_repo
        self.jogging_data_repo = jogging_data_repo
        self.abseiling_data_repo = abseiling_data_repo
        self.abseil_pitch_repo = abseil_pitch_repo
        self.canyoning_data_repo = canyoning_data_repo
        self.caving_data_repo = caving_data_repo
        self.canoeing_data_repo = canoeing_data_repo
        self.climbing_data_repo = climbing_data_repo
        self.kayaking_data_repo = kayaking_data_repo
        self.skiing_data_repo = skiing_data_repo
        self.snorkelling_data_repo = snorkelling_data_repo
        self.diving_data_repo = diving_data_repo
        self.downhill_skiing_data_repo = downhill_skiing_data_repo
        self.outdoor_planning_data_repo = outdoor_planning_data_repo
        self.outdoor_training_data_repo = outdoor_training_data_repo
        self.gear_maintenance_data_repo = gear_maintenance_data_repo
        self.gear_usage_data_repo = gear_usage_data_repo
        self.tag_repo = tag_repo
        self.event_publisher = event_publisher
        self.task_event_cancellation = task_event_cancellation

    async def _watch_event(
        self,
        journal_id: int,
        transaction: AsyncConnection,
        *,
        touched: bool,
        changed_by: str,
        source: Provenance,
    ) -> EventWatch | None:
        """Note the event's state before a write that can reach the EVENT row.

        Taken before the journal's own lock, and settled after the write, so the
        recurring tasks due there are cancelled or reopened with it.
        """
        if not touched:
            return None
        journal = await self.journal_service.journal_repo.find_by_id(journal_id)
        if journal is None:
            return None
        return await self.task_event_cancellation.watch(
            [journal_id],
            user_id=journal.user_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )

    # ------------------------------------------------------------------ #
    # Composite write operations                                          #
    # ------------------------------------------------------------------ #

    @transactional
    async def create_journal(
        self,
        journal: Journal,
        types: list[str] | None,
        type_data: dict[str, Any] | None,
        relationships: list[dict[str, Any]] | None,
        transaction: AsyncConnection,
        *,
        tags: list[str] | None = None,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> Journal:
        """Create a journal with its types, type-data, contacts and tags.

        The entire operation runs inside a single unit of work, so a failure in
        any step rolls back the whole journal. ``tags`` is keyword-only and
        defaults to ``None`` so existing positional callers (REST, which manages
        tags via separate endpoints) are unaffected.
        """
        created_journal = await self.journal_service.create_journal(
            journal, transaction, changed_by=changed_by, source=source
        )

        if created_journal.id is None:
            raise JournalValidationError(
                "id", "Journal ID is required after save operation"
            )
        journal_id = created_journal.id

        if types:
            await self._process_journal_types(
                journal_id, types, transaction, changed_by=changed_by, source=source
            )

        if type_data:
            await self._process_journal_type_data(journal_id, type_data, transaction)

        if relationships:
            await self._process_journal_contact_relationships(
                journal_id,
                relationships,
                transaction,
                user_id=created_journal.user_id,
            )

        if tags:
            await self._process_journal_tags(
                journal_id,
                tags,
                transaction,
                user_id=created_journal.user_id,
                changed_by=changed_by,
                source=source,
            )

        return created_journal

    @transactional
    async def update_journal(
        self,
        journal: Journal,
        transaction: AsyncConnection,
        *,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> Journal:
        """Update a journal's core fields as a committed unit of work.

        ``changed_fields`` are computed inside :class:`JournalService` by diffing
        the persisted journal against ``journal``; callers pass the merged journal.

        ``expected_etags`` carries the caller's optimistic-concurrency
        precondition and is checked inside this unit of work, so a refusal
        commits nothing.
        """
        return await self.journal_service.update_journal(
            journal,
            transaction,
            changed_by=changed_by,
            source=source,
            expected_etags=expected_etags,
        )

    @transactional
    async def patch_journal(
        self,
        journal_id: int,
        patch: JournalPatch,
        transaction: AsyncConnection,
        *,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> Journal:
        """Change the journal fields ``patch`` names, as a committed unit of work.

        Applied to the journal as read under its row lock; see
        :meth:`JournalService.patch_journal`.
        """
        return await self.journal_service.patch_journal(
            journal_id,
            patch,
            transaction,
            changed_by=changed_by,
            source=source,
            expected_etags=expected_etags,
        )

    @transactional
    async def update_journal_composite(
        self,
        journal_id: int,
        patch: JournalPatch,
        transaction: AsyncConnection,
        *,
        types: list[str] | None = None,
        type_data: dict[str, Any] | None = None,
        relationships: list[dict[str, Any]] | None = None,
        tags: list[str] | None = None,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> CompositeUpdateResult:
        """Patch a journal's core fields and optionally replace its associations.

        The core fields ``patch`` names are applied to the journal as read under
        its row lock, so a field it does not name keeps its stored value.

        Tri-state per association: ``None`` leaves it untouched, while any list
        (including ``[]``) REPLACES the current set. This is the composite behind
        the MCP ``update_journal_entry`` tool; REST uses the thinner
        :meth:`update_journal`. The whole operation is one unit of work.

        ``expected_etags`` guards the whole composite: the core-field update
        runs first, so a stale precondition refuses before any type, tag or
        relationship row is touched.
        """
        watch = await self._watch_event(
            journal_id,
            transaction,
            touched=types is not None
            or any(name.lower() == JournalType.EVENT.value for name in type_data or {}),
            changed_by=changed_by,
            source=source,
        )
        updated = await self.journal_service.patch_journal(
            journal_id,
            patch,
            transaction,
            changed_by=changed_by,
            source=source,
            expected_etags=expected_etags,
        )
        report = TypeReplaceReport(types_removed=[], type_data_discarded={})
        if types is not None:
            report = await self._replace_journal_types(
                journal_id,
                types,
                type_data,
                transaction,
                changed_by=changed_by,
                source=source,
            )
        elif type_data is not None:
            # Editing type-data on an existing journal (no type change): route each
            # type through update_type_data so the edit produces field-level history
            # with the caller's provenance — MCP parity with the REST PUT
            # /types/{type}/data path — including EVENT calendar sync and PLAN/ABSEIL
            # per-row history (ITER12-002 Phase 4).
            for type_name, attrs in type_data.items():
                try:
                    jtype = JournalType[type_name.upper()]
                except KeyError as exc:
                    raise JournalValidationError(
                        "type_data", f"Unknown journal type: {type_name}"
                    ) from exc
                await self.update_type_data(
                    journal_id,
                    jtype,
                    attrs,
                    transaction,
                    changed_by=changed_by,
                    source=source,
                )

        # ``update_type_data`` settled its own write to the event.
        if watch is not None and types is not None:
            await watch.settle()

        if relationships is not None:
            await self._replace_contact_relationships(
                journal_id, relationships, transaction, user_id=updated.user_id
            )

        if tags is not None:
            await self._replace_journal_tags(
                journal_id,
                tags,
                transaction,
                user_id=updated.user_id,
                changed_by=changed_by,
                source=source,
            )

        return CompositeUpdateResult(
            journal=updated,
            types_removed=report.types_removed,
            type_data_discarded=report.type_data_discarded,
        )

    @transactional
    async def delete_journal(
        self,
        journal_id: int,
        transaction: AsyncConnection,
        *,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> int:
        """Delete a journal as a committed unit of work.

        Returns how many tasks on a list lost their link to it.
        """
        return await self.journal_service.delete_journal(
            journal_id, transaction, changed_by=changed_by, source=source
        )

    @transactional
    async def add_type(
        self,
        journal_id: int,
        journal_type: JournalType,
        type_data: dict[str, Any] | None,
        transaction: AsyncConnection,
        *,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> list[JournalType]:
        """Add a type (with dependencies), its default rows, and optional data."""
        watch = await self._watch_event(
            journal_id,
            transaction,
            touched=journal_type is JournalType.EVENT,
            changed_by=changed_by,
            source=source,
        )
        # The journal's lock first, before anything below reads what it will
        # rewrite; and a stale precondition refused before anything is written.
        await guard_journal_write(
            self.journal_service.journal_repo, journal_id, expected_etags
        )
        added_types = await self.journal_service.add_type_to_journal(
            journal_id,
            journal_type,
            transaction,
            changed_by=changed_by,
            source=source,
        )

        for added_type in added_types:
            await self._create_type_specific_data(added_type, journal_id)

        if type_data and journal_type in _TYPES_ANNOUNCED_AS_UPDATES:
            await self.update_type_data(
                journal_id,
                journal_type,
                type_data,
                transaction,
                changed_by=changed_by,
                source=source,
            )
        elif type_data:
            wrapped_type_data = {journal_type.value: type_data}
            await self._process_journal_type_data(
                journal_id, wrapped_type_data, transaction
            )

        if watch is not None:
            await watch.settle()

        return added_types

    @transactional
    async def remove_type(
        self,
        journal_id: int,
        journal_type: JournalType,
        transaction: AsyncConnection,
        *,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> None:
        """Remove a type and delete its type-specific data row."""
        watch = await self._watch_event(
            journal_id,
            transaction,
            touched=journal_type is JournalType.EVENT,
            changed_by=changed_by,
            source=source,
        )
        # The journal's lock first, before anything below reads what it will
        # rewrite; and a stale precondition refused before anything is written.
        await guard_journal_write(
            self.journal_service.journal_repo, journal_id, expected_etags
        )
        announced = journal_type in _TYPES_ANNOUNCED_AS_UPDATES
        before = (
            await self._snapshot_collections(journal_type, journal_id)
            if announced
            else {}
        )
        await self.journal_service.remove_type_from_journal(
            journal_id,
            journal_type,
            transaction,
            changed_by=changed_by,
            source=source,
        )
        await self._delete_type_specific_data(journal_type, journal_id)
        if announced:
            await self._publish_type_data_change(
                journal_id,
                await self._diff_collections(journal_type, journal_id, before),
                transaction,
                changed_by=changed_by,
                source=source,
            )
        if watch is not None:
            await watch.settle()

    @transactional
    async def update_type_data(
        self,
        journal_id: int,
        journal_type: JournalType,
        attrs: dict[str, Any],
        transaction: AsyncConnection,
        *,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> None:
        """Update the type-specific data for a single existing journal type.

        Snapshots the tracked fields of the type-data row before and after the
        update, diffs them into ``{field: (old, new)}`` pairs, and publishes a
        single ``JournalUpdated`` event so the change is projected into journal
        history. EVENT additionally always carries the ``calendar_info`` marker so
        the Google Calendar outbound worker re-syncs (the history projection skips
        the non-pair marker and records only the real field diffs).
        """
        watch = await self._watch_event(
            journal_id,
            transaction,
            touched=journal_type is JournalType.EVENT,
            changed_by=changed_by,
            source=source,
        )
        # The journal's lock first, before anything below reads what it will
        # rewrite; and a stale precondition refused before anything is written.
        await guard_journal_write(
            self.journal_service.journal_repo, journal_id, expected_etags
        )
        repo = self._type_data_repo(journal_type)
        tracked = _TYPE_DATA_TRACKED_FIELDS.get(journal_type, ())
        before = (
            await repo.find_by_journal_id(journal_id)
            if repo is not None and tracked
            else None
        )
        # Snapshot nested child collections (PLAN documents, ABSEIL pitches) before
        # the update so per-row changes can be diffed into history (Phase 4).
        before_collections = await self._snapshot_collections(journal_type, journal_id)

        # Type-specific data is part of what a read of the journal returns, so
        # the aggregate's version has to move with it; see ``touch_journal``.
        await self.journal_service.journal_repo.touch(journal_id)

        await self._apply_type_data_update(journal_id, journal_type, attrs)

        after = (
            await repo.find_by_journal_id(journal_id)
            if repo is not None and tracked
            else None
        )
        changed_fields: dict[str, Any] = diff_tracked_fields(before, after, tracked)
        changed_fields.update(
            await self._diff_collections(journal_type, journal_id, before_collections)
        )

        if journal_type == JournalType.EVENT:
            # The marker (a non-pair signal) triggers calendar sync regardless of
            # whether any tracked field changed; the projection ignores it.
            changed_fields = {**changed_fields, "calendar_info": True}

        await self._publish_type_data_change(
            journal_id,
            changed_fields,
            transaction,
            changed_by=changed_by,
            source=source,
        )
        if watch is not None:
            await watch.settle()

    @transactional
    async def set_gear_usage_item(
        self,
        journal_id: int,
        attrs: dict[str, Any],
        transaction: AsyncConnection,
        *,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> None:
        """Add one gear item to a journal, or set the dates sent on it.

        ``attrs`` is the single-item form (``gear_item_id`` and the optional
        dates): other items are kept. A journal without GEAR_USAGE gains it.
        """
        # Lock the journal before reading its items, so a concurrent change to
        # the same list is read rather than overwritten; see ``touch_journal``.
        await self.journal_service.journal_repo.touch(journal_id)
        if await self.gear_usage_data_repo.find_by_journal_id(journal_id) is None:
            await self.add_type(
                journal_id,
                JournalType.GEAR_USAGE,
                attrs,
                transaction,
                changed_by=changed_by,
                source=source,
            )
            return
        await self.update_type_data(
            journal_id,
            JournalType.GEAR_USAGE,
            attrs,
            transaction,
            changed_by=changed_by,
            source=source,
        )

    @transactional
    async def remove_gear_usage_item(
        self,
        journal_id: int,
        gear_item_id: UUID,
        transaction: AsyncConnection,
        *,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> None:
        """Remove one gear item from a journal; the type stays, even if emptied.

        The journal is locked before its items are read: the remaining list is
        saved whole, so reading it first would let two removals each restore the
        item the other removed.
        """
        await self.journal_service.journal_repo.touch(journal_id)
        gear_usage = await self.gear_usage_data_repo.find_by_journal_id(journal_id)
        if gear_usage is None or gear_usage.item(gear_item_id) is None:
            raise JournalValidationError(
                "gear_item_id", f"Gear item {gear_item_id} is not used on this journal"
            )
        remaining = gear_usage.without_item(gear_item_id).items
        await self.update_type_data(
            journal_id,
            JournalType.GEAR_USAGE,
            {
                "items": [
                    {
                        "gear_item_id": str(item.gear_item_id),
                        "checkout_date": item.checkout_date,
                        "checkin_date": item.checkin_date,
                    }
                    for item in remaining
                ]
            },
            transaction,
            changed_by=changed_by,
            source=source,
        )

    async def _snapshot_collections(
        self, journal_type: JournalType, journal_id: int
    ) -> dict[str, list[Any]]:
        """The rows of ``journal_type``'s child collections, by collection."""
        return {
            spec.field_name: await self._load_collection_rows(
                journal_type, spec.field_name, journal_id
            )
            for spec in _TYPE_DATA_COLLECTIONS.get(journal_type, ())
        }

    async def _diff_collections(
        self,
        journal_type: JournalType,
        journal_id: int,
        before: dict[str, list[Any]],
    ) -> dict[str, Any]:
        """History pairs for how the child collections changed since ``before``."""
        changed: dict[str, Any] = {}
        for spec in _TYPE_DATA_COLLECTIONS.get(journal_type, ()):
            changed.update(
                diff_collection_rows(
                    before.get(spec.field_name, []),
                    await self._load_collection_rows(
                        journal_type, spec.field_name, journal_id
                    ),
                    key=spec.key,
                    prefix=spec.prefix,
                    fields=spec.fields,
                )
            )
        return changed

    async def _publish_type_data_change(
        self,
        journal_id: int,
        changed_fields: dict[str, Any],
        transaction: AsyncConnection,
        *,
        changed_by: str,
        source: Provenance,
    ) -> None:
        """Publish ``JournalUpdated`` for a type-data change, if anything changed."""
        from app.core.journal.models.events import JournalUpdated

        if not changed_fields:
            return
        await self.event_publisher.publish(
            JournalUpdated(
                journal_id=journal_id,
                changed_fields=changed_fields,
                source=source,
                changed_by=changed_by,
                transaction=transaction,
            )
        )

    def _type_data_repo(self, journal_type: JournalType) -> Any:
        """Return the single-row repo whose tracked fields back ``journal_type``."""
        return {
            JournalType.EVENT: self.calendar_info_repo,
            JournalType.MOOD_RATING: self.mood_data_repo,
            JournalType.FITNESS: self.fitness_data_repo,
            JournalType.OUTDOOR_ACTIVITY: self.outdoor_activity_data_repo,
            JournalType.BUSHWALKING: self.bushwalking_data_repo,
            JournalType.JOGGING: self.jogging_data_repo,
            JournalType.ABSEILING_TRIP: self.abseiling_data_repo,
            JournalType.CANYONING: self.canyoning_data_repo,
            JournalType.CAVING: self.caving_data_repo,
            JournalType.CANOEING: self.canoeing_data_repo,
            JournalType.CLIMBING: self.climbing_data_repo,
            JournalType.KAYAKING: self.kayaking_data_repo,
            JournalType.CROSS_COUNTRY_SKIING: self.skiing_data_repo,
            JournalType.OUTDOOR_PLANNING: self.outdoor_planning_data_repo,
            JournalType.OUTDOOR_TRAINING: self.outdoor_training_data_repo,
            JournalType.GEAR_MAINTENANCE: self.gear_maintenance_data_repo,
            JournalType.GEAR_USAGE: self.gear_usage_data_repo,
        }.get(journal_type)

    async def _load_collection_rows(
        self, journal_type: JournalType, field_name: str, journal_id: int
    ) -> list[Any]:
        """Load the rows of a nested child collection for history diffing."""
        if journal_type == JournalType.PLAN and field_name == "documents":
            return list(await self.plan_data_repo.get_documents(journal_id))
        if journal_type == JournalType.ABSEILING_TRIP and field_name == "pitches":
            return list(await self.abseil_pitch_repo.find_by_journal_id(journal_id))
        if journal_type == JournalType.GEAR_USAGE and field_name == "items":
            gear_usage = await self.gear_usage_data_repo.find_by_journal_id(journal_id)
            return list(gear_usage.items) if gear_usage is not None else []
        return []

    async def _apply_type_data_update(
        self,
        journal_id: int,
        journal_type: JournalType,
        attrs: dict[str, Any],
    ) -> None:
        """Dispatch the type-specific data write (no event publishing)."""
        journal_type_str = journal_type.value

        if journal_type == JournalType.EVENT:
            await helpers.update_event_type_data(
                journal_id, journal_type_str, attrs, self.calendar_info_repo
            )
        elif journal_type == JournalType.MOOD_RATING:
            await helpers.update_mood_type_data(
                journal_id, journal_type_str, attrs, self.mood_data_repo
            )
        elif journal_type == JournalType.PHOTO_ALBUM:
            # PHOTO_ALBUM data is managed by Immich album sync and cannot be
            # edited through this API.
            raise JournalValidationError(
                "journal_type",
                "PHOTO_ALBUM data is managed by Immich sync and cannot be edited",
            )
        elif journal_type == JournalType.FITNESS:
            await helpers.update_fitness_type_data(
                journal_id, journal_type_str, attrs, self.fitness_data_repo
            )
        elif journal_type == JournalType.OUTDOOR_ACTIVITY:
            await helpers.update_outdoor_activity_type_data(
                journal_id, journal_type_str, attrs, self.outdoor_activity_data_repo
            )
        elif journal_type == JournalType.BUSHWALKING:
            await helpers.update_bushwalking_type_data(
                journal_id, journal_type_str, attrs, self.bushwalking_data_repo
            )
        elif journal_type == JournalType.JOGGING:
            await helpers.update_jogging_type_data(
                journal_id, journal_type_str, attrs, self.jogging_data_repo
            )
        elif journal_type == JournalType.ABSEILING_TRIP:
            await helpers.update_abseiling_type_data(
                journal_id,
                journal_type_str,
                attrs,
                self.abseiling_data_repo,
                self.abseil_pitch_repo,
            )
        elif journal_type == JournalType.CANYONING:
            await helpers.update_canyoning_type_data(
                journal_id, journal_type_str, attrs, self.canyoning_data_repo
            )
        elif journal_type == JournalType.CAVING:
            await helpers.update_caving_type_data(
                journal_id, journal_type_str, attrs, self.caving_data_repo
            )
        elif journal_type == JournalType.CANOEING:
            await helpers.update_canoeing_type_data(
                journal_id, journal_type_str, attrs, self.canoeing_data_repo
            )
        elif journal_type == JournalType.CLIMBING:
            await helpers.update_climbing_type_data(
                journal_id, journal_type_str, attrs, self.climbing_data_repo
            )
        elif journal_type == JournalType.KAYAKING:
            await helpers.update_kayaking_type_data(
                journal_id, journal_type_str, attrs, self.kayaking_data_repo
            )
        elif journal_type == JournalType.CROSS_COUNTRY_SKIING:
            await helpers.update_cross_country_skiing_type_data(
                journal_id, journal_type_str, attrs, self.skiing_data_repo
            )
        elif journal_type == JournalType.SNORKELLING:
            if not await self.snorkelling_data_repo.find_by_journal_id(journal_id):
                raise JournalValidationError(
                    "journal_type", f"Journal does not have type {journal_type_str}"
                )
        elif journal_type == JournalType.DIVING:
            if not await self.diving_data_repo.find_by_journal_id(journal_id):
                raise JournalValidationError(
                    "journal_type", f"Journal does not have type {journal_type_str}"
                )
        elif journal_type == JournalType.DOWNHILL_SKIING:
            if not await self.downhill_skiing_data_repo.find_by_journal_id(journal_id):
                raise JournalValidationError(
                    "journal_type", f"Journal does not have type {journal_type_str}"
                )
        elif journal_type == JournalType.OUTDOOR_PLANNING:
            await helpers.update_outdoor_planning_type_data(
                journal_id, journal_type_str, attrs, self.outdoor_planning_data_repo
            )
        elif journal_type == JournalType.OUTDOOR_TRAINING:
            await helpers.update_outdoor_training_type_data(
                journal_id, attrs, self.outdoor_training_data_repo
            )
        elif journal_type == JournalType.GEAR_MAINTENANCE:
            await helpers.update_gear_maintenance_type_data(
                journal_id, journal_type_str, attrs, self.gear_maintenance_data_repo
            )
        elif journal_type == JournalType.GEAR_USAGE:
            await helpers.update_gear_usage_type_data(
                journal_id, journal_type_str, attrs, self.gear_usage_data_repo
            )
        elif journal_type == JournalType.PLAN:
            await helpers.update_plan_type_data(journal_id, attrs, self.plan_data_repo)
        elif journal_type == JournalType.TRAVEL:
            # TRAVEL nested children (flights/accommodations/transportation) have
            # no write path yet, so editing them is unsupported (and produces no
            # history). Deferred until TRAVEL nested editing is implemented.
            raise JournalValidationError(
                "journal_type",
                "Updating TRAVEL type data is not yet supported. "
                "Please use the full journal update endpoint instead.",
            )
        else:
            # NOTE type has no type-specific data
            raise JournalValidationError(
                "journal_type",
                f"Type {journal_type_str} has no type-specific data to update",
            )

    @transactional
    async def remove_contact_from_journal(
        self,
        journal_id: int,
        contact_id: int,
        relationship_type: JournalContactRelationshipType,
        transaction: AsyncConnection,
    ) -> None:
        """Remove a single contact relationship from a journal."""
        await self.journal_contact_service.remove_contact_from_journal(
            journal_id, contact_id, relationship_type, transaction=transaction
        )

    # ------------------------------------------------------------------ #
    # Private orchestration helpers                                       #
    # ------------------------------------------------------------------ #

    async def _process_journal_types(
        self,
        journal_id: int,
        types: list[str],
        transaction: AsyncConnection,
        *,
        changed_by: str,
        source: Provenance,
    ) -> None:
        """Add the requested types (and dependencies) plus their default rows.

        Invalid type strings are skipped, mirroring the original controller.
        """
        for type_str in types:
            try:
                journal_type = helpers.parse_journal_type(type_str)

                # Returns all types added, including auto-resolved dependencies
                added_types = await self.journal_service.add_type_to_journal(
                    journal_id,
                    journal_type,
                    transaction,
                    changed_by=changed_by,
                    source=source,
                )

                # Create type-specific data rows for ALL added types (including
                # dependencies)
                for added_type in added_types:
                    await self._create_type_specific_data(added_type, journal_id)
            except ValueError, KeyError:
                # Invalid type, skip
                pass

    async def _process_journal_type_data(
        self,
        journal_id: int,
        type_data: dict[str, Any],
        transaction: AsyncConnection,
    ) -> None:
        """Process and save type-specific data supplied with a create request.

        ``type_data`` keys are case-insensitive.
        """
        # Normalize type_data keys to lowercase for case-insensitive matching
        normalized_type_data = {k.lower(): v for k, v in type_data.items()}

        # Process EVENT type data
        if "event" in normalized_type_data:
            from datetime import time as dt_time
            from uuid import UUID

            from core_shared.models.journals import (
                CalendarInfo,
                EventState,
                event_date_in_timezone,
            )

            event_data = normalized_type_data["event"]

            # CalendarInfo stores clock-only times; anchor them to the journal's
            # event date range so cross-midnight events (e.g. 23:00→01:00) pass
            # the start<=end validation instead of being wrongly rejected.
            journal = await self.journal_service.journal_repo.find_by_id(journal_id)
            event_timezone = event_data.get("timezone")
            event_start_date = (
                event_date_in_timezone(journal.event_date_range.start, event_timezone)
                if journal is not None
                else None
            )
            event_end_date = (
                event_date_in_timezone(journal.event_date_range.end, event_timezone)
                if journal is not None
                else None
            )

            try:

                def _parse_time_str(time_str: str) -> dt_time:
                    """Parse HH:MM or HH:MM:SS time strings from HTML time inputs."""
                    parts = time_str.split(":")
                    if len(parts) == 2:  # noqa: PLR2004
                        hours, minutes = map(int, parts)
                        seconds = 0
                    elif len(parts) == 3:  # noqa: PLR2004
                        hours, minutes, seconds = map(int, parts)
                    else:
                        raise ValueError(f"Invalid time format: {time_str!r}")
                    return dt_time(hours, minutes, seconds)

                # Convert string times to time objects if provided
                start_time = None
                if event_data.get("start_time"):
                    start_time = _parse_time_str(event_data["start_time"])

                end_time = None
                if event_data.get("end_time"):
                    end_time = _parse_time_str(event_data["end_time"])

                calendar_info = CalendarInfo(
                    journal_id=journal_id,
                    calendar_id=UUID(event_data["calendar_id"]),
                    description=event_data.get("description"),
                    start_time=start_time,
                    end_time=end_time,
                    is_all_day=event_data.get("is_all_day", False),
                    location=event_data.get("location"),
                    timezone=event_data.get("timezone"),
                    sync_invitees=event_data.get("sync_invitees", False),
                    private_description=event_data.get("private_description", False),
                    event_state=EventState(
                        event_data.get("event_state") or EventState.CONFIRMED
                    ),
                    event_start_date=event_start_date,
                    event_end_date=event_end_date,
                )
                await self.calendar_info_repo.save(calendar_info)

                # Publish JournalUpdated event so Google Calendar worker can sync
                from app.core.journal.models.events import JournalUpdated

                calendar_sync_event = JournalUpdated(
                    journal_id=journal_id,
                    changed_fields={"calendar_info": True},
                    transaction=transaction,
                )
                await self.event_publisher.publish(calendar_sync_event)
            except (ValueError, KeyError) as exc:
                raise JournalValidationError(
                    "event", f"Invalid EVENT data: {exc}"
                ) from exc

        # PHOTO_ALBUM type data is integration-managed (Immich album sync) and is
        # not writable through this API. Fail fast rather than silently dropping
        # the payload so callers don't believe a write succeeded.
        if "photo_album" in normalized_type_data:
            raise JournalValidationError(
                "photo_album",
                "PHOTO_ALBUM data is managed by Immich sync and cannot be set",
            )

        # Process PLAN type data (shared with the update path so create and edit
        # apply identical document coercion + replace semantics).
        if "plan" in normalized_type_data:
            await helpers.update_plan_type_data(
                journal_id, normalized_type_data["plan"], self.plan_data_repo
            )

        # Process TRAVEL type data
        if "travel" in normalized_type_data:
            from core_shared.models.journals import TravelData

            # Payload for travel currently empty in UI, but create data if valid
            travel_data = await self.travel_data_repo.find_by_journal_id(journal_id)
            if not travel_data:
                travel_data = TravelData(journal_id=journal_id)
            await self.travel_data_repo.save(travel_data)

        # Process MOOD_RATING type data
        if "mood_rating" in normalized_type_data:
            from core_shared.models.journals import MoodData

            mood_payload = normalized_type_data["mood_rating"]
            mood_data = await self.mood_data_repo.find_by_journal_id(journal_id)
            if mood_data is None:
                mood_data = MoodData(journal_id=journal_id)

            updates: dict[str, Any] = {}
            for field in ("mood_value", "energy_level"):
                raw = mood_payload.get(field)
                if raw is None:
                    continue
                try:
                    updates[field] = int(raw)
                except (TypeError, ValueError) as exc:
                    raise JournalValidationError(field, "Must be an integer") from exc

            label = mood_payload.get("mood_label")
            if label:
                updates["mood_label"] = label

            # ``replace`` rather than attribute assignment: a dataclass only runs
            # __post_init__ when it is constructed, so assigning in place skipped
            # every bound the entity defines and left the column to reject the
            # value as a driver error.
            mood_data = dataclasses.replace(mood_data, **updates)

            await self.mood_data_repo.save(mood_data)

        # Process FITNESS type data
        if "fitness" in normalized_type_data:
            from core_shared.models.journals import FitnessData

            fitness_payload = normalized_type_data["fitness"]
            fitness_data = await self.fitness_data_repo.find_by_journal_id(journal_id)
            if fitness_data is None:
                fitness_data = FitnessData(journal_id=journal_id)

            numeric_fields = (
                "distance",
                "duration",
                "heart_rate_avg",
                "heart_rate_max",
                "elevation_gain",
                "elevation_loss",
                "calories",
            )
            fitness_updates: dict[str, Any] = {}
            for field in numeric_fields:
                if field not in fitness_payload:
                    continue
                value = fitness_payload[field]
                if value is None:
                    fitness_updates[field] = None
                    continue
                try:
                    fitness_updates[field] = int(value)
                except (TypeError, ValueError) as exc:
                    raise JournalValidationError(field, "Must be an integer") from exc

            if "strava_activity_id" in fitness_payload:
                fitness_updates["strava_activity_id"] = fitness_payload[
                    "strava_activity_id"
                ]

            fitness_data = dataclasses.replace(fitness_data, **fitness_updates)

            await self.fitness_data_repo.save(fitness_data)

        # Process OUTDOOR_ACTIVITY type data
        if "outdoor_activity" in normalized_type_data:
            from core_shared.models.journals import OutdoorActivityData

            outdoor_payload = normalized_type_data["outdoor_activity"]
            outdoor_data = await self.outdoor_activity_data_repo.find_by_journal_id(
                journal_id
            )
            if outdoor_data is None:
                outdoor_data = OutdoorActivityData(journal_id=journal_id)

            outdoor_updates = {
                field: outdoor_payload[field]
                for field in (
                    "weather_conditions",
                    "role",
                    "in_leadership_role",
                    "participant_notes",
                )
                if field in outdoor_payload
            }
            outdoor_data = dataclasses.replace(outdoor_data, **outdoor_updates)

            await self.outdoor_activity_data_repo.save(outdoor_data)

        # Process BUSHWALKING type data
        if "bushwalking" in normalized_type_data:
            from core_shared.models.journals import BushwalkingData

            bushwalking_payload = normalized_type_data["bushwalking"]
            bushwalking_data = await self.bushwalking_data_repo.find_by_journal_id(
                journal_id
            )
            if bushwalking_data is None:
                bushwalking_data = BushwalkingData(journal_id=journal_id)

            if "track_grading" in bushwalking_payload:
                bushwalking_data = dataclasses.replace(
                    bushwalking_data,
                    track_grading=bushwalking_payload["track_grading"],
                )

            await self.bushwalking_data_repo.save(bushwalking_data)

        # Process JOGGING type data
        if "jogging" in normalized_type_data:
            from core_shared.models.journals import JoggingData

            jogging_payload = normalized_type_data["jogging"]
            jogging_data = await self.jogging_data_repo.find_by_journal_id(journal_id)
            if jogging_data is None:
                jogging_data = JoggingData(journal_id=journal_id)

            if "pace" in jogging_payload:
                pace_raw = jogging_payload["pace"]
                pace: int | None = None
                if pace_raw is not None:
                    try:
                        pace = int(pace_raw)
                    except (TypeError, ValueError) as exc:
                        raise JournalValidationError(
                            "pace", "Must be an integer (seconds per km)"
                        ) from exc
                jogging_data = dataclasses.replace(jogging_data, pace=pace)

            await self.jogging_data_repo.save(jogging_data)

        # Process ABSEILING_TRIP type data
        if "abseiling_trip" in normalized_type_data:
            await helpers.update_abseiling_type_data(
                journal_id,
                "ABSEILING_TRIP",
                normalized_type_data["abseiling_trip"],
                self.abseiling_data_repo,
                self.abseil_pitch_repo,
            )

        # Process CANYONING type data
        if "canyoning" in normalized_type_data:
            await helpers.update_canyoning_type_data(
                journal_id,
                "CANYONING",
                normalized_type_data["canyoning"],
                self.canyoning_data_repo,
            )

        # Process CAVING type data
        if "caving" in normalized_type_data:
            await helpers.update_caving_type_data(
                journal_id,
                "CAVING",
                normalized_type_data["caving"],
                self.caving_data_repo,
            )

        # Process CANOEING type data
        if "canoeing" in normalized_type_data:
            await helpers.update_canoeing_type_data(
                journal_id,
                "CANOEING",
                normalized_type_data["canoeing"],
                self.canoeing_data_repo,
            )

        # Process CLIMBING type data
        if "climbing" in normalized_type_data:
            await helpers.update_climbing_type_data(
                journal_id,
                "CLIMBING",
                normalized_type_data["climbing"],
                self.climbing_data_repo,
            )

        # Process KAYAKING type data
        if "kayaking" in normalized_type_data:
            await helpers.update_kayaking_type_data(
                journal_id,
                "KAYAKING",
                normalized_type_data["kayaking"],
                self.kayaking_data_repo,
            )

        # Process CROSS_COUNTRY_SKIING type data
        if "cross_country_skiing" in normalized_type_data:
            await helpers.update_cross_country_skiing_type_data(
                journal_id,
                "CROSS_COUNTRY_SKIING",
                normalized_type_data["cross_country_skiing"],
                self.skiing_data_repo,
            )

        # Process OUTDOOR_PLANNING type data
        if "outdoor_planning" in normalized_type_data:
            await helpers.update_outdoor_planning_type_data(
                journal_id,
                "OUTDOOR_PLANNING",
                normalized_type_data["outdoor_planning"],
                self.outdoor_planning_data_repo,
            )

        # Process OUTDOOR_TRAINING type data
        if "outdoor_training" in normalized_type_data:
            await helpers.update_outdoor_training_type_data(
                journal_id,
                normalized_type_data["outdoor_training"],
                self.outdoor_training_data_repo,
            )

        # Process GEAR_MAINTENANCE type data
        if "gear_maintenance" in normalized_type_data:
            await helpers.update_gear_maintenance_type_data(
                journal_id,
                "GEAR_MAINTENANCE",
                normalized_type_data["gear_maintenance"],
                self.gear_maintenance_data_repo,
            )

        # Process GEAR_USAGE type data
        if "gear_usage" in normalized_type_data:
            await helpers.update_gear_usage_type_data(
                journal_id,
                "GEAR_USAGE",
                normalized_type_data["gear_usage"],
                self.gear_usage_data_repo,
            )

    async def _process_journal_contact_relationships(
        self,
        journal_id: int,
        contacts_data: list[dict[str, Any]],
        transaction: AsyncConnection,
        *,
        user_id: str,
    ) -> None:
        """Create contact relationships for a journal, skipping invalid items.

        Each relationship is wrapped in a SAVEPOINT so a missing contact or a
        unique-constraint violation rolls back only that item, not the whole
        composite write. ``user_id`` is the journal's owner: another user's
        contact is skipped exactly as a missing one is.
        """
        for contact_data in contacts_data:
            try:
                # Extract contact_id and relationship_type from attributes
                # contact_data is a dict from JSON, not a Pydantic model
                if "attributes" in contact_data:
                    attrs = contact_data["attributes"]
                    contact_id = int(attrs["contact_id"])
                    relationship_type = JournalContactRelationshipType[
                        attrs["relationship_type"]
                    ]

                    # Parse status and role if present
                    from core_shared.models.journals.attendee_status import (
                        AttendeeStatus,
                    )
                    from core_shared.models.journals.contact_event_role import (
                        ContactEventRole,
                    )

                    status, role = None, None
                    status_raw = attrs.get("status")
                    if isinstance(status_raw, str):
                        try:
                            status = AttendeeStatus[status_raw.upper()]
                        except KeyError:
                            logger.warning(
                                "Invalid AttendeeStatus",
                                status=status_raw,
                                journal_id=journal_id,
                                contact_id=contact_id,
                            )

                    role_raw = attrs.get("role")
                    if isinstance(role_raw, str):
                        try:
                            role = ContactEventRole[role_raw.upper()]
                        except KeyError:
                            logger.warning(
                                "Invalid ContactEventRole",
                                role=role_raw,
                                journal_id=journal_id,
                                contact_id=contact_id,
                            )

                    # Create the relationship using a SAVEPOINT to prevent
                    # aborting the unit of work if a contact is missing or a
                    # unique constraint is violated.
                    relationship = JournalContactRelationship(
                        journal_id=journal_id,
                        contact_id=contact_id,
                        relationship_type=relationship_type,
                        status=status,
                        role=role,
                    )
                    try:
                        async with savepoint(transaction):
                            await self.journal_contact_service.add_contact_to_journal(
                                relationship, user_id=user_id, transaction=transaction
                            )
                    except ContactNotFoundError, IntegrityError:
                        # Log error and ignore; the savepoint handles the rollback
                        logger.warning(
                            "Invalid journal contact relationship ignored",
                            journal_id=journal_id,
                            contact_id=contact_id,
                        )

            except ValueError, KeyError, AttributeError, TypeError:
                # Invalid contact relationship payload, skip
                pass

    async def _process_journal_tags(
        self,
        journal_id: int,
        tags: list[str],
        transaction: AsyncConnection,
        *,
        user_id: str,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> None:
        """Find-or-create each tag by name and assign it to the journal.

        Names resolve among the tags of ``user_id`` (the journal's owner), so
        another user's tag of the same name is never attached.

        Each tag is wrapped in a SAVEPOINT so a failure (e.g. a duplicate-name
        race on insert) rolls back just that statement and leaves the surrounding
        transaction usable — the error then propagates cleanly rather than
        poisoning the whole composite unit of work. The error is NOT swallowed:
        a failing tag still aborts the composite write. Tag lookup is
        case-insensitive (``tag_repo.find_by_name``); a missing tag is created
        with the default grey colour, mirroring the previous MCP tool behaviour,
        and is owned by ``user_id`` — the journal's owner.

        The assignment itself goes through :class:`JournalTagService` so the
        ``JournalTagAssigned`` history event is published from one place, whichever
        path (REST relationship endpoint or MCP composite write) reached it.
        """
        for tag_name in tags:
            async with savepoint(transaction):
                tag = await self.tag_repo.find_by_name(tag_name, user_id=user_id)
                if tag is None:
                    tag = await self.tag_repo.save(
                        JournalTag(
                            id=None, name=tag_name, color="#808080", user_id=user_id
                        )
                    )
                if tag.id is not None:
                    await self.tag_service.assign_tag(
                        journal_id,
                        tag.id,
                        transaction,
                        user_id=user_id,
                        source=source,
                        changed_by=changed_by,
                    )

    # Tables whose presence marks a journal type, used to detect current types
    # for replace-all updates. Must cover every type that
    # ``_create_type_specific_data`` / ``_delete_type_specific_data`` can
    # add/remove, otherwise a replace-all update would fail to detect (and so
    # leave behind) a dropped type. PHOTO_ALBUM is intentionally omitted: it is
    # Immich-synced and must not be removed/created through this write path.
    def _type_presence_repos(self) -> list[tuple[JournalType, Any]]:
        return [
            (JournalType.EVENT, self.calendar_info_repo),
            (JournalType.MOOD_RATING, self.mood_data_repo),
            (JournalType.PLAN, self.plan_data_repo),
            (JournalType.TRAVEL, self.travel_data_repo),
            (JournalType.FITNESS, self.fitness_data_repo),
            (JournalType.OUTDOOR_ACTIVITY, self.outdoor_activity_data_repo),
            (JournalType.BUSHWALKING, self.bushwalking_data_repo),
            (JournalType.JOGGING, self.jogging_data_repo),
            (JournalType.ABSEILING_TRIP, self.abseiling_data_repo),
            (JournalType.CAVING, self.caving_data_repo),
            (JournalType.CANYONING, self.canyoning_data_repo),
            (JournalType.CANOEING, self.canoeing_data_repo),
            (JournalType.CLIMBING, self.climbing_data_repo),
            (JournalType.KAYAKING, self.kayaking_data_repo),
            (JournalType.CROSS_COUNTRY_SKIING, self.skiing_data_repo),
            (JournalType.SNORKELLING, self.snorkelling_data_repo),
            (JournalType.DIVING, self.diving_data_repo),
            (JournalType.DOWNHILL_SKIING, self.downhill_skiing_data_repo),
            (JournalType.OUTDOOR_PLANNING, self.outdoor_planning_data_repo),
            (JournalType.OUTDOOR_TRAINING, self.outdoor_training_data_repo),
            (JournalType.GEAR_MAINTENANCE, self.gear_maintenance_data_repo),
            (JournalType.GEAR_USAGE, self.gear_usage_data_repo),
        ]

    async def _get_current_types(self, journal_id: int) -> set[JournalType]:
        """Detect a journal's current types by which type-data rows exist.

        Type membership is represented by the presence of a type-specific data
        row (there is no dedicated types table).
        """
        current: set[JournalType] = set()
        for journal_type, repo in self._type_presence_repos():
            if await repo.find_by_journal_id(journal_id) is not None:
                current.add(journal_type)
        return current

    async def _replace_journal_types(
        self,
        journal_id: int,
        types: list[str],
        type_data: dict[str, Any] | None,
        transaction: AsyncConnection,
        *,
        changed_by: str,
        source: Provenance,
    ) -> TypeReplaceReport:
        """Replace the journal's types with ``types`` (replace-all semantics).

        The requested list is closed over its dependencies *before* diffing, so
        re-typing BUSHWALKING → CANYONING keeps the FITNESS / OUTDOOR_ACTIVITY /
        BUSHWALKING rows (and their data, e.g. the Strava link) rather than
        deleting them and re-adding empty rows as CANYONING's dependencies.

        Types present but no longer desired are removed (their type-data row
        deleted) and reported, along with the tracked fields that held a value;
        newly desired types are added (with auto-resolved dependencies) and
        given default rows; finally any supplied ``type_data`` is applied.

        An unparseable type string raises rather than being skipped: silently
        dropping it from ``desired`` would make ``current - desired`` remove
        (and delete the data of) more types than the client intended. Callers
        validate upfront, so this is a defensive guard against an incomplete set.
        """
        desired: set[JournalType] = set()
        for type_str in types:
            try:
                desired.add(helpers.parse_journal_type(type_str))
            except (ValueError, KeyError) as exc:
                raise JournalValidationError(
                    "types", f"Invalid journal type: {type_str}"
                ) from exc

        desired = expand_type_dependencies(desired)
        current = await self._get_current_types(journal_id)

        # GEAR_* types cannot be created with a default row, so adding one without
        # accompanying type_data would silently no-op. Fail fast with a clear error
        # (mirrors the create tool's upfront validation).
        normalized_type_data = {k.lower(): v for k, v in (type_data or {}).items()}
        for journal_type in desired - current:
            if journal_type in (
                JournalType.GEAR_MAINTENANCE,
                JournalType.GEAR_USAGE,
            ) and not normalized_type_data.get(journal_type.value):
                raise JournalValidationError(
                    journal_type.value,
                    f"Type {journal_type.value.upper()} requires corresponding "
                    "non-empty type_data when added",
                )

        types_removed: list[str] = []
        type_data_discarded: dict[str, list[str]] = {}
        for journal_type in sorted(current - desired, key=lambda t: t.value):
            populated = await self._populated_tracked_fields(journal_type, journal_id)
            await self.journal_service.remove_type_from_journal(
                journal_id,
                journal_type,
                transaction,
                changed_by=changed_by,
                source=source,
            )
            await self._delete_type_specific_data(journal_type, journal_id)
            types_removed.append(journal_type.value)
            if populated:
                type_data_discarded[journal_type.value] = populated

        for journal_type in sorted(desired - current, key=lambda t: t.value):
            if journal_type == JournalType.NOTE:
                continue
            added_types = await self.journal_service.add_type_to_journal(
                journal_id,
                journal_type,
                transaction,
                changed_by=changed_by,
                source=source,
            )
            for added_type in added_types:
                await self._create_type_specific_data(added_type, journal_id)

        # Only apply type-data for types that remain after the replace. A stray
        # key for a type not in `types` would otherwise recreate that type's row
        # and defeat the replace-all semantics.
        desired_values = {jt.value for jt in desired}
        scoped_type_data = {
            key: value
            for key, value in normalized_type_data.items()
            if key in desired_values
        }
        if scoped_type_data:
            await self._process_journal_type_data(
                journal_id, scoped_type_data, transaction
            )

        return TypeReplaceReport(
            types_removed=types_removed, type_data_discarded=type_data_discarded
        )

    async def _populated_tracked_fields(
        self, journal_type: JournalType, journal_id: int
    ) -> list[str]:
        """Tracked fields and child collections of ``journal_type`` holding a value."""
        populated: list[str] = []
        tracked = _TYPE_DATA_TRACKED_FIELDS.get(journal_type, ())
        repo = self._type_data_repo(journal_type) if tracked else None
        row = await repo.find_by_journal_id(journal_id) if repo is not None else None
        if row is not None:
            # None, "" and False are all "never set": boolean columns default to
            # false, so reporting them would bury the fields that actually held
            # data. Checked by identity for False so a real 0 is still reported.
            populated.extend(
                field
                for field in tracked
                if not _is_unpopulated(getattr(row, field, None))
            )
        for spec in _TYPE_DATA_COLLECTIONS.get(journal_type, ()):
            if await self._load_collection_rows(
                journal_type, spec.field_name, journal_id
            ):
                populated.append(spec.field_name)
        return populated

    async def _replace_contact_relationships(
        self,
        journal_id: int,
        relationships: list[dict[str, Any]],
        transaction: AsyncConnection,
        *,
        user_id: str,
    ) -> None:
        """Remove all existing contact relationships, then add the provided set."""
        repo = self.journal_contact_service.contact_relationship_repo
        existing = await repo.get_by_journal(journal_id)
        for rel in existing:
            await self.journal_contact_service.remove_contact_from_journal(
                rel.journal_id if rel.journal_id is not None else journal_id,
                rel.contact_id,
                rel.relationship_type,
                transaction=transaction,
            )
        await self._process_journal_contact_relationships(
            journal_id, relationships, transaction, user_id=user_id
        )

    async def _replace_journal_tags(
        self,
        journal_id: int,
        tags: list[str],
        transaction: AsyncConnection,
        *,
        user_id: str,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> None:
        """Make the journal's tags exactly ``tags``, touching only what changed.

        Deliberately a diff rather than remove-all-then-re-add: assignment and
        removal now publish history events, and re-sending an unchanged tag list
        (the common case for an MCP update that edits some other field) would
        otherwise write a bogus "Removed Tags"/"Added Tags" pair into the activity
        feed for a change that never happened.

        Names are folded with ``str.lower`` rather than ``str.casefold`` so the diff
        agrees with ``tag_repo.find_by_name``, which matches on SQL ``LOWER()``.
        ``casefold`` is more aggressive (``ß`` folds to ``ss``), so a name it
        collapsed but ``LOWER()`` would not would be dropped from ``arriving`` and
        silently never assigned.
        """
        desired = {name.lower() for name in tags}
        existing = {
            tag.name.lower(): tag
            for tag in await self.tag_repo.get_tags_for_journal(journal_id)
        }

        for folded, tag in existing.items():
            if tag.id is not None and folded not in desired:
                await self.tag_service.remove_tag(
                    journal_id,
                    tag.id,
                    transaction,
                    user_id=user_id,
                    source=source,
                    changed_by=changed_by,
                )

        arriving = [name for name in tags if name.lower() not in existing]
        await self._process_journal_tags(
            journal_id,
            arriving,
            transaction,
            user_id=user_id,
            changed_by=changed_by,
            source=source,
        )

    async def _create_type_specific_data(
        self, journal_type: JournalType, journal_id: int
    ) -> None:
        """Create the default type-specific data row for a journal type."""
        await helpers.create_type_specific_data(
            journal_type,
            journal_id,
            self.mood_data_repo,
            self.plan_data_repo,
            self.travel_data_repo,
            self.fitness_data_repo,
            self.outdoor_activity_data_repo,
            self.bushwalking_data_repo,
            self.jogging_data_repo,
            self.abseiling_data_repo,
            self.abseil_pitch_repo,
            self.canyoning_data_repo,
            self.caving_data_repo,
            self.canoeing_data_repo,
            self.climbing_data_repo,
            self.kayaking_data_repo,
            self.skiing_data_repo,
            self.snorkelling_data_repo,
            self.diving_data_repo,
            self.downhill_skiing_data_repo,
            self.outdoor_planning_data_repo,
            self.outdoor_training_data_repo,
            self.gear_maintenance_data_repo,
            self.gear_usage_data_repo,
        )

    async def _delete_type_specific_data(
        self, journal_type: JournalType, journal_id: int
    ) -> None:
        """Delete the type-specific data row for a journal type."""
        if journal_type == JournalType.EVENT:
            # EVENT has no row in the generic helper; its presence marker is the
            # journal_calendar_info row, so it must be removed here for the type
            # to actually be gone (e.g. on a replace-all update that drops EVENT).
            await self.calendar_info_repo.delete(journal_id)
            return
        await helpers.delete_type_specific_data(
            journal_type,
            journal_id,
            self.mood_data_repo,
            self.plan_data_repo,
            self.travel_data_repo,
            self.photo_album_data_repo,
            self.fitness_data_repo,
            self.outdoor_activity_data_repo,
            self.bushwalking_data_repo,
            self.jogging_data_repo,
            self.abseiling_data_repo,
            self.abseil_pitch_repo,
            self.canyoning_data_repo,
            self.caving_data_repo,
            self.canoeing_data_repo,
            self.climbing_data_repo,
            self.kayaking_data_repo,
            self.skiing_data_repo,
            self.snorkelling_data_repo,
            self.diving_data_repo,
            self.downhill_skiing_data_repo,
            self.outdoor_planning_data_repo,
            self.outdoor_training_data_repo,
            self.gear_maintenance_data_repo,
            self.gear_usage_data_repo,
        )
