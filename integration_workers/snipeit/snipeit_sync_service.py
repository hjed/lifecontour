"""
Snipe-IT Sync Service — orchestrates gear item and maintenance import.

Fetches assets and maintenance records from the Snipe-IT API, transforms
them using ``SnipeItDataTransformer`` / ``SnipeItMaintenanceTransformer``,
and upserts them into the database. Sync state is tracked via ``SyncMetadata``.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
from collections.abc import AsyncIterator, Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time
from functools import partial
from typing import Any, Literal, NamedTuple, assert_never
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import structlog
from core_shared.integration_constants import SyntheticCalendar, synthetic_calendar_id
from core_shared.models.journals.calendar_info import event_date_in_timezone
from core_shared.repositories.integration_link_repository import (
    IntegrationLinkRepository,
)
from core_shared.repositories.maintenance_record_repository import (
    RECORD_CREATED_KEY,
    RECORD_FOLLOWED_JOURNAL_KEY,
    RECORD_GEAR_ITEM_KEY,
    RECORD_LISTED_BY_KEY,
    RECORD_PULLED_GEAR_ITEM_KEY,
    RECORD_REMOVAL_STARTED_KEY,
    MaintenanceRecordRepository,
    followed_gear_item,
    record_gear_item,
)
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAliasRepository,
)
from core_shared.sync_base import (
    PENDING_IMPORT_KEY,
    SYNCED_ENTRIES_KEY,
    parse_reference_data,
    pending_import,
    recorded_synced_entries,
    remote_unchanged_since_sync,
    serialise_synced_entries,
)
from sqlalchemy import text

import maintenance_merge
from asset_merge import (
    AssetValues,
    base_after,
    base_of,
    holds_other_values,
    merge_pull,
    merge_push,
    payload_for,
    pull_base,
    push_base,
)
from maintenance_records import JournalGear, MaintenanceRecord, plan_maintenance
from snipeit_api_client import SnipeItAPIClient, SnipeItAPIError
from snipeit_data_transformer import SnipeItDataTransformer, TransformResult
from snipeit_maintenance_transformer import SnipeItMaintenanceTransformer
from snipeit_models import (
    SNIPEIT_DATETIME_FORMAT,
    SnipeItActivity,
    SnipeItAsset,
    SnipeItAssetStatusFilter,
    SnipeItDateObject,
    SnipeItMaintenance,
    parse_wall_clock,
)
from snipeit_rate_limiter import SnipeItRateLimitError
from snipeit_sync_window import ListedRecord

logger = structlog.get_logger(__name__)

# Maximum assets per Snipe-IT API page
_PAGE_SIZE = 50

# Most activity-report pages searched for an existing checkout or check-in
_ACTIVITY_MAX_PAGES = 10

# Most maintenance-list pages searched for a record an earlier push created
_MAINTENANCE_MAX_PAGES = 10


def _resolve_zone(*candidates: object) -> str | None:
    """Return the first candidate naming a zone ``ZoneInfo`` can load, else ``None``.

    Settings are user input and a row column may be absent, so anything that is
    not a loadable zone name is skipped rather than trusted.
    """
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate:
            continue
        try:
            ZoneInfo(candidate)
        except (ZoneInfoNotFoundError, ValueError):
            continue
        return candidate
    return None


def _local_date(value: date | datetime | str | None, zone: str | None) -> date | None:
    """Return the calendar date ``value`` falls on in ``zone``.

    Journal date ranges are stored as the UTC instant of a *local* midnight, so
    taking the date of the stored UTC value lands a day early east of UTC.
    Plain dates are already calendar dates; strings are read by their ISO date
    prefix. Returns ``None`` for missing or unparseable input.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return event_date_in_timezone(value, zone)
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _format_date_for_snipeit(
    value: date | datetime | str | None, zone: str | None
) -> str | None:
    """Format ``value`` as the ``YYYY-MM-DD`` local date the Snipe-IT API takes."""
    local = _local_date(value, zone)
    return local.isoformat() if local else None


# ``reference_data`` key of the asset dates read before a checkout.
_ASSET_DATES_BEFORE = "asset_dates_before"

# ``reference_data`` key marking a checkout whose POST may have reached Snipe-IT
# before its log entry was claimed.
_POSTING = "posting"

# ``reference_data`` key of a check-in's asset-date restore that failed on a
# transient error, kept for the pair's next reconcile to retry.
_PENDING_ASSET_DATES = "pending_asset_dates"


def _snipeit_zone(row: Any) -> str | None:
    """Return the zone every date and time sent to Snipe-IT is read in.

    Snipe-IT stores dates and times naive in its server's zone, which its API
    does not expose. The user's configured zone stands in for it (``None``, i.e.
    UTC, when unset). One zone is used for every value, even for an event in
    another zone: a checkout's time and the date its log is looked up by must
    land on the same day.
    """
    return _resolve_zone(getattr(row, "user_timezone", None))


def _snipeit_wall_clock(
    value: date | datetime | None, zone: str | None
) -> datetime | None:
    """Return ``value`` as a naive wall-clock datetime in ``zone``.

    Naive datetimes are UTC (the storage convention); a plain date is its
    midnight. ``zone`` must be loadable (see :func:`_snipeit_zone`).
    """
    if value is None:
        return None
    if not isinstance(value, datetime):
        return datetime.combine(value, time())
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(ZoneInfo(zone) if zone else UTC).replace(tzinfo=None)


def _format_wall_clock(value: datetime | None) -> str | None:
    """Format a naive wall-clock datetime the way Snipe-IT stores it."""
    return value.strftime(SNIPEIT_DATETIME_FORMAT) if value else None


def _snipeit_datetime(value: date | datetime | None, zone: str | None) -> str | None:
    """Format ``value`` as the naive ``Y-m-d H:i:s`` wall-clock time in ``zone``."""
    return _format_wall_clock(_snipeit_wall_clock(value, zone))


def _activity_matches_time(
    activity: SnipeItActivity, at: str | None, *, exact: bool = False
) -> bool:
    """Whether ``activity`` may be the log entry of an action at wall-clock ``at``.

    A checkout the worker posts carries its time of day, so an entry at another
    time is another usage of the asset that day. An entry at midnight was
    entered as a date (by hand, or posted before times were sent) and matches
    any time of that day, unless ``exact`` asks for the entry of one checkout.
    An entry with no action time (dated today) and a lookup with no ``at``
    (check-ins keep no time of day) are not constrained.
    """
    wall_clock = activity.action_wall_clock
    if at is None or wall_clock is None:
        return True
    if wall_clock == at:
        return True
    return not exact and wall_clock.endswith(" 00:00:00")


async def _fetch_journal_row(session: Any, journal_id: int) -> Any:
    """Fetch a journal's title, content and dates, with the zone they are sent in."""
    result = await session.execute(
        text("""
            SELECT j.title, j.content,
                   j.event_date_range_start, j.event_date_range_end,
                   us.timezone AS user_timezone
            FROM journals j
            LEFT JOIN user_settings us ON us.user_id = j.user_id
            WHERE j.id = :journal_id
        """),
        {"journal_id": journal_id},
    )
    return result.fetchone()


# UTC-12, the last zone to reach each date: no server's date is behind it.
_EARLIEST_ZONE = ZoneInfo("Etc/GMT+12")


def _snipeit_checkin_at(
    local_checkin: date | None, *, now: datetime | None = None
) -> date | None:
    """Return the historical ``checkin_at`` to send Snipe-IT, or ``None`` for "now".

    Snipe-IT compares ``checkin_at`` with its own server date, whose zone we do
    not know, and must never be sent a date it reads as the future. A date is
    only sent once it has passed at UTC-12, by which point it has passed on
    every server; a more recent return is stamped at the server's time instead.
    """
    if local_checkin is None:
        return None
    earliest_today = (now or datetime.now(tz=UTC)).astimezone(_EARLIEST_ZONE).date()
    return local_checkin if local_checkin < earliest_today else None


def _checkout_asset_id(external_id: object) -> int | None:
    """Return the asset id in a ``snipeit_checkout:{asset}:{journal}`` external id."""
    try:
        return int(str(external_id).split(":")[1])
    except (ValueError, IndexError):
        return None


def _asset_id(external_id: object) -> int | None:
    """An asset's Snipe-IT id from its ``snipeit`` sync row, if it is one."""
    try:
        return int(str(external_id)) if external_id is not None else None
    except ValueError:
        return None


class GearUsagePair(NamedTuple):
    """One gear item's use on a journal, as Snipe-IT records it.

    A GEAR_USAGE journal lists many gear items; Snipe-IT gets one checkout and
    check-in per (journal, asset). The pair's sync rows are keyed by these ids.
    """

    journal_id: int
    asset_id: int

    @property
    def checkout_external_id(self) -> str:
        return f"snipeit_checkout:{self.asset_id}:{self.journal_id}"

    @property
    def checkin_external_id(self) -> str:
        return f"snipeit_checkin:{self.asset_id}:{self.journal_id}"


@dataclass(frozen=True)
class _GearUsage:
    """A gear item listed on a journal, with the Snipe-IT asset it syncs to."""

    gear_item_id: str
    checkout_date: datetime | None
    checkin_date: datetime | None
    asset_id: int | None


# The check-in row of a checkout row, matched on the same (asset, journal).
_CHECKIN_OF_CHECKOUT = (
    "ci.user_id = co.user_id "
    "AND ci.integration_source = 'snipeit_checkin' "
    "AND ci.external_id = replace(co.external_id, 'snipeit_checkout:', "
    "'snipeit_checkin:')"
)


def _usage_period_has_ended(
    value: date | datetime | str | None, *, now: datetime | None = None
) -> bool:
    """Return ``True`` if the usage period end ``value`` is in the past.

    Compares full timestamps against ``now`` (consistent with the periodic
    sweep's ``COALESCE(...) < now()`` query), so a check-in time earlier *today*
    is correctly treated as past — a date-only comparison would leave the asset
    checked out until the next calendar day. Naive datetimes are assumed UTC.
    Returns ``False`` for falsy/unparseable inputs.
    """
    if value is None:
        return False
    now = now or datetime.now(tz=UTC)
    # ``datetime`` must be checked before ``date`` (datetime subclasses date).
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value < now
    if isinstance(value, date):
        return value < now.date()
    # String fallback: only a valid ISO date prefix is comparable; anything
    # else is treated as not-past rather than risking a lexicographic mishit.
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return False
    return parsed < now.date()


# Internal signalling exceptions
class _AssetSkipped(Exception):
    """Raised when an asset was already imported (dedup)."""


class _AssetFailed(Exception):
    """Raised when an asset failed after all retries."""


class _MaintenanceSkipped(Exception):
    """Raised when a maintenance record was already imported (dedup)."""


class _MaintenanceFailed(Exception):
    """Raised when a maintenance record failed after all retries."""


# How long a pending checkout or check-in lock counts as held by a live worker.
# An older lock is assumed abandoned (its worker died) and is retaken, so the
# stream consumer's retry budget must outlast it (see stream_consumer_tasks).
IN_FLIGHT_LOCK_SECONDS = 300

# What releases a pending lock: any error, and the cancellation arq's job timeout
# delivers (a ``BaseException``), which would otherwise leave the lock held until
# ``IN_FLIGHT_LOCK_SECONDS`` passed.
_RELEASES_LOCK = (Exception, asyncio.CancelledError)


def _failure_message(exc: BaseException) -> str:
    """Return the ``error_message`` for a released lock; a cancel has no text."""
    return str(exc)[:255] or type(exc).__name__


# Starts the ``error_message`` of a failed checkout or check-in that retrying will
# not fix: missing or inverted dates, or an asset Snipe-IT refuses or does not
# have. The periodic sweep skips these; an edit to the journal still retries a
# checkout, since the edit may be what fixes it.
TERMINAL_ERROR_PREFIX = "Terminal:"


class SnipeItSyncInProgress(Exception):
    """Raised when another worker holds a journal's Snipe-IT checkout.

    That worker may be recording older dates than the event that met it, so the
    event must be retried rather than dropped; the stream consumer redelivers it.
    """


_JOURNAL_DELETED_NOTE = "Gear usage journal deleted"


def _raise_if_checkout_in_flight(pair: GearUsagePair, checkout_row: Any) -> None:
    """Raise while a pair's pending checkout is still within its in-flight lock.

    Its post may yet succeed, so the pair must not be released under it.
    """
    if (
        checkout_row.sync_status == "pending"
        and checkout_row.age_seconds is not None
        and checkout_row.age_seconds < IN_FLIGHT_LOCK_SECONDS
    ):
        raise SnipeItSyncInProgress(
            f"Checkout of {pair.checkout_external_id} is in flight"
        )


_TRANSIENT_EXCEPTIONS: tuple[type[BaseException], ...] = (
    TimeoutError,
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.ReadError,
    httpx.WriteError,
    ConnectionError,
    OSError,
)


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, _TRANSIENT_EXCEPTIONS):
        return True
    if isinstance(exc, SnipeItAPIError) and exc.status_code >= 500:
        return True
    return False


def _is_restore_retryable(exc: Exception) -> bool:
    """Whether a failed asset-date restore may succeed if sent again later.

    A rate limit that outlasted the client's own retries counts, as does any
    transient error; a PATCH Snipe-IT rejected would only be rejected again.
    """
    return isinstance(exc, SnipeItRateLimitError) or _is_transient_error(exc)


_MAX_ASSET_RETRIES = 3
_RETRY_BACKOFF_BASE = 2.0

# The integration source of inbound maintenance syncs. The backend records it as
# ``changed_by`` on every journal update it applies from one, which is how the
# consumer tells a Snipe-IT-applied update from a user's edit.
INBOUND_SYNC_CHANGED_BY = "snipeit_maintenance"

# How long an import's sync row has to be answered with a journal link before
# the record is imported again instead.
#
# A row with no link means one of two things, and nothing in the schema tells
# them apart: the backend has not turned the event this row last wrote into a
# link yet, or the journal that link belonged to has been deleted. The row's
# ``last_synced_at`` is when that event was enqueued — an import writes it and
# nothing else does, since a push of an imported journal deliberately leaves
# the row alone — so its age is how long that event has gone unanswered.
#
# This only decides whether to wait or to import; nothing depends on it for
# correctness. No length of grace could: a create delivered and not
# acknowledged before the backend's consumer died can arrive after any amount
# of time, once that consumer is back. What keeps it from overwriting the
# journal the import creates is the backend, which applies a maintenance event
# only while this row still records that event's hash (see
# ``JournalOutboxEventProcessor._is_superseded_snipeit_maintenance``). The
# grace just keeps a sync from re-sending a create the backend is about to
# answer anyway.
IMPORT_LINK_GRACE_SECONDS = 900


def _snipeit_maintenance_id(external_id: str) -> int | None:
    """Return the Snipe-IT maintenance id in a ``snipeit_maint:{id}`` external id."""
    prefix, _, maintenance_id = external_id.partition(":")
    if prefix != "snipeit_maint" or not maintenance_id.isdigit():
        return None
    return int(maintenance_id)


# Integration source of the claim a maintenance push writes before posting. A
# claim row names its journal (``internal_uuid``) and is keyed by journal and
# asset. Claims written before a journal could hold several gear items are keyed
# by journal alone; their ``reference_data`` names the asset.
_MAINTENANCE_CLAIM_SOURCE = "snipeit_maintenance_claim"

_CLAIM_ON_ASSET = """(
    external_id = :claim_id
    OR (external_id = :journal_id
        AND CASE WHEN reference_data IS JSON OBJECT
                 THEN reference_data::jsonb ->> 'asset_id'
            END = :asset_id)
)"""


def _claim_on_asset_params(journal_id: int, asset_id: int) -> dict[str, str]:
    """The parameters ``_CLAIM_ON_ASSET`` takes."""
    return {
        "claim_id": f"{journal_id}:{asset_id}",
        "journal_id": str(journal_id),
        "asset_id": str(asset_id),
    }


@dataclass(frozen=True)
class MaintenanceClaim:
    """The Snipe-IT maintenance record a journal's push is creating.

    Written on the journal's claim row before the record is posted and removed
    once the record's own sync row is written, so an attempt that fails after
    the POST still says what its record looks like.

    Attributes:
        asset_id: The Snipe-IT asset the record is on.
        title: The title sent, unescaped.
        start_date: The ``YYYY-MM-DD`` start date sent, if any.
    """

    asset_id: int
    title: str
    start_date: str | None

    @classmethod
    def for_payload(cls, asset_id: int, payload: dict[str, Any]) -> MaintenanceClaim:
        """The claim for posting ``payload`` on asset ``asset_id``."""
        return cls(
            asset_id=asset_id,
            title=str(payload["name"]),
            start_date=payload.get("start_date"),
        )

    def matches(self, maintenance: SnipeItMaintenance) -> bool:
        """Whether ``maintenance``, as Snipe-IT returns it, is the claimed record.

        Snipe-IT HTML-escapes titles on output but stores what it is sent.
        """
        return (
            maintenance.asset_id == self.asset_id
            and maintenance.title is not None
            and html.unescape(maintenance.title) == self.title
            and maintenance.start_date_str == self.start_date
        )

    def to_reference(self) -> str:
        """The claim as a claim row's ``reference_data``."""
        return json.dumps(
            {
                "asset_id": self.asset_id,
                "title": self.title,
                "start_date": self.start_date,
            }
        )

    @classmethod
    def from_reference(cls, reference_data: object) -> MaintenanceClaim | None:
        """Read a claim row's ``reference_data``, or ``None`` when it holds no claim."""
        if not isinstance(reference_data, str):
            return None
        try:
            data = json.loads(reference_data)
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        asset_id = data.get("asset_id")
        title = data.get("title")
        start_date = data.get("start_date")
        if (
            not isinstance(asset_id, int)
            or not isinstance(title, str)
            or not (start_date is None or isinstance(start_date, str))
        ):
            return None
        return cls(asset_id=asset_id, title=title, start_date=start_date)


class JournalMaintenanceClaim(NamedTuple):
    """A live claim, with the journal and the gear item its record is for."""

    journal_id: int
    gear_item_id: str
    claim: MaintenanceClaim


def _synced_since(row: Any, read_before: tuple[str, str | None] | None) -> bool:
    """Whether a push synced the record after a pull read its row (#1898).

    The pull's fetched copy may then predate the push: merging it against the
    push's base would read the push's own edit as one Snipe-IT reverted. The
    pull leaves the record for the next pull, which fetches it again.
    """
    state = None if row is None else (row.version_hash, row.reference_data)
    return state != read_before


# ``reference_data`` key of the zone a maintenance's dates were last agreed in.
_SYNCED_ZONE = "synced_zone"


def _zone_name(zone: str | None) -> str:
    return zone or "UTC"


def _synced_zone(reference_data: str | None) -> str | None:
    zone = parse_reference_data(reference_data).get(_SYNCED_ZONE)
    return zone if isinstance(zone, str) else None


def _raise_if_it_would_meet_every_record(exc: SnipeItAPIError) -> None:
    """Raise an error that would meet every record, not just the one asked about.

    A 500 is not one: Snipe-IT answers it for a single record it fails on.
    """
    if exc.status_code == 401 or exc.status_code > 500:
        raise exc


def _zone_window(reference_data: str | None, zone: str | None) -> bool:
    """Whether a maintenance's dates were agreed in a zone other than ``zone``.

    A row that records no zone was synced before zones were recorded; the
    pull re-anchored every import whenever the zone changed, so its dates are
    in the current one.
    """
    synced = _synced_zone(reference_data)
    return synced is not None and synced != _zone_name(zone)


def _keep_journal_values(
    context: MaintenancePushContext,
    kept: frozenset[maintenance_merge.MaintenanceField],
    journal_data: dict[str, Any],
    gear_maintenance_data: dict[str, Any],
) -> None:
    """Put the journal's own value of each ``kept`` field into what a pull applies."""
    journal = context.journal
    for field in kept:
        match field:
            case "name":
                journal_data["title"] = journal.title or ""
            case "notes":
                journal_data["content"] = journal.content or ""
            case "asset_maintenance_type":
                gear_maintenance_data["maintenance_type"] = (
                    context.maintenance.maintenance_type
                )
            # A journal without the date keeps the record's: the import
            # always gives it one.
            case "start_date" if journal.event_date_range_start:
                journal_data["event_date_range_start"] = (
                    journal.event_date_range_start.isoformat()
                )
            case "completion_date" if journal.event_date_range_end:
                journal_data["event_date_range_end"] = (
                    journal.event_date_range_end.isoformat()
                )
            case "start_date" | "completion_date":
                pass
            case _:
                assert_never(field)


def _payload_version_hash(payload: dict[str, Any]) -> str:
    """The ``version_hash`` a push row records for the maintenance values ``payload``."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _snipeit_record_payload(maintenance: SnipeItMaintenance) -> dict[str, Any]:
    """A Snipe-IT maintenance's own values, in the shape a push sends them.

    Hashed for a linked record's push row, so the row says what the record
    holds rather than what the journal holds.
    """
    payload: dict[str, Any] = {
        "name": html.unescape(maintenance.title or ""),
        "notes": html.unescape(maintenance.notes or ""),
        "asset_maintenance_type": maintenance.asset_maintenance_type,
    }
    if maintenance.start_date_str:
        payload["start_date"] = maintenance.start_date_str
    if maintenance.completion_date_str:
        payload["completion_date"] = maintenance.completion_date_str
    return payload


async def _maintenance_sync_reference(
    session: Any, external_id: str, *, user_id: str
) -> str | None:
    """The ``reference_data`` of a maintenance record's sync row, if it has one."""
    result = await session.execute(
        text("""
            SELECT reference_data
            FROM sync_metadata
            WHERE user_id = :user_id
              AND integration_source = 'snipeit_maintenance'
              AND external_id = :external_id
        """),
        {"user_id": user_id, "external_id": external_id},
    )
    reference_data = result.scalar_one_or_none()
    return reference_data if isinstance(reference_data, str) else None


async def _lock_asset_maintenances(session: Any, asset_id: int) -> None:
    """Serialise writes of maintenance claims and sync rows on one Snipe-IT asset."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": f"snipeit_maintenance:{asset_id}"},
    )


async def _delete_maintenance_claim(
    session: Any, journal_id: int, asset_id: int, *, user_id: str
) -> None:
    """Delete ``user_id``'s claim on the journal's record of the asset, if any."""
    await session.execute(
        text(f"""
            DELETE FROM sync_metadata
            WHERE user_id = :user_id
              AND integration_source = :claim_source
              AND {_CLAIM_ON_ASSET}
        """),
        {
            "user_id": user_id,
            "claim_source": _MAINTENANCE_CLAIM_SOURCE,
            **_claim_on_asset_params(journal_id, asset_id),
        },
    )


async def _delete_maintenance_claims(
    session: Any, journal_id: int, *, user_id: str
) -> None:
    """Delete every claim of a journal that is gone."""
    await session.execute(
        text("""
            DELETE FROM sync_metadata
            WHERE user_id = :user_id
              AND integration_source = :claim_source
              AND internal_uuid = :journal_id
        """),
        {
            "user_id": user_id,
            "claim_source": _MAINTENANCE_CLAIM_SOURCE,
            "journal_id": str(journal_id),
        },
    )


async def _fetch_maintenance_claims(
    session: Any, journal_id: int, *, user_id: str
) -> Sequence[Any]:
    """``user_id``'s claim rows on the journal, each with its age in seconds."""
    result = await session.execute(
        text("""
            SELECT sync_status, reference_data,
                   extract(epoch from (now() - updated_at)) AS age_seconds
            FROM sync_metadata
            WHERE user_id = :user_id
              AND integration_source = :claim_source
              AND internal_uuid = :journal_id
            FOR UPDATE
        """),
        {
            "user_id": user_id,
            "claim_source": _MAINTENANCE_CLAIM_SOURCE,
            "journal_id": str(journal_id),
        },
    )
    rows: Sequence[Any] = result.fetchall()
    return rows


async def _journal_exists(session: Any, journal_id: int, *, lock: bool = False) -> bool:
    """Whether the journal is still there.

    A journal's rows outlive it: deleting one cascades its own tables, not the
    ``sync_metadata`` rows that name it by id.

    Args:
        session: The session to read in.
        journal_id: The journal to look for.
        lock: Hold the row with ``FOR SHARE`` until this transaction commits, so
            a deletion racing it cannot commit in between and leave a row naming
            a journal that has gone. Callers about to *write* such a row pass
            this; a read-only decision does not need it. The deletion then waits
            for this transaction, and its handler sees the row and cleans it up.
    """
    result = await session.execute(
        text(
            "SELECT 1 FROM journals WHERE id = :journal_id"
            + (" FOR SHARE" if lock else "")
        ),
        {"journal_id": journal_id},
    )
    return result.fetchone() is not None


async def _journal_holding_maintenance(
    session: Any, external_id: str, *, user_id: str
) -> int | None:
    """The live journal holding this Snipe-IT maintenance for ``user_id``, if any.

    Read from its links and merged aliases, which go with their journal, so this
    answers "does the app still show this record?" without trusting the sync row,
    which outlives the journal it was written for.
    """
    result = await session.execute(
        text("""
            SELECT l.journal_id
            FROM journal_external_event_links l
            JOIN journals j ON j.id = l.journal_id
            WHERE l.external_event_id = :external_event_id
              AND l.calendar_id = :calendar_id
            UNION ALL
            SELECT alias.journal_id
            FROM journal_merged_aliases alias
            WHERE alias.user_id = :user_id
              AND alias.integration_source = 'snipeit_maintenance'
              AND alias.external_id = :external_event_id
            LIMIT 1
        """),
        {
            "user_id": user_id,
            "external_event_id": external_id,
            "calendar_id": synthetic_calendar_id(
                SyntheticCalendar.SNIPEIT_MAINTENANCE, user_id
            ),
        },
    )
    journal_id: int | None = result.scalar_one_or_none()
    return journal_id


async def _recorded_maintenances(session: Any, journal_id: int) -> list[str]:
    """Each ``snipeit_maint:{id}`` recorded as one the journal pushed."""
    result = await session.execute(
        text("""
            SELECT external_id
            FROM sync_metadata
            WHERE integration_source = 'snipeit_maintenance'
              AND internal_uuid = :journal_id
            ORDER BY id
        """),
        {"journal_id": str(journal_id)},
    )
    return list(result.scalars())


def _unanswered_create_has_expired(meta_row: Any) -> bool:
    """Has this row waited too long for the journal link its create promised?

    ``True`` means the create has gone unanswered long enough to count as never
    coming — the journal it made was deleted, or the event was lost — so the
    record belongs to nothing and is imported again. A row whose age cannot be
    read is treated as still waiting, which costs no more than a later sync.
    """
    age_seconds = getattr(meta_row, "age_seconds", None)
    if age_seconds is None:
        return False
    return float(age_seconds) >= IMPORT_LINK_GRACE_SECONDS


def _raise_if_claim_in_flight(journal_id: int, claim_rows: Sequence[Any]) -> None:
    """Raise when a claim is pending and touched within the in-flight window.

    A claim on any asset counts: the journal's gear may have changed since it was
    made, and the push making it must be recorded before another decides what the
    journal lacks. A failed claim, or one left by a worker that died, is not in
    flight.
    """
    if any(
        row.sync_status == "pending"
        and row.age_seconds is not None
        and row.age_seconds < IN_FLIGHT_LOCK_SECONDS
        for row in claim_rows
    ):
        raise SnipeItSyncInProgress(
            f"Maintenance create of journal {journal_id} is in flight"
        )


async def _insert_push_row(
    session: Any,
    journal_id: int,
    external_id: str,
    payload: dict[str, Any],
    *,
    gear_item_id: str,
    user_id: str,
    created: bool,
) -> Literal["inserted", "taken", "journal_gone"]:
    """Record ``external_id`` as the journal's Snipe-IT maintenance of the gear item.

    ``payload`` is what the record holds, in the shape a push sends it: the row
    records its hash as the version, and its fields as the base a later push
    merges against (#1898). ``created`` is false for a record found in Snipe-IT,
    which a merge must not delete as a copy of its own.

    A journal imported from Snipe-IT holds the record as an alias instead: a push
    row on one reads as a stray copy of its import.

    This is the only place such a row is written, so it is where a row can be
    stopped from naming a journal that is not there. A journal deleted while a
    push or an inbound claim-link was running would otherwise be recorded after
    the deletion handler had already looked for its rows, leaving a record no
    journal holds and the inbound sync skipped.

    Returns:
        ``"inserted"`` when the row was written, ``"taken"`` when the owner's
        sync row already names that record — a record's row is never
        re-pointed to another journal — and ``"journal_gone"`` when the journal
        no longer exists. Nothing is written in the latter two cases. A record
        another user links raises ``IntegrityError`` (the global unique index).
    """
    if not await _journal_exists(session, journal_id, lock=True):
        return "journal_gone"

    calendar_id = synthetic_calendar_id(SyntheticCalendar.SNIPEIT_MAINTENANCE, user_id)
    imported = (
        await MaintenanceRecordRepository(session).find_link(
            journal_id, user_id=user_id, calendar_id=calendar_id
        )
        is not None
    )
    result = await session.execute(
        text("""
            INSERT INTO sync_metadata
                (user_id, internal_uuid, integration_source, external_id,
                 last_synced_at, version_hash, sync_status,
                 error_message, retry_count, reference_data,
                 created_at, updated_at)
            VALUES
                (:user_id, :internal_uuid, 'snipeit_maintenance', :external_id,
                 now(), :version_hash, 'success', NULL, 0, :reference_data,
                 now(), now())
            ON CONFLICT (user_id, integration_source, external_id) DO NOTHING
            RETURNING id
        """),
        {
            "user_id": user_id,
            "internal_uuid": None if imported else str(journal_id),
            "external_id": external_id,
            "version_hash": _payload_version_hash(payload),
            "reference_data": json.dumps(
                {
                    SYNCED_ENTRIES_KEY: serialise_synced_entries(
                        maintenance_merge.base_of(payload)
                    ),
                    RECORD_GEAR_ITEM_KEY: gear_item_id,
                    RECORD_LISTED_BY_KEY: journal_id,
                    RECORD_FOLLOWED_JOURNAL_KEY: journal_id,
                    RECORD_CREATED_KEY: created,
                }
            ),
        },
    )
    if result.fetchone() is None:
        return "taken"
    if imported:
        await MergedAliasRepository(session).record_aliases(
            journal_id=journal_id,
            user_id=user_id,
            records=[
                ExternalRecord(
                    integration_source="snipeit_maintenance",
                    external_id=external_id,
                    calendar_id=UUID(calendar_id),
                )
            ],
        )
    return "inserted"


@dataclass(frozen=True)
class MaintenancePushContext:
    """What a GEAR_MAINTENANCE journal says of each of its Snipe-IT records.

    Attributes:
        journal_id: The journal.
        journal: Its title, content and dates, with the zones they are read in.
        maintenance: Its maintenance type.
        settling_from: The zone its dates still read right in, until a pull of the
            record it follows re-anchors them in its owner's new one.
    """

    journal_id: int
    journal: Any
    maintenance: Any
    settling_from: str | None = None

    def snipeit_payload(self) -> dict[str, Any]:
        """The Snipe-IT maintenance fields the journal holds, dates read locally."""
        return self._payload_in(_snipeit_zone(self.journal))

    def settled_payload(self) -> dict[str, Any]:
        """What :meth:`snipeit_payload` is once a change of zone has settled."""
        return self._payload_in(self.settling_from or _snipeit_zone(self.journal))

    def _payload_in(self, zone: str | None) -> dict[str, Any]:
        return SnipeItMaintenanceTransformer.reverse_transform(
            title=self.journal.title or "",
            content=self.journal.content or "",
            maintenance_type=self.maintenance.maintenance_type or "routine maintenance",
            start_date=_format_date_for_snipeit(
                self.journal.event_date_range_start, zone
            ),
            end_date=_format_date_for_snipeit(self.journal.event_date_range_end, zone),
        )


def _listed(
    record_id: int,
    updated_at: SnipeItDateObject | None,
    asset_id: int | None = None,
) -> ListedRecord:
    """A listing row as the id and wall-clock ``updated_at`` a sync selects by."""
    return ListedRecord(
        record_id, updated_at.wall_clock() if updated_at else None, asset_id
    )


class SnipeItSyncService:
    """Orchestrates Snipe-IT asset import into gear_items.

    Args:
        api_client: Authenticated ``SnipeItAPIClient``.
        user_id: Internal user ID that owns the Snipe-IT connection.
        snipeit_user_id: Optional Snipe-IT user ID to filter by assigned assets.
    """

    def __init__(
        self,
        api_client: SnipeItAPIClient,
        user_id: str,
        snipeit_user_id: str | None = None,
    ) -> None:
        self._api_client = api_client
        self._user_id = user_id
        self._snipeit_user_id = snipeit_user_id
        self._transformer = SnipeItDataTransformer()
        self._calendar_id = synthetic_calendar_id(
            SyntheticCalendar.SNIPEIT_MAINTENANCE, user_id
        )

    async def list_asset_batches(self) -> AsyncIterator[list[ListedRecord]]:
        """Yield pages of Snipe-IT assets, with when each last changed.

        Snipe-IT's default hardware listing leaves out assets with an archived
        status label (such as Retired), so the archived assets are listed after
        it. An asset both listings return, as they do when Snipe-IT is set to
        show archived assets, is yielded once.

        Yields:
            The listed assets, one list per API page.
        """
        seen: set[int] = set()
        for status in (None, SnipeItAssetStatusFilter.ARCHIVED):
            async for records in self._asset_pages(status):
                unseen = [record for record in records if record.id not in seen]
                seen.update(record.id for record in unseen)
                if unseen:
                    yield unseen

    async def _asset_pages(
        self, status: SnipeItAssetStatusFilter | None
    ) -> AsyncIterator[list[ListedRecord]]:
        """Yield the assets of each page of one hardware listing."""
        page = 1
        while True:
            response = await self._api_client.list_assets(
                assigned_to_user_id=self._snipeit_user_id,
                status=status,
                page=page,
                per_page=_PAGE_SIZE,
            )

            if not response.rows:
                break

            records = [_listed(asset.id, asset.updated_at) for asset in response.rows]
            logger.info(
                "Listed Snipe-IT asset batch",
                status=status,
                page=page,
                batch_size=len(records),
                total_expected=response.total,
            )
            yield records

            if page * _PAGE_SIZE >= response.total:
                break

            page += 1

        logger.info(
            "Finished listing asset batches",
            status=status,
            pages_fetched=page,
        )

    async def sync_asset_batch(
        self,
        asset_ids: list[int],
        session_factory: Any,
    ) -> dict[str, int]:
        """Process a batch of asset IDs, upserting gear_items.

        Each asset goes through ``sync_asset``, so one linked here for the
        first time also brings in its maintenance records.

        Args:
            asset_ids: Snipe-IT asset IDs to sync.
            session_factory: Async session factory for transactions.

        Returns:
            Dict with ``synced``, ``skipped``, and ``failed`` counts.
        """
        synced = 0
        skipped = 0
        failed = 0

        for asset_id in asset_ids:
            try:
                await self.sync_asset(asset_id, session_factory)
                synced += 1
            except _AssetSkipped:
                skipped += 1
            except _AssetFailed:
                failed += 1

        logger.info(
            "Asset batch completed",
            batch_size=len(asset_ids),
            synced=synced,
            skipped=skipped,
            failed=failed,
        )
        return {"synced": synced, "skipped": skipped, "failed": failed}

    async def sync_asset(self, asset_id: int, session_factory: Any) -> None:
        """Upsert one asset's gear item, then catch up a new one's maintenances.

        The asset and maintenance syncs run side by side, so a maintenance
        batch can skip a record because its asset was not linked yet. Once
        this links an asset for the first time, it imports the asset's
        records not yet settled here (see ``import_asset_maintenances``), so
        the record arrives whichever sync gets there first.

        Raises:
            _AssetSkipped: The asset is unchanged.
            _AssetFailed: The asset could not be synced.
        """
        if await self._sync_single_asset_with_retry(asset_id, session_factory):
            await self.import_asset_maintenances(asset_id, session_factory)

    async def import_asset_maintenances(
        self, asset_id: int, session_factory: Any
    ) -> None:
        """Import the asset's Snipe-IT maintenance records not yet settled here.

        Only records ``unsettled_maintenance_ids`` selects are fetched, so one
        a maintenance batch already imported is not fetched again; a record
        both import at once is serialised by ``_sync_single_maintenance``.

        Best effort: a failure, a rate limit included, is logged and leaves
        the records unsettled, so the next maintenance sync imports them.
        """
        try:
            listed = [
                record
                async for page in self.list_maintenance_batches(asset_id=asset_id)
                for record in page
            ]
            unsettled = await self.unsettled_maintenance_ids(listed, session_factory)
            if not unsettled:
                return
            result = await self.sync_maintenance_batch(
                sorted(unsettled), session_factory
            )
        except Exception:  # noqa: BLE001
            logger.warning(
                "Could not import a new asset's maintenance records; "
                "the next maintenance sync will",
                snipeit_asset_id=asset_id,
                exc_info=True,
            )
            return
        logger.info(
            "Imported a new asset's maintenance records",
            snipeit_asset_id=asset_id,
            **result,
        )

    async def _sync_single_asset_with_retry(
        self,
        asset_id: int,
        session_factory: Any,
    ) -> bool:
        """Upsert one asset's gear item and its ``sync_metadata`` link.

        Returns:
            Whether this linked the asset for the first time: it had no link
            row, or only one recording a failure.

        Raises:
            _AssetSkipped: The asset is unchanged.
            _AssetFailed: The asset could not be synced.
        """
        last_exc: Exception | None = None
        external_id = str(asset_id)

        for attempt in range(1, _MAX_ASSET_RETRIES + 1):
            try:
                read_before = await self._sync_row_state(
                    session_factory, "snipeit", external_id
                )
                # Get the asset from API outside transaction
                asset = await self._api_client.get_asset(asset_id)
                transformed = self._transformer.transform(
                    asset=asset, user_id=self._user_id
                )

                async with session_factory() as session:
                    async with session.begin():
                        # Check existing metadata
                        result = await session.execute(
                            text("""
                                SELECT version_hash, internal_uuid, reference_data
                                FROM sync_metadata
                                WHERE user_id = :user_id
                                  AND integration_source = 'snipeit'
                                  AND external_id = :external_id
                                FOR UPDATE
                            """),
                            {"user_id": self._user_id, "external_id": external_id},
                        )
                        existing_meta = result.fetchone()
                        if _synced_since(existing_meta, read_before):
                            logger.info(
                                "Skipping Snipe-IT asset synced while it was fetched",
                                asset_id=asset_id,
                            )
                            raise _AssetSkipped

                        # A push that left Snipe-IT holding what local does not
                        # records its own version, so it is applied regardless.
                        if (
                            existing_meta
                            and existing_meta.version_hash == transformed.version_hash
                            and not pending_import(existing_meta.reference_data)
                        ):
                            logger.debug(
                                "Skipping unchanged Snipe-IT asset",
                                asset_id=asset_id,
                            )
                            raise _AssetSkipped

                        # Upsert gear item
                        gear_id = (
                            existing_meta.internal_uuid
                            if existing_meta and existing_meta.internal_uuid
                            else transformed.gear_item.id
                        )
                        remote = AssetValues.of(transformed.gear_item)
                        values = await self._pulled_gear_values(
                            session, existing_meta, gear_id, remote
                        )

                        await session.execute(
                            text("""
                                INSERT INTO gear_items (
                                    id, user_id, name, model, serial_number,
                                    purchase_date, manufacturer, updated_at
                                ) VALUES (
                                    :id, :user_id, :name, :model, :serial_number,
                                    :purchase_date, :manufacturer, now()
                                )
                                ON CONFLICT (id) DO UPDATE SET
                                    name = EXCLUDED.name,
                                    model = EXCLUDED.model,
                                    serial_number = EXCLUDED.serial_number,
                                    purchase_date = EXCLUDED.purchase_date,
                                    manufacturer = EXCLUDED.manufacturer,
                                    updated_at = now()
                                WHERE gear_items.user_id = EXCLUDED.user_id
                            """),
                            {
                                "id": gear_id,
                                "user_id": self._user_id,
                                "name": values.name,
                                "model": values.model,
                                "serial_number": values.serial_number,
                                "purchase_date": values.purchase_date,
                                "manufacturer": values.manufacturer,
                            },
                        )

                        await session.execute(
                            text("""
                                INSERT INTO sync_metadata
                                    (user_id, internal_uuid, integration_source, external_id,
                                     last_synced_at, version_hash, sync_status, error_message,
                                     retry_count, created_at, updated_at)
                                VALUES
                                    (:user_id, :internal_uuid, 'snipeit', :external_id,
                                     now(), :version_hash, 'success', NULL, 0,
                                     now(), now())
                                ON CONFLICT (user_id, integration_source, external_id)
                                DO UPDATE SET
                                    internal_uuid = EXCLUDED.internal_uuid,
                                    last_synced_at = EXCLUDED.last_synced_at,
                                    version_hash = EXCLUDED.version_hash,
                                    sync_status = EXCLUDED.sync_status,
                                    error_message = EXCLUDED.error_message,
                                    retry_count = 0,
                                    updated_at = EXCLUDED.updated_at
                            """),
                            {
                                "user_id": self._user_id,
                                "external_id": external_id,
                                "version_hash": transformed.version_hash,
                                "internal_uuid": gear_id,
                            },
                        )
                        await self._record_synced_base(session, external_id, remote)
                return not (existing_meta and existing_meta.internal_uuid)

            except _AssetSkipped:
                raise
            except (SnipeItRateLimitError, Exception) as exc:
                if not _is_transient_error(exc) and not isinstance(
                    exc, SnipeItRateLimitError
                ):
                    logger.warning(
                        "Non-transient error syncing Snipe-IT asset",
                        asset_id=asset_id,
                        attempt=attempt,
                        exc_info=True,
                    )

                    # Log failure in metadata if possible
                    try:
                        async with session_factory() as session:
                            async with session.begin():
                                await session.execute(
                                    text("""
                                        INSERT INTO sync_metadata
                                            (user_id, integration_source, external_id,
                                             last_synced_at, version_hash, sync_status,
                                             error_message, retry_count,
                                             created_at, updated_at)
                                        VALUES
                                            (:user_id, 'snipeit', :external_id, now(),
                                             '', 'failed', :error_message, 0,
                                             now(), now())
                                        ON CONFLICT (user_id, integration_source, external_id)
                                        DO UPDATE SET
                                            last_synced_at = EXCLUDED.last_synced_at,
                                            sync_status = EXCLUDED.sync_status,
                                            error_message = EXCLUDED.error_message,
                                            retry_count = sync_metadata.retry_count + 1,
                                            updated_at = EXCLUDED.updated_at
                                    """),
                                    {
                                        "user_id": self._user_id,
                                        "external_id": external_id,
                                        "error_message": str(exc),
                                    },
                                )
                    except Exception:  # noqa: BLE001
                        pass

                    raise _AssetFailed from exc

                last_exc = exc
                if isinstance(exc, SnipeItRateLimitError):
                    raise  # Bubble up to ARQ

                if attempt < _MAX_ASSET_RETRIES:
                    backoff = _RETRY_BACKOFF_BASE**attempt
                    await asyncio.sleep(backoff)

        logger.error(
            "Failed to sync asset after retries",
            asset_id=asset_id,
            error=str(last_exc),
        )
        raise _AssetFailed from last_exc

    async def _sync_row_state(
        self, session_factory: Any, integration_source: str, external_id: str
    ) -> tuple[str, str | None] | None:
        """A record's sync row as a pull reads it before fetching the record."""
        async with session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT version_hash, reference_data
                    FROM sync_metadata
                    WHERE user_id = :user_id
                      AND integration_source = :integration_source
                      AND external_id = :external_id
                """),
                {
                    "user_id": self._user_id,
                    "integration_source": integration_source,
                    "external_id": external_id,
                },
            )
            row = result.fetchone()
        return None if row is None else (row.version_hash, row.reference_data)

    async def _pulled_gear_values(
        self, session: Any, existing_meta: Any, gear_id: Any, remote: AssetValues
    ) -> AssetValues:
        """The values a pull stores: Snipe-IT's, less local edits still to push.

        The gear row is locked ``FOR NO KEY UPDATE``, which does not block the
        key-share locks gear usage writes take on it.
        """
        if not (existing_meta and existing_meta.internal_uuid):
            return remote
        result = await session.execute(
            text("""
                SELECT name, serial_number, purchase_date, model, manufacturer
                FROM gear_items
                WHERE id = :id AND user_id = :user_id
                FOR NO KEY UPDATE
            """),
            {"id": gear_id, "user_id": self._user_id},
        )
        row = result.fetchone()
        if row is None:
            return remote
        local = AssetValues.of(row)
        base = pull_base(
            recorded_synced_entries(existing_meta.reference_data), local=local
        )
        return merge_pull(base, local, remote)

    async def _record_synced_base(
        self, session: Any, external_id: str, remote: AssetValues
    ) -> None:
        """Record the asset as synced: its values are the base, nothing is pending."""
        await IntegrationLinkRepository(
            await session.connection()
        ).patch_reference_data(
            "snipeit",
            external_id,
            {
                SYNCED_ENTRIES_KEY: serialise_synced_entries(base_of(remote)),
                PENDING_IMPORT_KEY: False,
            },
            user_id=self._user_id,
        )

    async def push_asset_update(
        self,
        gear_item_id: str,
        changed_fields: dict[str, Any],
        session_factory: Any,
    ) -> None:
        """Push a gear item's local edits to Snipe-IT, merged column by column.

        Each pushed column is reconciled against the base the asset's link
        records (``asset_merge``): one only local changed is sent, one only
        Snipe-IT changed is left for the next pull, which the link's
        ``pending_import`` then applies, and a conflict sends the local value.
        A remote change to anything else no longer holds the edit back (#1898).

        The asset is read again after the PATCH, whose payload is the raw
        record rather than the form a GET returns, so the link records the
        version and values the next pull will see.

        Args:
            gear_item_id: Internal gear item UUID.
            changed_fields: Field name to ``(old, new)``; the old values stand
                in for the base on a link synced before bases were recorded.
            session_factory: Async session factory for DB queries.
        """
        async with session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT sm.external_id, sm.version_hash, sm.reference_data,
                           g.name, g.serial_number, g.purchase_date,
                           g.model, g.manufacturer
                    FROM sync_metadata sm
                    JOIN gear_items g ON g.id::text = sm.internal_uuid
                    WHERE sm.user_id = :user_id
                      AND sm.integration_source = 'snipeit'
                      AND sm.internal_uuid = :internal_uuid
                """),
                {"user_id": self._user_id, "internal_uuid": gear_item_id},
            )
            link = result.fetchone()

        if not link:
            logger.debug(
                "Skipping Snipe-IT export, no sync metadata found",
                gear_item_id=gear_item_id,
            )
            return

        external_id = link.external_id
        remote = await self._fetch_asset_for_push(gear_item_id, external_id)
        if remote is None:
            return

        local = AssetValues.of(link)
        base = push_base(
            recorded_synced_entries(link.reference_data),
            local=local,
            remote=AssetValues.of(remote.gear_item),
            remote_unchanged=remote_unchanged_since_sync(
                link.version_hash, remote.version_hash
            ),
            changed_fields=changed_fields,
        )
        merged = merge_push(base, local=local, remote=AssetValues.of(remote.gear_item))
        if not merged.send:
            logger.debug(
                "No local gear change for Snipe-IT export",
                gear_item_id=gear_item_id,
                remote_changed=merged.remote_won,
            )
            # A redelivered push whose PATCH landed before its base was recorded
            # finds the two sides agreeing: that agreement is the base.
            settled = base_after(
                base, local=local, after=AssetValues.of(remote.gear_item)
            )
            if settled != recorded_synced_entries(link.reference_data):
                async with session_factory() as session:
                    async with session.begin():
                        await IntegrationLinkRepository(
                            await session.connection()
                        ).patch_reference_data(
                            "snipeit",
                            external_id,
                            {SYNCED_ENTRIES_KEY: serialise_synced_entries(settled)},
                            user_id=self._user_id,
                        )
            return

        await self._api_client.update_asset(int(external_id), payload_for(merged.send))
        pushed = self._transformer.transform(
            asset=await self._api_client.get_asset(int(external_id)),
            user_id=self._user_id,
        )
        after = AssetValues.of(pushed.gear_item)

        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("""
                        UPDATE sync_metadata
                        SET version_hash = :version_hash,
                            last_synced_at = now(),
                            updated_at = now()
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit'
                          AND external_id = :external_id
                    """),
                    {
                        "user_id": self._user_id,
                        "version_hash": pushed.version_hash,
                        "external_id": external_id,
                    },
                )
                await IntegrationLinkRepository(
                    await session.connection()
                ).patch_reference_data(
                    "snipeit",
                    external_id,
                    {
                        SYNCED_ENTRIES_KEY: serialise_synced_entries(
                            base_after(base, local=local, after=after)
                        ),
                        PENDING_IMPORT_KEY: holds_other_values(after, local),
                    },
                    user_id=self._user_id,
                )

        logger.info(
            "Successfully pushed gear item update to Snipe-IT",
            gear_item_id=gear_item_id,
            external_id=external_id,
            columns=sorted(merged.send),
        )

    async def _fetch_asset_for_push(
        self, gear_item_id: str, external_id: str
    ) -> TransformResult | None:
        """The linked asset as Snipe-IT holds it, or ``None`` when it is gone."""
        try:
            asset = await self._api_client.get_asset(int(external_id))
        except SnipeItAPIError as exc:
            if exc.status_code == 404:
                logger.warning(
                    "Snipe-IT asset not found during export",
                    gear_item_id=gear_item_id,
                    external_id=external_id,
                )
                return None
            raise
        return self._transformer.transform(asset=asset, user_id=self._user_id)

    # -- Maintenance Sync Methods ------------------------------------------

    async def list_maintenance_batches(
        self, asset_id: int | None = None
    ) -> AsyncIterator[list[ListedRecord]]:
        """Yield pages of Snipe-IT maintenance records, with when each last changed.

        Args:
            asset_id: Only list this Snipe-IT asset's records.

        Yields:
            The listed maintenance records, one list per API page.
        """
        page = 1
        while True:
            response = await self._api_client.list_maintenances(
                asset_id=asset_id,
                page=page,
                per_page=_PAGE_SIZE,
            )

            if not response.rows:
                break

            records = [_listed(m.id, m.updated_at, m.asset_id) for m in response.rows]
            logger.info(
                "Listed Snipe-IT maintenance batch",
                page=page,
                batch_size=len(records),
                total_expected=response.total,
            )
            yield records

            if page * _PAGE_SIZE >= response.total:
                break

            page += 1

        logger.info(
            "Finished listing maintenance batches",
            pages_fetched=page,
        )

    async def sync_maintenance_batch(
        self,
        maintenance_ids: list[int],
        session_factory: Any,
    ) -> dict[str, int]:
        """Process a batch of maintenance IDs, creating outbox events.

        Args:
            maintenance_ids: Snipe-IT maintenance IDs to sync.
            session_factory: Async session factory for transactions.

        Returns:
            Dict with ``synced``, ``skipped``, and ``failed`` counts.
        """
        synced = 0
        skipped = 0
        failed = 0

        for maintenance_id in maintenance_ids:
            try:
                await self._sync_single_maintenance(maintenance_id, session_factory)
                synced += 1
            except _MaintenanceSkipped:
                skipped += 1
            except _MaintenanceFailed:
                failed += 1
            except SnipeItRateLimitError:
                # Not a failed record: the batch job defers the whole batch.
                raise
            except Exception:  # noqa: BLE001
                logger.warning(
                    "Unexpected error syncing maintenance record",
                    maintenance_id=maintenance_id,
                    exc_info=True,
                )
                failed += 1

        logger.info(
            "Maintenance batch completed",
            batch_size=len(maintenance_ids),
            synced=synced,
            skipped=skipped,
            failed=failed,
        )
        return {"synced": synced, "skipped": skipped, "failed": failed}

    async def unsettled_maintenance_ids(
        self, listed: Collection[ListedRecord], session_factory: Any
    ) -> set[int]:
        """The listed maintenance records a sync must fetch though unchanged.

        A smart sync fetches only the records Snipe-IT changed. That is not
        enough for a record this app has not settled, which the next sync is
        meant to import whether or not it changed. Such a record is on an
        asset synced here and:

        - has no sync row, such as a record skipped because its asset was not
          yet synced;
        - has a sync row no live journal holds: neither an import link reaches
          a journal nor an alias nor the row names one, because the journal was
          deleted or the import's journal has not arrived (yet); or
        - has an imported journal that lists gear, but not its asset's, because
          it was moved to an asset not yet synced when it was last fetched. When
          its row names that asset's gear, it did not move: the item was removed
          from the journal.

        A record on an asset not synced here is skipped by every sync, so it
        is never returned. The maintenance listing is not filtered by user,
        unlike the asset listing, so most such records are another user's.

        Fetching a record lets ``_sync_single_maintenance`` decide, as a full
        sync would. Only the database is read. ``import_asset_maintenances``
        uses it too, on a newly linked asset's records.

        Args:
            listed: Maintenance records the listing returned, with their asset.
            session_factory: Factory for database sessions.

        Returns:
            The ids of the unsettled records among ``listed``.
        """
        on_an_asset = [record for record in listed if record.asset_id is not None]
        if not on_an_asset:
            return set()
        async with session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT listed.maintenance_id
                    FROM unnest(
                        CAST(:maintenance_ids AS bigint[]),
                        CAST(:asset_ids AS bigint[])
                    ) AS listed(maintenance_id, asset_id)
                    JOIN sync_metadata a
                      ON a.user_id = :user_id
                     AND a.integration_source = 'snipeit'
                     AND a.external_id = CAST(listed.asset_id AS text)
                     AND a.internal_uuid IS NOT NULL
                    LEFT JOIN sync_metadata m
                      ON m.user_id = :user_id
                     AND m.integration_source = 'snipeit_maintenance'
                     AND m.external_id = 'snipeit_maint:' || listed.maintenance_id
                    WHERE m.id IS NULL
                       OR NOT (
                           EXISTS (
                               SELECT 1
                               FROM journal_external_event_links l
                               JOIN journals j ON j.id = l.journal_id
                               WHERE l.external_event_id = m.external_id
                                 AND l.calendar_id = :calendar_id
                           )
                           OR EXISTS (
                               SELECT 1
                               FROM journal_merged_aliases alias
                               WHERE alias.user_id = m.user_id
                                 AND alias.integration_source = m.integration_source
                                 AND alias.external_id = m.external_id
                           )
                           OR EXISTS (
                               SELECT 1
                               FROM journals j
                               WHERE j.id = CASE
                                   WHEN m.internal_uuid ~ '^[0-9]+$'
                                   THEN CAST(m.internal_uuid AS bigint)
                               END
                           )
                       )
                       OR EXISTS (
                           SELECT 1
                           FROM journal_external_event_links l
                           JOIN journal_gear_maintenance_items i
                             ON i.journal_id = l.journal_id
                           WHERE l.external_event_id = m.external_id
                             AND l.calendar_id = :calendar_id
                           HAVING NOT bool_or(
                               CAST(i.gear_item_id AS text) = a.internal_uuid
                           )
                           AND (
                               CASE WHEN m.reference_data IS JSON OBJECT
                                    THEN m.reference_data::jsonb
                                         ->> CAST(:gear_item_key AS text)
                               END
                           ) IS DISTINCT FROM a.internal_uuid
                       )
                """),
                {
                    "user_id": self._user_id,
                    "maintenance_ids": [record.id for record in on_an_asset],
                    "asset_ids": [record.asset_id for record in on_an_asset],
                    "gear_item_key": RECORD_GEAR_ITEM_KEY,
                    "calendar_id": synthetic_calendar_id(
                        SyntheticCalendar.SNIPEIT_MAINTENANCE, self._user_id
                    ),
                },
            )
            return {int(row.maintenance_id) for row in result}

    async def remember_record_gear(
        self, listed: Collection[ListedRecord], session_factory: Any
    ) -> None:
        """Note which gear item each listed maintenance record is for.

        Rows written before a journal could list several items do not say, and
        a record moved in Snipe-IT changes item once its journal follows it.
        """
        async with session_factory() as session:
            async with session.begin():
                remembered = await MaintenanceRecordRepository(
                    session
                ).remember_gear_items(
                    {
                        record.id: record.asset_id
                        for record in listed
                        if record.asset_id is not None
                    },
                    user_id=self._user_id,
                    calendar_id=synthetic_calendar_id(
                        SyntheticCalendar.SNIPEIT_MAINTENANCE, self._user_id
                    ),
                )
        logger.debug("Noted the gear of Snipe-IT maintenances", rows=remembered)

    async def reconcile_deleted_maintenances(
        self, listed_ids: Collection[int], session_factory: Any
    ) -> int:
        """Forget the maintenance records Snipe-IT no longer has.

        A record deleted in Snipe-IT is simply missing from the next listing,
        so its sync row would stay behind for ever. The rows the full listing
        ``listed_ids`` did not return are the candidates. Each is looked up
        before it is forgotten, because a listing paged by offset can skip a
        record created or deleted while it ran.

        A gone record's row is deleted unless a live journal holds the record.
        That row is what makes the journal's next edit update its record (and
        log the 404) rather than post a new one, bringing back a record somebody
        deleted. An echo row, a push row naming an imported journal, is deleted:
        the import's link and aliases name its records.

        Each user's sync asks their own Snipe-IT, so only this user's rows are
        candidates: another user's row for the same id names a record in their
        instance, and their journals are linked on their own maintenance
        calendar, so they hold nothing of this user's.

        Only reads are sent to Snipe-IT, so running this again is harmless.

        Args:
            listed_ids: Every maintenance id a completed listing returned.
            session_factory: Factory for database sessions.

        Returns:
            How many sync rows were deleted.

        Raises:
            SnipeItAPIError: If Snipe-IT rejected the API key.
            SnipeItRateLimitError: If Snipe-IT rate limited a lookup.
        """
        listed = set(listed_ids)
        async with session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT m.external_id
                    FROM sync_metadata m
                    WHERE m.user_id = :user_id
                      AND m.integration_source = 'snipeit_maintenance'
                """),
                {"user_id": self._user_id},
            )
            candidates = [
                (row.external_id, maintenance_id)
                for row in result.fetchall()
                if (maintenance_id := _snipeit_maintenance_id(row.external_id))
                is not None
                and maintenance_id not in listed
            ]

        deleted = 0
        for external_id, maintenance_id in candidates:
            try:
                exists = await self._api_client.maintenance_exists(maintenance_id)
            except SnipeItAPIError as exc:
                if exc.status_code == 401:
                    raise
                logger.warning(
                    "Could not check a Snipe-IT maintenance missing from the listing",
                    maintenance_id=maintenance_id,
                    status_code=exc.status_code,
                )
                continue
            except httpx.HTTPError:
                logger.warning(
                    "Could not check a Snipe-IT maintenance missing from the listing",
                    maintenance_id=maintenance_id,
                    exc_info=True,
                )
                continue
            if exists:
                continue
            if await self._forget_deleted_maintenance(external_id, session_factory):
                deleted += 1

        logger.info(
            "Reconciled Snipe-IT maintenances missing from the listing",
            checked=len(candidates),
            deleted=deleted,
        )
        return deleted

    async def _forget_deleted_maintenance(
        self, external_id: str, session_factory: Any
    ) -> bool:
        """Delete a gone record's sync row unless a journal still holds it.

        Returns whether a row was deleted.
        """
        async with session_factory() as session:
            async with session.begin():
                if await self._is_held_by_its_journal(session, external_id):
                    return False
                result = await session.execute(
                    text("""
                        DELETE FROM sync_metadata m
                        WHERE m.user_id = :user_id
                          AND m.integration_source = 'snipeit_maintenance'
                          AND m.external_id = :external_id
                          AND NOT EXISTS (
                              SELECT 1
                              FROM journal_external_event_links l
                              WHERE l.external_event_id = m.external_id
                                AND l.calendar_id = :calendar_id
                          )
                          AND NOT EXISTS (
                              SELECT 1
                              FROM journal_merged_aliases a
                              WHERE a.user_id = m.user_id
                                AND a.integration_source = m.integration_source
                                AND a.external_id = m.external_id
                          )
                        RETURNING m.id
                    """),
                    {
                        "user_id": self._user_id,
                        "external_id": external_id,
                        "calendar_id": synthetic_calendar_id(
                            SyntheticCalendar.SNIPEIT_MAINTENANCE, self._user_id
                        ),
                    },
                )
                forgotten = result.fetchone() is not None
        if forgotten:
            logger.info(
                "Forgot a Snipe-IT maintenance deleted in Snipe-IT",
                external_id=external_id,
            )
        return forgotten

    async def _is_held_by_its_journal(self, session: Any, external_id: str) -> bool:
        """Whether the live journal a record's row names holds the record."""
        journal_id = await MaintenanceRecordRepository(session).find_named_journal(
            external_id, user_id=self._user_id
        )
        if journal_id is None:
            return False
        return any(
            record.external_id == external_id
            for record in await self._read_maintenance_records(session, journal_id)
        )

    async def _sync_single_maintenance(
        self,
        maintenance_id: int,
        session_factory: Any,
    ) -> None:
        """Fetch, transform, and create an outbox event for a maintenance record.

        1. Fetch maintenance from the API.
        2. Look up the internal gear_item_id from sync_metadata for the asset.
        3. Transform into journal data.
        4. Check for existing sync_metadata (dedup via version_hash).
        5. Create outbox event (journal_event.created or .updated).
        6. Update sync_metadata.
        """
        external_id = f"snipeit_maint:{maintenance_id}"

        read_before = await self._sync_row_state(
            session_factory, "snipeit_maintenance", external_id
        )
        maintenance = await self._api_client.get_maintenance(maintenance_id)
        if await self._link_claimed_maintenance(maintenance, session_factory):
            raise _MaintenanceSkipped

        async with session_factory() as session:
            async with session.begin():
                # Look up internal gear_item_id for this asset
                if maintenance.asset_id is None:
                    logger.warning(
                        "Skipping maintenance: no asset_id in API response",
                        maintenance_id=maintenance_id,
                    )
                    raise _MaintenanceSkipped
                asset_external_id = str(maintenance.asset_id)
                asset_result = await session.execute(
                    text("""
                        SELECT internal_uuid
                        FROM sync_metadata
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit'
                          AND external_id = :external_id
                    """),
                    {"user_id": self._user_id, "external_id": asset_external_id},
                )
                asset_meta = asset_result.fetchone()

                if not asset_meta or not asset_meta.internal_uuid:
                    logger.warning(
                        "Skipping maintenance: gear item not yet synced",
                        maintenance_id=maintenance_id,
                        asset_id=maintenance.asset_id,
                    )
                    raise _MaintenanceSkipped

                gear_item_id = str(asset_meta.internal_uuid)
                # A push writing this record's sync row commits it first.
                await _lock_asset_maintenances(session, maintenance.asset_id)

                # Imported dates are local midnights in the owner's zone, the
                # zone a push reads them back in (imports record no event zone).
                zone_result = await session.execute(
                    text("SELECT timezone FROM user_settings WHERE user_id = :user_id"),
                    {"user_id": self._user_id},
                )
                zone = _resolve_zone(zone_result.scalar_one_or_none())

                # Transform
                transformer = SnipeItMaintenanceTransformer()
                transformed = transformer.transform(
                    maintenance,
                    user_id=self._user_id,
                    gear_item_id=gear_item_id,
                    zone=zone,
                )

                # Check existing metadata for dedup
                meta_result = await session.execute(
                    text("""
                        SELECT version_hash, internal_uuid, reference_data,
                               EXTRACT(EPOCH FROM now() - last_synced_at)
                                   AS age_seconds
                        FROM sync_metadata
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_maintenance'
                          AND external_id = :external_id
                        FOR UPDATE
                    """),
                    {"user_id": self._user_id, "external_id": external_id},
                )
                existing_meta = meta_result.fetchone()
                if _synced_since(existing_meta, read_before):
                    logger.info(
                        "Skipping Snipe-IT maintenance synced while it was fetched",
                        maintenance_id=maintenance_id,
                    )
                    raise _MaintenanceSkipped

                # Look up existing journal via external event links
                # (populated by JournalOutboxEventProcessor on creation).
                # Read before the hash is compared, because an unchanged record
                # is only uninteresting while a journal still holds it: one
                # whose journal has gone was skipped here on every sync, leaving
                # it in Snipe-IT and invisible in the app with nothing to say so.
                existing_journal_id: int | None = None
                if existing_meta:
                    link_result = await session.execute(
                        text("""
                            SELECT journal_id
                            FROM journal_external_event_links
                            WHERE external_event_id = :external_event_id
                              AND calendar_id = :calendar_id
                            LIMIT 1
                        """),
                        {
                            "external_event_id": external_id,
                            "calendar_id": synthetic_calendar_id(
                                SyntheticCalendar.SNIPEIT_MAINTENANCE, self._user_id
                            ),
                        },
                    )
                    link_row = link_result.fetchone()
                    existing_journal_id = link_row.journal_id if link_row else None

                # A record a journal merge absorbed has no link of its own and
                # reads like an import whose journal is gone; importing it
                # again would undo the merge. The backend refuses that create
                # anyway, so this only spares sending it.
                if existing_journal_id is None and (
                    await MergedAliasRepository(session).find_alias(
                        user_id=self._user_id,
                        payload_source=INBOUND_SYNC_CHANGED_BY,
                        external_id=external_id,
                    )
                    is not None
                ):
                    logger.debug(
                        "Skipping Snipe-IT maintenance a journal merge absorbed",
                        maintenance_id=maintenance_id,
                    )
                    raise _MaintenanceSkipped

                # A push that left Snipe-IT holding what the journal does not
                # records the version it read, so it is applied regardless; so
                # is one whose dates are still being re-anchored to a new zone.
                reference_data = existing_meta.reference_data if existing_meta else None
                zone_window = _zone_window(reference_data, zone)
                unchanged = (
                    existing_meta is not None
                    and existing_meta.version_hash == transformed.version_hash
                    and not pending_import(reference_data)
                )
                if unchanged and existing_journal_id is not None and not zone_window:
                    logger.debug(
                        "Skipping unchanged Snipe-IT maintenance",
                        maintenance_id=maintenance_id,
                    )
                    raise _MaintenanceSkipped

                if (
                    existing_meta
                    and existing_journal_id is None
                    and existing_meta.internal_uuid
                ):
                    # Only a push records the journal, so this record was
                    # created from that user's journal rather than imported —
                    # unless that journal is gone. Deleting a maintenance
                    # journal now deletes its record, but a row orphaned before
                    # that, or by a push that raced a deletion, would hide its
                    # record here for good. It is imported instead, and the row
                    # stops naming the journal that no longer exists.
                    if await _journal_exists(session, int(existing_meta.internal_uuid)):
                        logger.debug(
                            "Skipping Snipe-IT maintenance pushed from a journal",
                            maintenance_id=maintenance_id,
                            journal_id=existing_meta.internal_uuid,
                        )
                        raise _MaintenanceSkipped

                    logger.info(
                        "Importing a Snipe-IT maintenance whose journal was deleted",
                        maintenance_id=maintenance_id,
                        journal_id=existing_meta.internal_uuid,
                    )
                    await session.execute(
                        text("""
                            UPDATE sync_metadata
                            SET internal_uuid = NULL
                            WHERE user_id = :user_id
                              AND integration_source = 'snipeit_maintenance'
                              AND external_id = :external_id
                        """),
                        {"user_id": self._user_id, "external_id": external_id},
                    )
                elif existing_meta and existing_journal_id is None:
                    # No link, and no journal named: either the create event
                    # this row's import enqueued has not been turned into a
                    # link yet, or the journal it was turned into has since
                    # been deleted, taking the link with it. The row looks the
                    # same, so they are told apart by how long it has waited.
                    if not _unanswered_create_has_expired(existing_meta):
                        # Still plausibly in flight, so there is no journal to
                        # update yet. An unchanged record can simply wait; for a
                        # changed one, sending another create now would only
                        # race the one the backend is about to answer, so fail
                        # the record and let the next sync look again.
                        if existing_meta.version_hash == transformed.version_hash:
                            logger.debug(
                                "Skipping unchanged Snipe-IT maintenance "
                                "whose create is still pending",
                                maintenance_id=maintenance_id,
                            )
                            raise _MaintenanceSkipped
                        raise RuntimeError(
                            "Outbox creation event pending, cannot update yet"
                        )

                    # Long past that. Whatever became of the create, nothing in
                    # the app holds this record any more, so it is imported as
                    # a new journal rather than failing on every sync for ever.
                    logger.warning(
                        "Importing a Snipe-IT maintenance whose create was never "
                        "answered with a journal",
                        maintenance_id=maintenance_id,
                        age_seconds=existing_meta.age_seconds,
                    )

                # Determine sync action
                sync_action = "updated" if existing_journal_id else "created"

                # Enrich journal_data with gear_maintenance_data and
                # journal_types for the outbox event processor
                journal_data = dict(transformed.journal_data)
                gear_maintenance_data = dict(transformed.gear_maintenance_data)
                record_gear = {RECORD_GEAR_ITEM_KEY: gear_item_id}
                if existing_journal_id is not None:
                    type_result = await session.execute(
                        text("""
                            SELECT maintenance_type
                            FROM journal_gear_maintenance_data
                            WHERE journal_id = :journal_id
                        """),
                        {"journal_id": existing_journal_id},
                    )
                    gear_maintenance_data["maintenance_type"] = (
                        SnipeItMaintenanceTransformer.resolve_inbound_maintenance_type(
                            maintenance.asset_maintenance_type,
                            existing_type=type_result.scalar_one_or_none(),
                        )
                    )
                    followed = followed_gear_item(
                        reference_data,
                        await MaintenanceRecordRepository(session).list_journal_gear(
                            existing_journal_id, user_id=self._user_id
                        ),
                    )
                    record_gear = {RECORD_PULLED_GEAR_ITEM_KEY: gear_item_id}
                    if followed is not None:
                        gear_maintenance_data["previous_gear_item_id"] = followed
                        record_gear[RECORD_GEAR_ITEM_KEY] = followed
                pulled = await self._pulled_reference(
                    session,
                    existing_journal_id,
                    reference_data,
                    _snipeit_record_payload(maintenance),
                    zone=zone,
                    keep_into=(journal_data, gear_maintenance_data),
                )
                if unchanged and existing_journal_id is not None:
                    # Only a zone window gets here: the event re-anchoring the
                    # dates is already queued, so this only notes whether the
                    # journal has taken it, committing without another event.
                    await IntegrationLinkRepository(
                        await session.connection()
                    ).patch_reference_data(
                        "snipeit_maintenance",
                        external_id,
                        pulled,
                        user_id=self._user_id,
                    )
                    return
                journal_data["gear_maintenance_data"] = gear_maintenance_data
                journal_data["journal_types"] = ["GEAR_MAINTENANCE"]
                journal_data["version_hash"] = transformed.version_hash

                # Build calendar_info_data
                calendar_info_data: dict[str, Any] = {
                    "calendar_id": synthetic_calendar_id(
                        SyntheticCalendar.SNIPEIT_MAINTENANCE, self._user_id
                    ),
                }

                # Create outbox event
                from core_shared.models.outbox import OutboxEvent

                event = OutboxEvent.create_journal_sync_event(
                    journal_data=journal_data,
                    calendar_info_data=calendar_info_data,
                    integration_source=INBOUND_SYNC_CHANGED_BY,
                    external_event_id=external_id,
                    calendar_id=synthetic_calendar_id(
                        SyntheticCalendar.SNIPEIT_MAINTENANCE, self._user_id
                    ),
                    sync_action=sync_action,
                    existing_journal_id=existing_journal_id,
                )
                session.add(event)

                # Upsert sync_metadata
                await session.execute(
                    text("""
                        INSERT INTO sync_metadata
                            (user_id, integration_source, external_id,
                             last_synced_at, version_hash, sync_status,
                             error_message, retry_count, created_at, updated_at)
                        VALUES
                            (:user_id, 'snipeit_maintenance', :external_id, now(),
                             :version_hash, 'success', NULL, 0,
                             now(), now())
                        ON CONFLICT (user_id, integration_source, external_id)
                        DO UPDATE SET
                            last_synced_at = EXCLUDED.last_synced_at,
                            version_hash = EXCLUDED.version_hash,
                            sync_status = EXCLUDED.sync_status,
                            error_message = EXCLUDED.error_message,
                            retry_count = 0,
                            updated_at = EXCLUDED.updated_at
                    """),
                    {
                        "user_id": self._user_id,
                        "external_id": external_id,
                        "version_hash": transformed.version_hash,
                    },
                )
                await IntegrationLinkRepository(
                    await session.connection()
                ).patch_reference_data(
                    "snipeit_maintenance",
                    external_id,
                    {
                        **pulled,
                        PENDING_IMPORT_KEY: False,
                        **record_gear,
                    },
                    user_id=self._user_id,
                )
                if existing_journal_id is not None:
                    await self._note_pull_on_other_records(
                        session,
                        existing_journal_id,
                        pulled[maintenance_merge.QUEUED_ENTRIES_KEY],
                    )

        logger.info(
            "Created outbox event for Snipe-IT maintenance",
            maintenance_id=maintenance_id,
            sync_action=sync_action,
        )

    async def _note_pull_on_other_records(
        self, session: Any, journal_id: int, queued: dict[str, Any]
    ) -> None:
        """Count what a pull brings the journal as agreed with its other records.

        Nobody edited it here, so a push must not send it to them.
        """
        context = await self._read_maintenance_push_context(session, journal_id)
        if context is None:
            return
        local = context.snipeit_payload()
        links = IntegrationLinkRepository(await session.connection())
        for held in await MaintenanceRecordRepository(session).list_journal_records(
            journal_id, user_id=self._user_id, calendar_id=self._calendar_id
        ):
            if held.held_as == "link":
                continue
            taken = maintenance_merge.already_taken(
                maintenance_merge.recorded_queued_entries(held.reference_data),
                local=local,
            )
            await links.patch_reference_data(
                "snipeit_maintenance",
                held.external_id,
                {
                    maintenance_merge.QUEUED_ENTRIES_KEY: {
                        **serialise_synced_entries(taken),
                        **queued,
                    }
                },
                user_id=self._user_id,
            )

    async def _pulled_reference(
        self,
        session: Any,
        journal_id: int | None,
        reference_data: str | None,
        remote: dict[str, Any],
        *,
        zone: str | None,
        keep_into: tuple[dict[str, Any], dict[str, Any]],
    ) -> dict[str, Any]:
        """Keep the journal's unpushed edits in what a pull applies, and say what
        the pull records: the base agreed so far, and what its event queues.

        A field the journal changed since the last sync, and Snipe-IT did not,
        keeps the journal's value in ``keep_into`` (the event's journal and
        maintenance data); so does one both changed (local wins).

        The journal takes the event through the outbox, some time after the
        pull. Until it does, a field the event changes is not agreed: it keeps
        its base, and the value it is changing to is queued, so a merge counts
        it as agreed once the journal holds it (#1898).

        While the owner's zone differs from the one the dates were last agreed
        in, the journal's dates read a day out: they are re-anchored rather
        than kept, and the zone is agreed once the journal holds the record's
        dates in the new one.
        """
        context = (
            None
            if journal_id is None
            else await self._read_maintenance_push_context(session, journal_id)
        )
        if context is None:
            return {
                SYNCED_ENTRIES_KEY: serialise_synced_entries(
                    maintenance_merge.base_of(remote)
                ),
                maintenance_merge.QUEUED_ENTRIES_KEY: {},
                _SYNCED_ZONE: _zone_name(zone),
            }
        local = context.snipeit_payload()
        base = maintenance_merge.pull_base(
            recorded_synced_entries(reference_data),
            maintenance_merge.recorded_queued_entries(reference_data),
            local=local,
        )
        kept = maintenance_merge.merge(base, local=local, remote=remote).local_fields
        held, record = (
            maintenance_merge.base_of(local),
            maintenance_merge.base_of(remote),
        )
        dates_held = all(
            held[field] == record[field] for field in maintenance_merge.DATE_FIELDS
        )
        zone_window = _zone_window(reference_data, zone)
        if zone_window:
            kept -= maintenance_merge.DATE_FIELDS
        _keep_journal_values(context, kept, *keep_into)
        return {
            SYNCED_ENTRIES_KEY: serialise_synced_entries(
                maintenance_merge.base_after(base, local=local, after=remote)
            ),
            maintenance_merge.QUEUED_ENTRIES_KEY: serialise_synced_entries(
                maintenance_merge.queued_by(local=local, remote=remote, kept=kept)
            ),
            _SYNCED_ZONE: _synced_zone(reference_data)
            if zone_window and not dates_held
            else _zone_name(zone),
        }

    # -- Outbound Maintenance Sync Methods ----------------------------------

    async def _read_maintenance_push_context(
        self, session: Any, journal_id: int
    ) -> MaintenancePushContext | None:
        """Read what a GEAR_MAINTENANCE journal says of its Snipe-IT records.

        Returns ``None`` (logged) when the journal or its maintenance entry is gone.
        """
        journal_row = await _fetch_journal_row(session, journal_id)
        if not journal_row:
            logger.debug(
                "Skipping maintenance sync: journal not found", journal_id=journal_id
            )
            return None

        maint_result = await session.execute(
            text("""
                SELECT maintenance_type
                FROM journal_gear_maintenance_data
                WHERE journal_id = :journal_id
            """),
            {"journal_id": journal_id},
        )
        maintenance_data_row = maint_result.fetchone()
        if not maintenance_data_row:
            logger.debug(
                "Skipping maintenance sync: no gear maintenance data",
                journal_id=journal_id,
            )
            return None

        link = await MaintenanceRecordRepository(session).find_link(
            journal_id, user_id=self._user_id, calendar_id=self._calendar_id
        )
        followed = link and await _maintenance_sync_reference(
            session, link, user_id=self._user_id
        )
        return MaintenancePushContext(
            journal_id=journal_id,
            journal=journal_row,
            maintenance=maintenance_data_row,
            settling_from=_synced_zone(followed)
            if _zone_window(followed, _snipeit_zone(journal_row))
            else None,
        )

    async def _read_maintenance_records(
        self, session: Any, journal_id: int
    ) -> list[MaintenanceRecord]:
        """The records a journal holds, each with the gear item its row names.

        A push row on an imported journal that does not name an item of its own
        is a stray copy of the import, so it is left out.
        """
        repository = MaintenanceRecordRepository(session)
        listed = await repository.list_journal_gear(journal_id, user_id=self._user_id)
        records = [
            MaintenanceRecord(
                external_id=held.external_id,
                removal_started=bool(
                    parse_reference_data(held.reference_data).get(
                        RECORD_REMOVAL_STARTED_KEY
                    )
                ),
                held_as=held.held_as,
                gear_item_id=followed_gear_item(held.reference_data, listed),
                named_gear_item_id=record_gear_item(held.reference_data),
                version_hash=held.version_hash,
                was_listed=parse_reference_data(held.reference_data).get(
                    RECORD_LISTED_BY_KEY
                )
                == journal_id,
            )
            for held in await repository.list_journal_records(
                journal_id, user_id=self._user_id, calendar_id=self._calendar_id
            )
        ]
        links = [record for record in records if record.held_as == "link"]
        return [
            record
            for record in records
            if record.held_as != "pushed"
            or not links
            or record.named_gear_item_id not in (None, links[0].gear_item_id)
        ]

    async def _is_recorded(
        self, session: Any, journal_id: int, gear_item_id: str
    ) -> bool:
        """Whether the journal has its record of the gear item, or may have: a
        record of unknown gear counts."""
        return any(
            record.gear_item_id in (None, gear_item_id)
            for record in await self._read_maintenance_records(session, journal_id)
        )

    async def reconcile_gear_maintenance(
        self, journal_id: int, session_factory: Any
    ) -> None:
        """Bring Snipe-IT in line with a maintenance journal, one record per item.

        Every record the journal holds is sent what the journal changed, and each
        gear item without one gets its own. The record of an item removed from the
        journal is deleted. Redelivery is safe: a record already up to
        date is sent nothing, so a retry continues where the last attempt stopped.
        A record Snipe-IT rejects holds back none of the others.

        Args:
            journal_id: Internal journal ID.
            session_factory: Async session factory for DB queries.

        Raises:
            SnipeItSyncInProgress: Another worker's attempt to create one of this
                journal's records is still in flight; the event is redelivered.
            SnipeItAPIError: Snipe-IT could not be reached, or rejected a record.
        """
        async with session_factory() as session:
            context = await self._read_maintenance_push_context(session, journal_id)
            if context is None:
                return
            gear = [
                JournalGear(gear_item_id, _asset_id(asset_id))
                for gear_item_id, asset_id in await MaintenanceRecordRepository(
                    session
                ).list_gear_assets(journal_id, user_id=self._user_id)
            ]
            held = await self._read_maintenance_records(session, journal_id)

        listed = [item.gear_item_id for item in gear]
        rejections: list[SnipeItAPIError] = []
        records: list[MaintenanceRecord] = []
        for record in held:
            try:
                record = await self._placed_record(
                    record, listed, journal_id, session_factory
                )
            except SnipeItAPIError as exc:
                _raise_if_it_would_meet_every_record(exc)
                rejections.append(exc)
            records.append(record)
        plan = plan_maintenance(gear, records)
        steps = [
            *(
                partial(self._update_maintenance_record, context, record)
                for record in plan.update
            ),
            *(
                partial(self._create_maintenance_record, context, item)
                for item in plan.create_on
            ),
            # Last, so an import's only record is replaced before it goes and the
            # journal still has one to be linked to.
            *(
                partial(self._settle_unlisted_record, context, record)
                for record in plan.remove
            ),
        ]
        for step in steps:
            try:
                await step(session_factory)
            except SnipeItAPIError as exc:
                _raise_if_it_would_meet_every_record(exc)
                rejections.append(exc)
        if rejections:
            raise rejections[0]

    async def _placed_record(
        self,
        record: MaintenanceRecord,
        listed: Sequence[str],
        journal_id: int,
        session_factory: Any,
    ) -> MaintenanceRecord:
        """The record with the gear item it is for, asking Snipe-IT when its row
        names none the journal lists.

        The only item a journal lists is taken to be an unnamed record's: whether
        the record is on it, moved or gone, creating another would copy it.
        """
        if record.gear_item_id is not None and record.gear_item_id in listed:
            if record.gear_item_id == record.named_gear_item_id and (
                not record.was_listed
            ):
                await self._note_listed_gear(
                    record.external_id, record.gear_item_id, journal_id, session_factory
                )
            return record
        if record.gear_item_id is None and len(listed) == 1:
            return replace(record, gear_item_id=listed[0])
        maintenance_id = _snipeit_maintenance_id(record.external_id)
        remote = (
            None
            if maintenance_id is None
            else await self._fetch_maintenance_for_push(journal_id, maintenance_id)
        )
        if remote is None:
            return record
        on_gear = await self._gear_of(remote, session_factory)
        if on_gear is not None and on_gear in listed:
            await self._note_listed_gear(
                record.external_id, on_gear, journal_id, session_factory
            )
            return replace(
                record,
                gear_item_id=on_gear,
                named_gear_item_id=on_gear,
                was_listed=True,
            )
        if record.gear_item_id is not None:
            return record
        logger.warning(
            "Snipe-IT maintenance is on gear its journal does not list; "
            "creating no records for the journal",
            journal_id=journal_id,
            external_id=record.external_id,
            asset_id=remote.asset_id,
        )
        return record

    async def _settle_unlisted_record(
        self,
        context: MaintenancePushContext,
        record: MaintenanceRecord,
        session_factory: Any,
    ) -> None:
        """Delete the record of an item its journal no longer lists, or else send it
        the journal's edits, as one Snipe-IT will not delete is."""
        try:
            if await self._remove_maintenance_record(context, record, session_factory):
                return
        except SnipeItAPIError as exc:
            _raise_if_it_would_meet_every_record(exc)
            await self._update_maintenance_record(context, record, session_factory)
            raise
        if record.removal_started:
            await self._note_on_record(
                record.external_id, {RECORD_REMOVAL_STARTED_KEY: False}, session_factory
            )
        await self._update_maintenance_record(context, record, session_factory)

    async def _remove_maintenance_record(
        self,
        context: MaintenancePushContext,
        record: MaintenanceRecord,
        session_factory: Any,
    ) -> bool:
        """Delete a record the journal holds of an item removed from it.

        The record a journal was imported from takes its copies with it, and
        another takes its place as the journal's link. An item put back during
        the delete gets a new record.

        Returns:
            Whether the record is gone, rather than kept.
        """
        journal_id, external_id = context.journal_id, record.external_id
        maintenance_id = _snipeit_maintenance_id(external_id)
        if maintenance_id is None or not await self._may_remove(
            journal_id, record, maintenance_id, session_factory
        ):
            return False
        await self._note_on_record(
            external_id, {RECORD_REMOVAL_STARTED_KEY: True}, session_factory
        )
        try:
            await self._api_client.delete_maintenance(maintenance_id)
        except SnipeItAPIError as exc:
            if exc.status_code != 403:
                raise
            logger.warning(
                "Snipe-IT maintenance delete forbidden; keeping it",
                journal_id=journal_id,
                external_id=external_id,
            )
            await self._note_on_record(
                external_id, {RECORD_REMOVAL_STARTED_KEY: False}, session_factory
            )
            return False
        heir = await self._prepare_to_unlink(context, record, session_factory)
        async with session_factory() as session:
            async with session.begin():
                # A merge holds the journal while it gives its records to another.
                await _journal_exists(session, journal_id, lock=True)
                holder = (
                    await _journal_holding_maintenance(
                        session, external_id, user_id=self._user_id
                    )
                    or journal_id
                )
                repository = MaintenanceRecordRepository(session)
                promoted = await repository.release_record(
                    external_id,
                    user_id=self._user_id,
                    calendar_id=self._calendar_id,
                    heir=heir.external_id if heir else None,
                )
                put_back = record.gear_item_id in await repository.list_journal_gear(
                    holder, user_id=self._user_id
                )
        logger.info(
            "Deleted the Snipe-IT maintenance of gear removed from its journal",
            journal_id=holder,
            external_id=external_id,
        )
        if promoted is not None:
            logger.info(
                "Linked the journal to another of its Snipe-IT maintenances",
                journal_id=holder,
                external_id=promoted,
            )
        if heir is not None and heir.external_id == promoted:
            await self._update_maintenance_record(
                context, replace(heir, held_as="link"), session_factory
            )
        took_over_unnamed = heir is not None and heir.named_gear_item_id is None
        if put_back or took_over_unnamed:
            await self.reconcile_gear_maintenance(holder, session_factory)
        return True

    async def _may_remove(
        self,
        journal_id: int,
        record: MaintenanceRecord,
        maintenance_id: int,
        session_factory: Any,
    ) -> bool:
        """Whether the record is of gear the user removed, and can be spared.

        It is not when the gear itself was deleted here or put back, when
        Snipe-IT shows the record on another asset, or when it is the journal's
        last and a listed item that should have one has none.
        """
        try:
            remote = await self._api_client.get_maintenance(maintenance_id)
        except SnipeItAPIError as exc:
            if exc.status_code in (403, 404):
                return exc.status_code == 404
            raise
        if await self._gear_of(remote, session_factory) != record.gear_item_id:
            return False
        async with session_factory() as session:
            repository = MaintenanceRecordRepository(session)
            if record.gear_item_id is None or not await repository.is_gear_removed(
                record.gear_item_id, journal_id, user_id=self._user_id
            ):
                return False
            has_another = any(
                other.external_id != record.external_id
                for other in await self._read_maintenance_records(session, journal_id)
            )
            return has_another or not any(
                _asset_id(asset_id)
                for _, asset_id in await repository.list_gear_assets(
                    journal_id, user_id=self._user_id
                )
            )

    async def _prepare_to_unlink(
        self,
        context: MaintenancePushContext,
        record: MaintenanceRecord,
        session_factory: Any,
    ) -> MaintenanceRecord | None:
        """Delete the copies of a deleted record its journal is linked to, and
        choose the alias to link instead.

        Returns:
            One still in Snipe-IT, of a listed item if it can be. None when the
            journal is linked to another record, or has no such alias.

        Raises:
            SnipeItAPIError: None was found, but one could not be looked up.
        """
        journal_id = context.journal_id
        async with session_factory() as session:
            repository = MaintenanceRecordRepository(session)
            held = await repository.list_journal_records(
                journal_id, user_id=self._user_id, calendar_id=self._calendar_id
            )
            listed = await repository.list_journal_gear(
                journal_id, user_id=self._user_id
            )
            aliases = [
                alias
                for alias in await self._read_maintenance_records(session, journal_id)
                if alias.held_as == "alias"
            ]
        if not any(
            other.held_as == "link" and other.external_id == record.external_id
            for other in held
        ):
            return None
        for copy in held:
            if copy.held_as == "pushed" and record_gear_item(copy.reference_data) in (
                None,
                record.gear_item_id,
            ):
                await self._remove_maintenance_record(
                    context,
                    replace(record, external_id=copy.external_id, held_as="pushed"),
                    session_factory,
                )
        unread: list[SnipeItAPIError] = []
        for alias in sorted(
            aliases, key=lambda alias: alias.gear_item_id not in listed
        ):
            try:
                if await self._rebase_on_snipeit(context, alias, session_factory):
                    return alias
            except SnipeItAPIError as exc:
                _raise_if_it_would_meet_every_record(exc)
                unread.append(exc)
        if unread:
            raise unread[0]
        return None

    async def _rebase_on_snipeit(
        self,
        context: MaintenancePushContext,
        record: MaintenanceRecord,
        session_factory: Any,
    ) -> bool:
        """Make what Snipe-IT holds the base of a record about to be linked.

        What differs is then the journal's to send. One a merge absorbed still has
        its own details, which the next pull would otherwise import as edits. An
        unnamed one is named for the gear it is on, or that pull would put it on
        the journal.

        Returns:
            Whether Snipe-IT still has the record.
        """
        journal_id = context.journal_id
        maintenance_id = _snipeit_maintenance_id(record.external_id)
        if maintenance_id is None:
            return False
        remote = await self._fetch_maintenance_for_push(journal_id, maintenance_id)
        if remote is None:
            return False
        on_gear = await self._gear_of(remote, session_factory)
        unnamed = record.named_gear_item_id is None and on_gear is not None
        await self._note_on_record(
            record.external_id,
            {
                **({RECORD_GEAR_ITEM_KEY: on_gear} if unnamed else {}),
                _SYNCED_ZONE: _zone_name(_snipeit_zone(context.journal)),
                SYNCED_ENTRIES_KEY: serialise_synced_entries(
                    maintenance_merge.base_of(_snipeit_record_payload(remote))
                ),
                maintenance_merge.QUEUED_ENTRIES_KEY: {},
                RECORD_FOLLOWED_JOURNAL_KEY: journal_id,
            },
            session_factory,
        )
        return True

    async def _gear_of(
        self, maintenance: SnipeItMaintenance, session_factory: Any
    ) -> str | None:
        """The gear item of the asset Snipe-IT shows a record on."""
        if maintenance.asset_id is None:
            return None
        async with session_factory() as session:
            return await MaintenanceRecordRepository(session).find_asset_gear(
                maintenance.asset_id, user_id=self._user_id
            )

    async def _create_maintenance_record(
        self, context: MaintenancePushContext, item: JournalGear, session_factory: Any
    ) -> None:
        """Create the journal's Snipe-IT maintenance record of a gear item.

        The record is claimed on the journal's claim row for the asset before it
        is posted, and the claim is replaced by the record's sync row once it is
        recorded. An attempt that fails in between leaves its claim marked
        failed: the record may exist even though its response was lost.

        Raises:
            SnipeItSyncInProgress: Another worker's attempt to create a record of
                this journal is still in flight; the event is redelivered.
        """
        journal_id, gear_item_id = context.journal_id, item.gear_item_id
        snipeit_asset_id = item.asset_id
        if snipeit_asset_id is None:
            return
        payload = context.settled_payload()
        claim = MaintenanceClaim.for_payload(snipeit_asset_id, payload)
        claimant = JournalMaintenanceClaim(journal_id, gear_item_id, claim)

        # A failed attempt's record carries what was sent then, which an edit
        # since may have changed; one on another asset is not this record.
        async with session_factory() as session:
            earlier_rows = await _fetch_maintenance_claims(
                session, journal_id, user_id=self._user_id
            )
            held = {
                record.external_id
                for record in await self._read_maintenance_records(session, journal_id)
            }
        _raise_if_claim_in_flight(journal_id, earlier_rows)
        earlier_claims = [
            earlier
            for row in earlier_rows
            if (earlier := MaintenanceClaim.from_reference(row.reference_data))
            and earlier.asset_id == snipeit_asset_id
        ]
        candidates = await self._maintenance_candidates(
            snipeit_asset_id, [claim, *earlier_claims], held
        )
        moved = [
            external_id
            for candidate in candidates
            if (external_id := f"snipeit_maint:{candidate.id}") in held
        ]
        if moved:
            logger.info(
                "Snipe-IT maintenance was moved to another of its journal's items",
                journal_id=journal_id,
                external_id=moved[0],
            )
            await self._note_listed_gear(
                moved[0], gear_item_id, journal_id, session_factory
            )
            # The item the record left has none now.
            await self.reconcile_gear_maintenance(journal_id, session_factory)
            return

        outcome = await self._claim_maintenance(
            claimant,
            candidates,
            session_factory,
        )
        if outcome in ("gear_removed", "journal_gone"):
            logger.info(
                "Journal or its gear item removed before its maintenance was posted",
                journal_id=journal_id,
                gear_item_id=gear_item_id,
                outcome=outcome,
            )
            return
        if outcome != "claimed":
            await self._update_recorded_item(context, gear_item_id, session_factory)
            return

        try:
            created = await self._api_client.create_maintenance(
                asset_id=snipeit_asset_id,
                payload=payload,
            )
            journal_gone = await self._record_pushed_maintenance(
                claimant,
                f"snipeit_maint:{created.id}",
                payload,
                session_factory,
            )
            if journal_gone:
                # The deletion handler looked for this journal's rows before
                # there were any, so nothing else will remove the record.
                await self._api_client.delete_maintenance(created.id)
                return
        except SnipeItAPIError as exc:
            if exc.status_code in (403, 404):
                logger.warning(
                    "Snipe-IT maintenance create failed (not found/forbidden)",
                    journal_id=journal_id,
                    snipeit_asset_id=snipeit_asset_id,
                    status_code=exc.status_code,
                )
                await self._release_maintenance_claim(
                    journal_id, snipeit_asset_id, session_factory
                )
                return
            await self._fail_maintenance_claim(
                journal_id, snipeit_asset_id, session_factory, str(exc)
            )
            raise
        except _RELEASES_LOCK as exc:
            await self._fail_maintenance_claim(
                journal_id, snipeit_asset_id, session_factory, _failure_message(exc)
            )
            raise

        logger.info(
            "Successfully pushed new maintenance to Snipe-IT",
            journal_id=journal_id,
            snipeit_maintenance_id=created.id,
        )

    async def _update_recorded_item(
        self, context: MaintenancePushContext, gear_item_id: str, session_factory: Any
    ) -> None:
        """Send the journal's values to the record another sync just recorded.

        A linked record keeps what its creator sent: a failed attempt's values
        from before an edit, or a record entered by hand.
        """
        async with session_factory() as session:
            records = await self._read_maintenance_records(session, context.journal_id)
        for record in records:
            if record.gear_item_id == gear_item_id:
                await self._update_maintenance_record(context, record, session_factory)

    async def _maintenance_candidates(
        self,
        asset_id: int,
        claims: Sequence[MaintenanceClaim],
        held: Collection[str],
    ) -> list[SnipeItMaintenance]:
        """Page the asset's Snipe-IT maintenances for records any of ``claims``
        match, or the journal holds already.

        Linking is best-effort: when this API key may not read the list, nothing
        is linked and the record is posted as usual.
        """
        candidates: list[SnipeItMaintenance] = []
        try:
            for page in range(1, _MAINTENANCE_MAX_PAGES + 1):
                response = await self._api_client.list_maintenances(
                    asset_id=asset_id, page=page, per_page=_PAGE_SIZE
                )
                candidates.extend(
                    maintenance
                    for maintenance in response.rows
                    if f"snipeit_maint:{maintenance.id}" in held
                    or any(claim.matches(maintenance) for claim in claims)
                )
                if (
                    len(response.rows) < _PAGE_SIZE
                    or page * _PAGE_SIZE >= response.total
                ):
                    break
            else:
                logger.warning(
                    "Stopped searching Snipe-IT maintenances at the page limit",
                    snipeit_asset_id=asset_id,
                )
        except SnipeItAPIError as exc:
            if exc.status_code not in (403, 404):
                raise
            logger.warning(
                "Snipe-IT maintenance list unavailable; creating without linking",
                snipeit_asset_id=asset_id,
                status_code=exc.status_code,
            )
            return []
        return candidates

    async def _user_maintenance_claims(
        self, session: Any
    ) -> list[JournalMaintenanceClaim]:
        """Every live claim of this user's journals.

        Maintenance ids are unique only within one Snipe-IT instance, so other
        users' claims never count. A deleted journal's claim is ignored, and so
        is a claim whose journal already has its record of that gear item: it is
        spent, and must not link a second one. A claim made for an asset whose
        gear the journal no longer lists is ignored too, as the push ignores it:
        the record it describes is on the wrong gear to be the journal's.
        """
        rows = await session.execute(
            text("""
                SELECT j.id AS journal_id, sm.reference_data,
                       asset.external_id AS asset_external_id,
                       asset.internal_uuid AS gear_item_id
                FROM sync_metadata sm
                JOIN journals j ON j.id::text = sm.internal_uuid
                JOIN journal_gear_maintenance_items gm ON gm.journal_id = j.id
                JOIN sync_metadata asset
                    ON asset.integration_source = 'snipeit'
                   AND asset.internal_uuid = gm.gear_item_id::text
                WHERE sm.integration_source = :claim_source
                  AND j.user_id = :user_id
            """),
            {"claim_source": _MAINTENANCE_CLAIM_SOURCE, "user_id": self._user_id},
        )
        return [
            JournalMaintenanceClaim(row.journal_id, row.gear_item_id, claim)
            for row in rows.fetchall()
            if (claim := MaintenanceClaim.from_reference(row.reference_data))
            and str(claim.asset_id) == row.asset_external_id
            and not await self._is_recorded(session, row.journal_id, row.gear_item_id)
        ]

    async def _link_claimed_maintenance(
        self, maintenance: SnipeItMaintenance, session_factory: Any
    ) -> bool:
        """Record an unrecorded Snipe-IT maintenance as the journal whose push claims it.

        A push claims its record before posting it, so a record whose response
        was lost, or that a sync fetches before the push records it, is found
        here rather than imported as a second journal. A record several of this
        user's claims match is left alone: any of those journals' attempts may
        have created it, and a later sync looks again.

        Returns:
            ``True`` when the record must not be imported.
        """
        if maintenance.asset_id is None:
            return False
        external_id = f"snipeit_maint:{maintenance.id}"
        async with session_factory() as session:
            async with session.begin():
                await _lock_asset_maintenances(session, maintenance.asset_id)
                recorded = await session.execute(
                    text("""
                        SELECT 1
                        FROM sync_metadata
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_maintenance'
                          AND external_id = :external_id
                    """),
                    {"user_id": self._user_id, "external_id": external_id},
                )
                if recorded.fetchone():
                    return False
                claimants = [
                    claimant
                    for claimant in await self._user_maintenance_claims(session)
                    if claimant.claim.matches(maintenance)
                ]
                if not claimants:
                    return False
                if len(claimants) > 1:
                    logger.warning(
                        "Leaving a Snipe-IT maintenance several journals' pushes claim",
                        maintenance_id=maintenance.id,
                        journal_ids=[claimant.journal_id for claimant in claimants],
                    )
                    return True
                [(journal_id, gear_item_id, _)] = claimants
                # The asset lock does not cover every writer of this key, so the
                # row may have been recorded meanwhile; the journal then keeps
                # its claim.
                if (
                    await _insert_push_row(
                        session,
                        journal_id,
                        external_id,
                        _snipeit_record_payload(maintenance),
                        gear_item_id=gear_item_id,
                        user_id=self._user_id,
                        created=False,
                    )
                    != "inserted"
                ):
                    return False
                await _delete_maintenance_claim(
                    session, journal_id, maintenance.asset_id, user_id=self._user_id
                )
        logger.info(
            "Linked a Snipe-IT maintenance to the journal whose push created it",
            maintenance_id=maintenance.id,
            journal_id=journal_id,
        )
        return True

    async def _free_maintenance(
        self,
        session: Any,
        journal_id: int,
        candidates: Sequence[SnipeItMaintenance],
    ) -> SnipeItMaintenance | None:
        """The first candidate no other journal holds, or ``None``.

        A record is held when any sync row names it: another journal's push, or
        an import, which belongs to its imported journal. It is also held when it
        matches another of this user's journals' claims, since that journal's
        failed attempt may have created it.
        """
        if not candidates:
            return None
        rows = await session.execute(
            text("""
                SELECT external_id
                FROM sync_metadata
                WHERE user_id = :user_id
                  AND integration_source = 'snipeit_maintenance'
                  AND external_id = ANY(:external_ids)
            """),
            {
                "user_id": self._user_id,
                "external_ids": [f"snipeit_maint:{m.id}" for m in candidates],
            },
        )
        recorded = {row.external_id for row in rows.fetchall()}
        other_claims = [
            claimant.claim
            for claimant in await self._user_maintenance_claims(session)
            if claimant.journal_id != journal_id
        ]
        return next(
            (
                maintenance
                for maintenance in candidates
                if f"snipeit_maint:{maintenance.id}" not in recorded
                and not any(other.matches(maintenance) for other in other_claims)
            ),
            None,
        )

    async def _claim_maintenance(
        self,
        claimant: JournalMaintenanceClaim,
        candidates: Sequence[SnipeItMaintenance],
        session_factory: Any,
    ) -> Literal["recorded", "linked", "claimed", "gear_removed", "journal_gone"]:
        """Link a free candidate, or else claim the record about to be posted.

        Runs under the asset's lock, so journals processed at once see each
        other's claims and sync rows.

        Returns:
            ``"recorded"`` when the journal's record of the item has its sync row,
            ``"linked"`` when a candidate was recorded as its record,
            ``"claimed"`` when the claim is written and the record is to be
            posted, and ``"gear_removed"`` or ``"journal_gone"`` when the item
            left the journal, or the journal was deleted, while this push was
            running, so nothing is to be posted or linked.

        Raises:
            SnipeItSyncInProgress: The journal's claim is still in flight.
        """
        journal_id, gear_item_id, claim = claimant
        async with session_factory() as session:
            async with session.begin():
                await _lock_asset_maintenances(session, claim.asset_id)
                # Locked before its records are read: a merge holding the lock
                # may be bringing one.
                exists = await _journal_exists(session, journal_id, lock=True)
                if await self._is_recorded(session, journal_id, gear_item_id):
                    return "recorded"
                if not exists:
                    # Deleted since this push read it. Neither claiming nor
                    # linking is right: a record posted now belongs to nothing,
                    # and one whose response is lost leaves nothing to clean up.
                    await _delete_maintenance_claims(
                        session, journal_id, user_id=self._user_id
                    )
                    return "journal_gone"
                if gear_item_id not in await MaintenanceRecordRepository(
                    session
                ).list_journal_gear(journal_id, user_id=self._user_id):
                    return "gear_removed"
                _raise_if_claim_in_flight(
                    journal_id,
                    await _fetch_maintenance_claims(
                        session, journal_id, user_id=self._user_id
                    ),
                )

                free = await self._free_maintenance(session, journal_id, candidates)
                if (
                    free is not None
                    and await _insert_push_row(
                        session,
                        journal_id,
                        f"snipeit_maint:{free.id}",
                        _snipeit_record_payload(free),
                        gear_item_id=gear_item_id,
                        user_id=self._user_id,
                        created=False,
                    )
                    == "inserted"
                ):
                    await _delete_maintenance_claim(
                        session, journal_id, claim.asset_id, user_id=self._user_id
                    )
                    logger.info(
                        "Linked an existing Snipe-IT maintenance instead of creating one",
                        journal_id=journal_id,
                        snipeit_maintenance_id=free.id,
                    )
                    return "linked"

                # An earlier attempt's claim may be keyed by the journal alone.
                await _delete_maintenance_claim(
                    session, journal_id, claim.asset_id, user_id=self._user_id
                )
                await session.execute(
                    text("""
                        INSERT INTO sync_metadata
                            (user_id, internal_uuid, integration_source, external_id,
                             last_synced_at, version_hash, sync_status,
                             error_message, retry_count, reference_data,
                             created_at, updated_at)
                        VALUES
                            (:user_id, :journal_id, :claim_source, :claim_id,
                             now(), 'PENDING', 'pending',
                             NULL, 0, :reference_data,
                             now(), now())
                    """),
                    {
                        "user_id": self._user_id,
                        "claim_source": _MAINTENANCE_CLAIM_SOURCE,
                        "journal_id": str(journal_id),
                        "claim_id": f"{journal_id}:{claim.asset_id}",
                        "reference_data": claim.to_reference(),
                    },
                )
        return "claimed"

    async def _record_pushed_maintenance(
        self,
        claimant: JournalMaintenanceClaim,
        external_id: str,
        payload: dict[str, Any],
        session_factory: Any,
    ) -> bool:
        """Replace the journal's claim with the sync row of the record it posted.

        The inbound sync may have recorded the item's record while the POST
        was in flight. When that is another record (one this push's search
        missed), the posted one is reported rather than recorded twice.

        A record's row is never re-pointed. Sync rows are not scoped to a user,
        so another user's Snipe-IT can hold the same maintenance id; that row is
        left alone and reported, and the journal keeps its claim.

        Returns:
            ``True`` when the journal was deleted while its POST was in flight,
            so the record it created belongs to nothing and must be deleted.
            Its claim is dropped here: a claim outlives its journal no better
            than a push row does.
        """
        journal_id, gear_item_id, claim = claimant
        async with session_factory() as session:
            async with session.begin():
                await _lock_asset_maintenances(session, claim.asset_id)
                linked = [
                    record.external_id
                    for record in await self._read_maintenance_records(
                        session, journal_id
                    )
                    if record.gear_item_id in (None, gear_item_id)
                ]
                if linked:
                    if external_id not in linked:
                        logger.warning(
                            "Created a Snipe-IT maintenance for a journal already "
                            "linked to another; the new record will import as a "
                            "separate journal",
                            journal_id=journal_id,
                            external_id=external_id,
                            linked_external_ids=linked,
                        )
                    return False
                outcome = await _insert_push_row(
                    session,
                    journal_id,
                    external_id,
                    payload,
                    gear_item_id=gear_item_id,
                    user_id=self._user_id,
                    created=True,
                )
                if outcome == "journal_gone":
                    logger.info(
                        "Journal deleted while its maintenance was being posted",
                        journal_id=journal_id,
                        external_id=external_id,
                    )
                    await _delete_maintenance_claims(
                        session, journal_id, user_id=self._user_id
                    )
                    return True
                if outcome == "taken":
                    logger.error(
                        "Posted Snipe-IT maintenance already has a sync row",
                        journal_id=journal_id,
                        external_id=external_id,
                    )
                    return False
                await _delete_maintenance_claim(
                    session, journal_id, claim.asset_id, user_id=self._user_id
                )
        return False

    async def _release_maintenance_claim(
        self, journal_id: int, asset_id: int, session_factory: Any
    ) -> None:
        """Remove the journal's claim once its record will not be created."""
        async with session_factory() as session:
            async with session.begin():
                await _delete_maintenance_claim(
                    session, journal_id, asset_id, user_id=self._user_id
                )

    async def _release_maintenance_claims(
        self, journal_id: int, session_factory: Any
    ) -> None:
        """Remove every claim of a journal that is gone."""
        async with session_factory() as session:
            async with session.begin():
                await _delete_maintenance_claims(
                    session, journal_id, user_id=self._user_id
                )

    async def _fail_maintenance_claim(
        self, journal_id: int, asset_id: int, session_factory: Any, error_message: str
    ) -> None:
        """Mark the journal's claim failed, so its retry need not wait for it.

        The claim itself stays: the failed attempt may have created the record.
        """
        try:
            async with session_factory() as session:
                async with session.begin():
                    await session.execute(
                        text(f"""
                            UPDATE sync_metadata
                            SET sync_status = 'failed',
                                error_message = :error_message,
                                updated_at = now()
                            WHERE user_id = :user_id
                              AND integration_source = :claim_source
                              AND {_CLAIM_ON_ASSET}
                        """),
                        {
                            "user_id": self._user_id,
                            "claim_source": _MAINTENANCE_CLAIM_SOURCE,
                            **_claim_on_asset_params(journal_id, asset_id),
                            "error_message": error_message[:255],
                        },
                    )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Failed to mark maintenance claim failed",
                journal_id=journal_id,
                error=str(exc),
            )

    async def _update_maintenance_record(
        self,
        context: MaintenancePushContext,
        record: MaintenanceRecord,
        session_factory: Any,
    ) -> None:
        """Send a record what its journal changed, field by field.

        Each field is reconciled against the base the record's sync row records
        (``maintenance_merge``): one only the journal changed is sent, one only
        Snipe-IT changed is left alone, and a conflict sends the journal's
        value (#1898). The record is read again after the PATCH so the row
        records the version and base the next sync sees. The record its journal
        was imported from, left holding what the journal does not, is marked
        ``pending_import`` for the pull; no other record is pulled, so Snipe-IT
        keeps a field changed there until the journal changes it.
        """
        journal_id, external_id = context.journal_id, record.external_id
        snipeit_maintenance_id = _snipeit_maintenance_id(external_id)
        if snipeit_maintenance_id is None:
            logger.warning(
                "Invalid maintenance sync metadata external_id",
                external_id=external_id,
                journal_id=journal_id,
            )
            return

        local = (
            context.snipeit_payload()
            if record.held_as == "link"
            else context.settled_payload()
        )
        if record.held_as == "pushed" and record.already_holds(
            _payload_version_hash(local)
        ):
            return
        remote = await self._fetch_maintenance_for_push(
            journal_id, snipeit_maintenance_id
        )
        if remote is None:
            return
        async with session_factory() as session:
            recorded = await _maintenance_sync_reference(
                session, external_id, user_id=self._user_id
            )
        if (
            record.held_as == "alias"
            and parse_reference_data(recorded).get(RECORD_FOLLOWED_JOURNAL_KEY)
            != journal_id
        ):
            # A merge absorbed it: what differs now stays, and what the journal
            # changes from here on is sent.
            await self._note_agreed_gear(
                journal_id, record, remote, recorded, session_factory
            )
            await self._note_on_record(
                external_id,
                {
                    SYNCED_ENTRIES_KEY: serialise_synced_entries(
                        maintenance_merge.base_of(local)
                    ),
                    maintenance_merge.QUEUED_ENTRIES_KEY: {},
                    RECORD_FOLLOWED_JOURNAL_KEY: journal_id,
                },
                session_factory,
            )
            return
        remote_payload = _snipeit_record_payload(remote)
        base = maintenance_merge.push_base(
            recorded_synced_entries(recorded),
            maintenance_merge.recorded_queued_entries(recorded),
            local=local,
            remote=remote_payload,
        )
        send = maintenance_merge.merge(base, local=local, remote=remote_payload)
        fields = send.local_fields
        if context.settling_from is not None:
            fields -= maintenance_merge.DATE_FIELDS
        if not fields:
            logger.debug(
                "No journal change for Snipe-IT maintenance export",
                journal_id=journal_id,
                remote_changed=send.remote_won,
            )
            # A redelivered push whose PATCH landed before its base was
            # recorded finds the two sides agreeing: that agreement is the base.
            settled = maintenance_merge.base_after(
                base, local=local, after=remote_payload
            )
            await self._note_agreed_gear(
                journal_id, record, remote, recorded, session_factory
            )
            if settled != recorded_synced_entries(recorded):
                await self._note_on_record(
                    external_id,
                    {SYNCED_ENTRIES_KEY: serialise_synced_entries(settled)},
                    session_factory,
                )
            return

        try:
            await self._api_client.update_maintenance(
                snipeit_maintenance_id,
                maintenance_merge.payload_for(fields, local),
            )
        except SnipeItAPIError as exc:
            if exc.status_code in (403, 404):
                logger.warning(
                    "Snipe-IT maintenance update failed (not found/forbidden)",
                    journal_id=journal_id,
                    snipeit_maintenance_id=snipeit_maintenance_id,
                    status_code=exc.status_code,
                )
                return
            raise

        after = await self._fetch_maintenance_for_push(
            journal_id, snipeit_maintenance_id
        )
        if after is None:
            return
        after_payload = _snipeit_record_payload(after)
        on_gear = await self._gear_of(after, session_factory)
        await self._note_agreed_gear(
            journal_id, record, after, recorded, session_factory
        )
        reference: dict[str, Any] = {
            SYNCED_ENTRIES_KEY: serialise_synced_entries(
                maintenance_merge.base_after(base, local=local, after=after_payload)
            ),
            # This push's version supersedes any event a pull of it queued. What a
            # pull of another record brings the journal is still to come.
            maintenance_merge.QUEUED_ENTRIES_KEY: {}
            if record.held_as == "link"
            else serialise_synced_entries(
                maintenance_merge.still_queued(
                    maintenance_merge.recorded_queued_entries(recorded),
                    local=local,
                    sent=fields,
                )
            ),
        }
        if record.held_as == "link":
            # Only the linked record is pulled, so only it can be left a field to
            # import. One Snipe-IT moved to another asset is left to the pull too.
            reference[PENDING_IMPORT_KEY] = (
                maintenance_merge.base_of(after_payload)
                != maintenance_merge.base_of(local)
                or on_gear != record.gear_item_id
            )
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("""
                        UPDATE sync_metadata
                        SET version_hash = :version_hash,
                            last_synced_at = now(),
                            updated_at = now()
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_maintenance'
                          AND external_id = :external_id
                    """),
                    {
                        "user_id": self._user_id,
                        "external_id": external_id,
                        # Each kind of row keeps the version its readers compare:
                        # the pull's for an import, the payload's for a push.
                        "version_hash": (
                            SnipeItMaintenanceTransformer.transform(
                                after,
                                user_id=self._user_id,
                                gear_item_id=on_gear or record.gear_item_id or "",
                                zone=_snipeit_zone(context.journal),
                            ).version_hash
                            if record.held_as != "pushed"
                            else _payload_version_hash(after_payload)
                        ),
                    },
                )
                await IntegrationLinkRepository(
                    await session.connection()
                ).patch_reference_data(
                    "snipeit_maintenance",
                    external_id,
                    reference,
                    user_id=self._user_id,
                )

        logger.info(
            "Successfully pushed maintenance update to Snipe-IT",
            journal_id=journal_id,
            snipeit_maintenance_id=snipeit_maintenance_id,
        )

    async def _note_on_record(
        self, external_id: str, reference: dict[str, Any], session_factory: Any
    ) -> None:
        """Add ``reference`` to what a record's sync row says."""
        async with session_factory() as session:
            async with session.begin():
                await IntegrationLinkRepository(
                    await session.connection()
                ).patch_reference_data(
                    "snipeit_maintenance",
                    external_id,
                    reference,
                    user_id=self._user_id,
                )

    async def _note_listed_gear(
        self,
        external_id: str,
        gear_item_id: str,
        journal_id: int,
        session_factory: Any,
    ) -> None:
        """Note the gear item a record is for, if its journal still lists it."""
        async with session_factory() as session:
            async with session.begin():
                # A merge holds the journal while it drops gear from it.
                await _journal_exists(session, journal_id, lock=True)
                await MaintenanceRecordRepository(session).note_listed_gear(
                    external_id, gear_item_id, journal_id, user_id=self._user_id
                )

    async def _note_agreed_gear(
        self,
        journal_id: int,
        record: MaintenanceRecord,
        remote: SnipeItMaintenance,
        recorded: str | None,
        session_factory: Any,
    ) -> None:
        """Note the record's gear item when Snipe-IT shows the record on it and its
        row does not say so."""
        if (
            record.gear_item_id is None
            or record_gear_item(recorded) == record.gear_item_id
            or await self._gear_of(remote, session_factory) != record.gear_item_id
        ):
            return
        await self._note_listed_gear(
            record.external_id, record.gear_item_id, journal_id, session_factory
        )

    async def _fetch_maintenance_for_push(
        self, journal_id: int, snipeit_maintenance_id: int
    ) -> SnipeItMaintenance | None:
        """The record a push merges with, or ``None`` when Snipe-IT has none."""
        try:
            return await self._api_client.get_maintenance(snipeit_maintenance_id)
        except SnipeItAPIError as exc:
            if exc.status_code in (403, 404):
                logger.warning(
                    "Snipe-IT maintenance not found during export",
                    journal_id=journal_id,
                    snipeit_maintenance_id=snipeit_maintenance_id,
                    status_code=exc.status_code,
                )
                return None
            raise

    async def delete_pushed_maintenance(
        self, journal_id: int, session_factory: Any
    ) -> bool:
        """Delete every Snipe-IT maintenance a now-deleted journal pushed.

        Snipe-IT keeps whatever it is not told to remove, and the inbound sync
        would import a record no journal holds as a new journal — so leaving the
        record behind would undo the deletion. The journal's sync rows go with
        it: the push rows that named its records, and the claims attempts that
        failed after posting may have left.

        The journal itself is already gone, so the records are resolved from its
        push rows rather than from the journal. This is a no-op for a journal
        that never reached Snipe-IT.

        A journal deleted with only a claim posts nothing: whether its lost POST
        created a record is unknowable, and matching one by title and date could
        delete a record somebody entered by hand. Such a record still imports as
        a new journal, which Part 3 of the specification records as a known gap.

        Args:
            journal_id: The deleted journal.
            session_factory: Factory for database sessions.

        Returns:
            ``True`` when the journal pushed records and all are gone from
            Snipe-IT, whether this call deleted them or found them deleted.

        Raises:
            SnipeItAPIError: If Snipe-IT could not be reached or refused the
                delete for a reason worth retrying the event for.
        """
        async with session_factory() as session:
            external_ids = await _recorded_maintenances(session, journal_id)

        if not external_ids:
            # No record to delete: an unsynced journal, or one whose push never
            # got past its claim. Either way the claim is inert now.
            await self._release_maintenance_claims(journal_id, session_factory)
            logger.debug(
                "Deleted journal had no Snipe-IT maintenance",
                journal_id=journal_id,
            )
            return False

        outcomes = [
            await self.delete_maintenance_record(
                external_id=external_id, session_factory=session_factory
            )
            for external_id in external_ids
        ]
        if not all(outcomes):
            return False
        await self._release_maintenance_claims(journal_id, session_factory)
        return True

    async def delete_maintenance_record(
        self, external_id: str, session_factory: Any
    ) -> bool:
        """Delete the Snipe-IT maintenance ``external_id`` names, and its sync row.

        The one way a record is removed, whichever kind of journal asked for it.
        A journal reaches its record by two different routes — a pushed one
        through the sync row that names the journal, an imported one through the
        external id its deletion event carries, since an import's row names no
        journal — but what has to happen to the record is the same, so they meet
        here rather than each doing it their own way.

        Args:
            external_id: The record's ``snipeit_maint:{id}`` sync key.
            session_factory: Factory for database sessions.

        Returns:
            ``True`` when the record is gone from Snipe-IT, whether this call
            deleted it or found it already deleted.

        Raises:
            SnipeItAPIError: If Snipe-IT could not be reached or refused the
                delete for a reason worth retrying the event for.
        """
        snipeit_maintenance_id = _snipeit_maintenance_id(external_id)
        if snipeit_maintenance_id is None:
            logger.warning(
                "Invalid maintenance sync metadata external_id",
                external_id=external_id,
            )
            return False

        async with session_factory() as session:
            holder = await _journal_holding_maintenance(
                session, external_id, user_id=self._user_id
            )
        if holder is not None:
            # Someone holds this record now, so the deletion being processed is
            # not about it: a redelivered event, or one that crossed a sync that
            # imported the record again. Deleting it would take a live journal's
            # record away.
            logger.info(
                "Not deleting a Snipe-IT maintenance a live journal holds",
                external_id=external_id,
                journal_id=holder,
            )
            return False

        try:
            await self._api_client.delete_maintenance(snipeit_maintenance_id)
        except SnipeItAPIError as exc:
            if exc.status_code == 403:
                # The record is still there, so its row stays with it. It is not
                # lost: no journal holds it any more, so the next full sync
                # imports it as a new journal rather than skipping it.
                logger.warning(
                    "Snipe-IT maintenance delete forbidden; keeping its sync row",
                    external_id=external_id,
                    snipeit_maintenance_id=snipeit_maintenance_id,
                    status_code=exc.status_code,
                )
                return False
            raise

        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("""
                        DELETE FROM sync_metadata
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_maintenance'
                          AND external_id = :external_id
                    """),
                    {"user_id": self._user_id, "external_id": external_id},
                )

        logger.info(
            "Deleted the Snipe-IT maintenance of a deleted journal",
            external_id=external_id,
            snipeit_maintenance_id=snipeit_maintenance_id,
        )
        return True

    # -- Outbound Checkout Sync Methods -------------------------------------

    async def _fetch_journal_and_gear_usages(
        self,
        journal_id: int,
        session_factory: Any,
    ) -> tuple[Any, list[_GearUsage]] | None:
        """Fetch a journal and the gear items it lists, with their Snipe-IT assets.

        Returns ``None`` when the journal is gone. An item whose gear item is not
        synced to Snipe-IT carries no ``asset_id``.
        """
        async with session_factory() as session:
            journal_row = await _fetch_journal_row(session, journal_id)
            if not journal_row:
                logger.debug(
                    "Skipping gear usage sync: journal not found",
                    journal_id=journal_id,
                )
                return None

            result = await session.execute(
                text("""
                    SELECT u.gear_item_id, u.checkout_date, u.checkin_date,
                           asset.external_id AS asset_external_id
                    FROM journal_gear_usage_items u
                    LEFT JOIN sync_metadata asset
                        ON asset.integration_source = 'snipeit'
                        AND asset.internal_uuid = CAST(u.gear_item_id AS TEXT)
                    WHERE u.journal_id = :journal_id
                    ORDER BY u.position, u.gear_item_id
                """),
                {"journal_id": journal_id},
            )
            usages = [
                _GearUsage(
                    gear_item_id=str(row.gear_item_id),
                    checkout_date=row.checkout_date,
                    checkin_date=row.checkin_date,
                    asset_id=_asset_id(row.asset_external_id),
                )
                for row in result.fetchall()
            ]
        return journal_row, usages

    async def push_checkout_create(
        self,
        journal_id: int,
        session_factory: Any,
        *,
        asset_id: int | None = None,
    ) -> None:
        """Check out, in Snipe-IT, each gear item a GEAR_USAGE journal lists.

        One checkout per (journal, asset) pair; a pair already checked out is
        left alone, so a repeated event writes nothing. ``asset_id`` limits this
        to that pair. A gear item not synced to Snipe-IT is skipped.

        Raises:
            SnipeItSyncInProgress: Another worker holds a pair's checkout; the
                event must be retried once that checkout finishes.
        """
        data = await self._fetch_journal_and_gear_usages(journal_id, session_factory)
        if not data:
            return
        journal_row, usages = data

        if not self._snipeit_user_id:
            logger.warning(
                "Skipping checkout create: snipeit_user_id is not configured",
                journal_id=journal_id,
            )
            return

        for usage in usages:
            if usage.asset_id is None:
                logger.debug(
                    "Skipping checkout of a gear item not synced to Snipe-IT",
                    journal_id=journal_id,
                    gear_item_id=usage.gear_item_id,
                )
                continue
            if asset_id is not None and usage.asset_id != asset_id:
                continue
            await self._push_pair_checkout(
                GearUsagePair(journal_id, usage.asset_id),
                journal_row,
                usage,
                session_factory,
            )

    async def _push_pair_checkout(
        self,
        pair: GearUsagePair,
        journal_row: Any,
        usage: _GearUsage,
        session_factory: Any,
    ) -> None:
        """Record one (journal, asset) pair's checkout in Snipe-IT, if not already."""
        journal_id = pair.journal_id
        snipeit_asset_id = pair.asset_id
        external_id = pair.checkout_external_id
        asset_dates_before: AssetUsageDates | None = None
        previously_posted = False

        # Check if already synced and acquire a distributed lock by marking as pending
        async with session_factory() as session:
            async with session.begin():
                checkout_meta_result = await session.execute(
                    text("""
                        SELECT sync_status, reference_data,
                               extract(epoch from (now() - updated_at)) as age_seconds
                        FROM sync_metadata
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_checkout'
                          AND external_id = :external_id
                        FOR UPDATE SKIP LOCKED
                    """),
                    {"user_id": self._user_id, "external_id": external_id},
                )
                row = checkout_meta_result.fetchone()
                if row:
                    if row.sync_status == "success":
                        logger.debug(
                            "Skipping checkout create: already synced to Snipe-IT",
                            journal_id=journal_id,
                            snipeit_asset_id=snipeit_asset_id,
                        )
                        return
                    if (
                        row.sync_status == "pending"
                        and row.age_seconds is not None
                        and row.age_seconds < IN_FLIGHT_LOCK_SECONDS
                    ):
                        raise SnipeItSyncInProgress(
                            f"Checkout of {external_id} is in flight"
                        )

                    # A superseded pair keeps the dates read before its first
                    # checkout: the asset now carries that pair's dates, not the
                    # ones it had before this journal.
                    asset_dates_before = AssetUsageDates.from_reference(
                        row.reference_data
                    )
                    previously_posted = self._recorded_posting(row.reference_data)
                    await session.execute(
                        text("""
                            UPDATE sync_metadata
                            SET sync_status = 'pending', updated_at = now()
                            WHERE user_id = :user_id
                              AND integration_source = 'snipeit_checkout'
                              AND external_id = :external_id
                        """),
                        {"user_id": self._user_id, "external_id": external_id},
                    )
                else:
                    insert_result = await session.execute(
                        text("""
                            INSERT INTO sync_metadata
                                (user_id, internal_uuid, integration_source, external_id,
                                 last_synced_at, version_hash, sync_status,
                                 error_message, retry_count, created_at, updated_at)
                            VALUES
                                (:user_id, :internal_uuid, 'snipeit_checkout', :external_id,
                                 now(), 'PENDING', 'pending', NULL, 0, now(), now())
                            ON CONFLICT (user_id, integration_source, external_id)
                            DO NOTHING
                            RETURNING id
                        """),
                        {
                            "user_id": self._user_id,
                            "internal_uuid": str(journal_id),
                            "external_id": external_id,
                        },
                    )
                    if not insert_result.fetchone():
                        raise SnipeItSyncInProgress(
                            f"Checkout of {external_id} is locked by another worker"
                        )

        # Resolve dates: buffer dates take precedence, fall back to journal range
        checkout_date = usage.checkout_date or journal_row.event_date_range_start
        checkin_date = usage.checkin_date or journal_row.event_date_range_end

        if not checkout_date or not checkin_date:
            logger.warning(
                "Missing required dates for gear usage checkout",
                journal_id=journal_id,
                has_checkout=bool(checkout_date),
                has_checkin=bool(checkin_date),
            )
            # Unlock the pending status so it can be retried when data is fixed
            await self._unlock_pending_checkout(
                pair, session_factory, f"{TERMINAL_ERROR_PREFIX} missing required dates"
            )
            return

        if checkin_date < checkout_date:
            logger.warning(
                "Invalid date range for gear usage checkout: checkin before checkout",
                journal_id=journal_id,
                checkout_date=str(checkout_date),
                checkin_date=str(checkin_date),
            )
            await self._unlock_pending_checkout(
                pair,
                session_factory,
                f"{TERMINAL_ERROR_PREFIX} check-in before checkout",
            )
            return

        zone = _snipeit_zone(journal_row)
        checkout_at = _format_date_for_snipeit(checkout_date, zone)
        expected_checkin = _format_date_for_snipeit(checkin_date, zone)

        # Build checkout payload. Snipe-IT keeps a checkout's time of day (unlike
        # a check-in's), so send it; the lookup day and recorded date stay dates.
        payload: dict[str, Any] = {
            "assigned_user": self._snipeit_user_id,
            "checkout_to_type": "user",
            "checkout_at": _snipeit_datetime(checkout_date, zone),
            "expected_checkin": expected_checkin,
        }
        if journal_row.title:
            payload["note"] = journal_row.title

        # Link a checkout already in Snipe-IT (e.g. entered by hand before an
        # import) instead of recording it twice; otherwise POST a new one.
        linked_log_id: int | None = None
        snipeit_log_id: int | None = None
        try:
            linked_log_id = await self._find_unlinked_activity(
                asset_id=snipeit_asset_id,
                action_type="checkout",
                day=checkout_at,
                source="snipeit_checkout",
                journal_id=journal_id,
                external_id=external_id,
                session_factory=session_factory,
                at=payload["checkout_at"],
            )
            snipeit_log_id = linked_log_id
            if linked_log_id is None:
                if asset_dates_before is None:
                    asset_dates_before = AssetUsageDates.from_asset(
                        await self._api_client.get_asset(snipeit_asset_id)
                    )
                # Kept before posting: a checkout whose response is lost is
                # linked on retry, when the asset already shows its date.
                await self._mark_checkout_posting(
                    journal_id, external_id, asset_dates_before, session_factory
                )
                try:
                    await self._api_client.checkout_asset(
                        asset_id=snipeit_asset_id,
                        payload=payload,
                    )
                except (SnipeItAPIError, SnipeItRateLimitError) as exc:
                    # Snipe-IT answered and refused (or its throttle stopped the
                    # request first), so this post took nothing. An earlier post
                    # whose answer was lost may hold the asset (the likely cause
                    # of the refusal), so its marker stays.
                    refused = (
                        isinstance(exc, SnipeItRateLimitError) or exc.status_code < 500
                    )
                    if refused and not previously_posted:
                        await self._mark_checkout_posting(
                            journal_id,
                            external_id,
                            asset_dates_before,
                            session_factory,
                            posting=False,
                        )
                    raise
                # Keep the posted entry's id too, so another usage of the asset
                # that day cannot link it as its own.
                snipeit_log_id = await self._find_unlinked_activity(
                    asset_id=snipeit_asset_id,
                    action_type="checkout",
                    day=checkout_at,
                    source="snipeit_checkout",
                    journal_id=journal_id,
                    external_id=external_id,
                    session_factory=session_factory,
                    at=payload["checkout_at"],
                    exact=True,
                )
        except SnipeItAPIError as exc:
            # Handle 403/404 specific errors gracefully
            if exc.status_code in (403, 404):
                logger.warning(
                    "Snipe-IT checkout create failed (not found/forbidden)",
                    journal_id=journal_id,
                    snipeit_asset_id=snipeit_asset_id,
                    status_code=exc.status_code,
                )
                await self._unlock_pending_checkout(
                    pair,
                    session_factory,
                    f"{TERMINAL_ERROR_PREFIX} API {exc.status_code}",
                )
                return

            # For 500s or other errors, unlock and raise so it retries
            await self._unlock_pending_checkout(pair, session_factory, str(exc)[:255])
            raise
        except _RELEASES_LOCK as exc:
            await self._unlock_pending_checkout(
                pair, session_factory, _failure_message(exc)
            )
            raise

        checkout_reference: dict[str, Any] = {
            "checkout_at": checkout_at,
            "expected_checkin": expected_checkin,
        }
        if snipeit_log_id is not None:
            checkout_reference["snipeit_log_id"] = snipeit_log_id
        if asset_dates_before is not None:
            checkout_reference[_ASSET_DATES_BEFORE] = asset_dates_before.to_reference()

        # Save sync metadata: journal_id → snipeit_checkout
        # Note: Snipe-IT does not support an idempotency key on checkouts.
        # By using a pending lock beforehand, we mitigate concurrent processing double-POSTs.
        version_hash = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode()
        ).hexdigest()
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("""
                        UPDATE sync_metadata
                        SET version_hash = :version_hash,
                            last_synced_at = now(),
                            sync_status = 'success',
                            error_message = NULL,
                            reference_data = :reference_data,
                            updated_at = now()
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_checkout'
                          AND internal_uuid = :internal_uuid
                          AND external_id = :external_id
                    """),
                    {
                        "user_id": self._user_id,
                        "internal_uuid": str(journal_id),
                        "external_id": external_id,
                        "version_hash": version_hash,
                        "reference_data": json.dumps(checkout_reference),
                    },
                )

        logger.info(
            "Successfully pushed checkout to Snipe-IT",
            journal_id=journal_id,
            snipeit_asset_id=snipeit_asset_id,
            linked_snipeit_log_id=linked_log_id,
            snipeit_log_id=snipeit_log_id,
        )

        # If the usage period is already over (e.g. logging a past trip), the
        # asset must not stay checked out — immediately record the check-in.
        if _usage_period_has_ended(checkin_date):
            await self.push_checkin_create(
                pair,
                session_factory=session_factory,
                note=f"Usage period {checkout_at} to {expected_checkin}",
                checkin_at=_snipeit_checkin_at(_local_date(checkin_date, zone)),
                usage_dates=AssetUsageDates.from_instants(
                    checkout_date, checkin_date, zone
                ),
            )

    async def _return_abandoned_asset(
        self,
        pair: GearUsagePair,
        checkout_row: Any,
        *,
        session_factory: Any,
        note: str = "Gear item removed from its gear usage journal",
    ) -> bool:
        """Check in the asset of a failed checkout attempt whose item was removed.

        A checkout whose response was lost is recorded as failed even though
        Snipe-IT may have checked the asset out. Once the journal no longer lists
        the gear item that asset would stay out with no sync row left to return
        it, so it is returned first — but only while Snipe-IT shows it checked
        out to the mapped user and no other pair may hold it; leaving it out is
        recoverable, returning an asset still in use is not.

        Only an attempt that got as far as posting the checkout (its row carries
        the ``posting`` marker) can have checked the asset out. One that failed
        before posting — missing dates, a failed read, or a link to a checkout
        already in Snipe-IT — did not, and an asset out to the mapped user then
        is another checkout's, such as one made by hand. The same goes for
        another pair: it may hold the asset when its checkout is recorded and
        not yet returned, or when its failed attempt carries the marker. One
        Snipe-IT refused (see :meth:`_push_pair_checkout`) took nothing, though
        it was most likely refused because this attempt's checkout holds the
        asset; counting it would strand the asset, as its retries keep being
        refused. Another pair's attempt still in flight may be about to take
        the asset, or to link this attempt's entry as its own, so the return
        waits for its outcome.

        Returns whether the asset is dealt with (never posted for, returned, not
        out to the mapped user, gone, or not ours to return — a 403/404 on
        either call), so the pair can be forgotten. ``False`` while another
        pair may hold it: the pair is kept, so a later sync retries the return
        rather than lose the only record that the asset may be out.

        Raises:
            SnipeItSyncInProgress: Another pair's checkout of the asset is in
                flight; retry once it finishes.
        """
        if not self._recorded_posting(checkout_row.reference_data):
            return True
        asset_id = pair.asset_id
        try:
            asset = await self._api_client.get_asset(asset_id)
        except SnipeItAPIError as exc:
            if exc.status_code in (403, 404):
                return True
            raise
        assignee = asset.assigned_to
        if (
            assignee is None
            or assignee.type != "user"
            or str(assignee.id) != str(self._snipeit_user_id)
        ):
            return True

        async with session_factory() as session:
            held_elsewhere = await session.execute(
                text(f"""
                    SELECT bool_or(holder.in_flight) AS in_flight
                    FROM (
                        SELECT co.sync_status = 'pending'
                               AND co.updated_at
                                   > now() - make_interval(secs => :in_flight)
                               AS in_flight,
                               co.sync_status,
                               co.reference_data,
                               ci.id AS checkin_id
                        FROM sync_metadata co
                        LEFT JOIN sync_metadata ci
                            ON {_CHECKIN_OF_CHECKOUT}
                            AND ci.sync_status = 'success'
                        WHERE co.user_id = :user_id
                          AND co.integration_source = 'snipeit_checkout'
                          AND co.external_id LIKE :asset_prefix
                          AND co.external_id <> :external_id
                    ) holder
                    WHERE holder.in_flight
                       OR (holder.sync_status = 'success'
                           AND holder.checkin_id IS NULL)
                       OR (holder.sync_status <> 'success'
                           AND holder.reference_data LIKE :posting_pattern
                           AND (holder.reference_data::jsonb ->> :posting)
                               = 'true')
                """),
                {
                    "user_id": self._user_id,
                    "asset_prefix": f"snipeit_checkout:{asset_id}:%",
                    "external_id": pair.checkout_external_id,
                    "in_flight": IN_FLIGHT_LOCK_SECONDS,
                    "posting_pattern": f'%"{_POSTING}"%',
                    "posting": _POSTING,
                },
            )
            in_flight = held_elsewhere.scalar_one()
        if in_flight:
            raise SnipeItSyncInProgress(
                f"Another checkout of asset {asset_id} is in flight"
            )
        if in_flight is not None:
            return False

        try:
            await self._api_client.checkin_asset(
                asset_id=asset_id, payload={"note": note}
            )
        except SnipeItAPIError as exc:
            if exc.status_code in (403, 404):
                return True
            raise
        logger.info(
            "Returned the asset of an abandoned checkout attempt",
            journal_id=pair.journal_id,
            snipeit_asset_id=asset_id,
        )
        return True

    async def _mark_checkout_posting(
        self,
        journal_id: int,
        external_id: str,
        asset_dates: AssetUsageDates,
        session_factory: Any,
        *,
        posting: bool = True,
    ) -> None:
        """Mark the in-progress checkout row as posting, with the asset's dates before.

        Until the posted entry is claimed, another journal's link waits for it
        (see :meth:`_claim_activity_log`): that entry cannot be told apart from
        one made by hand. The marker also tells an abandoned attempt that may
        have taken the asset (see :meth:`_return_abandoned_asset`) from one that
        cannot have. ``posting=False`` clears it, keeping the dates, once
        Snipe-IT has refused the post or rate limited it.
        """
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("""
                        UPDATE sync_metadata
                        SET reference_data = :reference_data, updated_at = now()
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_checkout'
                          AND internal_uuid = :internal_uuid
                          AND external_id = :external_id
                    """),
                    {
                        "user_id": self._user_id,
                        "internal_uuid": str(journal_id),
                        "external_id": external_id,
                        "reference_data": json.dumps(
                            {_ASSET_DATES_BEFORE: asset_dates.to_reference()}
                            | ({_POSTING: True} if posting else {})
                        ),
                    },
                )

    async def _find_unlinked_activity(
        self,
        *,
        asset_id: int,
        action_type: str,
        day: str | None,
        source: str,
        journal_id: int,
        external_id: str,
        session_factory: Any,
        after_log_id: int | None = None,
        at: str | None = None,
        exact: bool = False,
    ) -> int | None:
        """Claim an existing Snipe-IT log entry this journal can link to, if any.

        Candidates are entries dated ``day`` (Snipe-IT's server date) that involve
        the mapped Snipe-IT user, match the wall-clock time ``at`` (see
        :func:`_activity_matches_time`) and, when ``after_log_id`` is given, were
        logged after it; one no other journal holds is claimed on this journal's
        ``source`` row (``external_id``). Linking is best-effort: when the
        activity report cannot be read, nothing is linked and the caller records
        the history as usual.
        """
        if not day or not self._snipeit_user_id:
            return None
        candidates = await self._activity_candidates(
            asset_id=asset_id,
            action_type=action_type,
            day=day,
            after_log_id=after_log_id,
            at=at,
            exact=exact,
        )
        if not candidates:
            return None
        return await self._claim_activity_log(
            candidates,
            source=source,
            asset_id=asset_id,
            journal_id=journal_id,
            external_id=external_id,
            session_factory=session_factory,
            defer_to_posting=not exact,
        )

    async def _activity_candidates(
        self,
        *,
        asset_id: int,
        action_type: str,
        day: str,
        after_log_id: int | None,
        at: str | None,
        exact: bool,
    ) -> list[int]:
        """Page the asset's ``action_type`` activity, newest first, for matches."""
        matches = await self._matching_activity(
            asset_id=asset_id,
            action_type=action_type,
            matches=lambda activity: (
                activity.action_day == day
                and activity.item is not None
                and activity.item.id == asset_id
                and activity.target is not None
                and activity.target.type == "user"
                and str(activity.target.id) == str(self._snipeit_user_id)
                and (after_log_id is None or activity.id > after_log_id)
                and _activity_matches_time(activity, at, exact=exact)
            ),
        )
        return [activity.id for activity in matches]

    async def _matching_activity(
        self,
        *,
        asset_id: int,
        action_type: str,
        matches: Callable[[SnipeItActivity], bool],
    ) -> list[SnipeItActivity]:
        """Page the asset's ``action_type`` activity, newest first, keeping ``matches``.

        Returns nothing when the report is unavailable or unreadable, so callers
        treat it as best-effort.
        """
        found: list[SnipeItActivity] = []
        try:
            for page in range(1, _ACTIVITY_MAX_PAGES + 1):
                response = await self._api_client.list_asset_activity(
                    asset_id, action_type=action_type, page=page, per_page=_PAGE_SIZE
                )
                found.extend(
                    activity
                    for activity in response.rows
                    # Checked here too: some Snipe-IT versions (e.g. 6.3.1)
                    # ignore the report's action_type filter.
                    if activity.action_type == action_type and matches(activity)
                )
                if len(response.rows) < _PAGE_SIZE:
                    break
            else:
                logger.warning(
                    "Stopped searching Snipe-IT activity at the page limit",
                    snipeit_asset_id=asset_id,
                    action_type=action_type,
                )
        except SnipeItAPIError as exc:
            # Transient and auth failures must still retry; a report this API key
            # may not read, or this Snipe-IT version lacks, only skips linking.
            if exc.status_code not in (403, 404):
                raise
            logger.warning(
                "Snipe-IT activity report unavailable; recording without linking",
                snipeit_asset_id=asset_id,
                status_code=exc.status_code,
            )
            return []
        except ValueError:
            # Covers both a body that is not JSON (JSONDecodeError) and one that
            # does not match the report's shape (pydantic's ValidationError).
            logger.warning(
                "Snipe-IT activity report unreadable; recording without linking",
                snipeit_asset_id=asset_id,
            )
            return []
        return found

    async def _claim_activity_log(
        self,
        candidates: list[int],
        *,
        source: str,
        asset_id: int,
        journal_id: int,
        external_id: str,
        session_factory: Any,
        defer_to_posting: bool = False,
    ) -> int | None:
        """Claim the first candidate no other pair holds, or return ``None``.

        The claim is merged into this journal's in-progress ``source`` row while
        a per-asset advisory lock is held, so journals processed at once see each
        other's claims and cannot both link one Snipe-IT entry. A claim left on a
        failed row is stale and ignored. Only this user's journals count: log ids
        are unique within one Snipe-IT instance, and each user has their own.

        With ``defer_to_posting``, a claim waits while another journal is posting
        on the asset: a candidate may be its entry, not yet claimed.

        Raises:
            SnipeItSyncInProgress: ``defer_to_posting`` met another journal's
                in-flight post on this asset.
        """
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
                    {"lock_key": f"{source}:{asset_id}"},
                )
                if defer_to_posting and await self._posting_elsewhere(
                    session, source=source, asset_id=asset_id, journal_id=journal_id
                ):
                    raise SnipeItSyncInProgress(
                        f"Another checkout of asset {asset_id} is being posted"
                    )
                result = await session.execute(
                    text("""
                        SELECT sm.reference_data::jsonb ->> 'snipeit_log_id' AS log_id
                        FROM sync_metadata sm
                        JOIN journals j ON j.id::text = sm.internal_uuid
                        WHERE sm.integration_source = :source
                          AND sm.external_id <> :external_id
                          AND sm.sync_status <> 'failed'
                          AND sm.reference_data LIKE :linked_pattern
                          AND j.user_id = :user_id
                    """),
                    {
                        "source": source,
                        "external_id": external_id,
                        "linked_pattern": '%"snipeit_log_id"%',
                        "user_id": self._user_id,
                    },
                )
                held = {row.log_id for row in result.fetchall()}
                log_id = next(
                    (
                        candidate
                        for candidate in candidates
                        if str(candidate) not in held
                    ),
                    None,
                )
                if log_id is None:
                    return None
                await session.execute(
                    text("""
                        UPDATE sync_metadata
                        SET reference_data = (
                                COALESCE(reference_data, '{}')::jsonb
                                || CAST(:claim AS jsonb)
                            )::text,
                            updated_at = now()
                        WHERE user_id = :user_id
                          AND integration_source = :source
                          AND internal_uuid = :journal_id
                          AND external_id = :external_id
                    """),
                    {
                        "user_id": self._user_id,
                        "claim": json.dumps({"snipeit_log_id": log_id}),
                        "source": source,
                        "journal_id": str(journal_id),
                        "external_id": external_id,
                    },
                )
        return log_id

    async def _posting_elsewhere(
        self, session: Any, *, source: str, asset_id: int, journal_id: int
    ) -> bool:
        """Whether another of the user's journals is posting on this asset now."""
        result = await session.execute(
            text("""
                SELECT 1
                FROM sync_metadata sm
                JOIN journals j ON j.id::text = sm.internal_uuid
                WHERE sm.integration_source = :source
                  AND sm.external_id LIKE :asset_prefix
                  AND sm.internal_uuid <> :journal_id
                  AND sm.sync_status = 'pending'
                  AND sm.updated_at > now() - make_interval(secs => :in_flight)
                  AND sm.reference_data LIKE :posting_pattern
                  AND (sm.reference_data::jsonb ->> :posting) = 'true'
                  AND j.user_id = :user_id
                LIMIT 1
            """),
            {
                "source": source,
                "asset_prefix": f"{source}:{asset_id}:%",
                "journal_id": str(journal_id),
                "in_flight": IN_FLIGHT_LOCK_SECONDS,
                "posting_pattern": f'%"{_POSTING}"%',
                "posting": _POSTING,
                "user_id": self._user_id,
            },
        )
        return result.fetchone() is not None

    async def _unlock_pending_checkout(
        self,
        pair: GearUsagePair,
        session_factory: Any,
        error_message: str,
    ) -> None:
        """Mark a pending checkout sync as failed to release the lock for future retries."""
        try:
            async with session_factory() as session:
                async with session.begin():
                    await session.execute(
                        text("""
                            UPDATE sync_metadata
                            SET sync_status = 'failed',
                                updated_at = now(),
                                error_message = :error_message
                            WHERE user_id = :user_id
                              AND integration_source = 'snipeit_checkout'
                              AND external_id = :external_id
                        """),
                        {
                            "user_id": self._user_id,
                            "external_id": pair.checkout_external_id,
                            "error_message": error_message,
                        },
                    )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Failed to unlock pending checkout",
                journal_id=pair.journal_id,
                snipeit_asset_id=pair.asset_id,
                error=str(exc),
            )

    # -- Outbound Checkin Sync Methods --------------------------------------

    async def push_checkin_create(
        self,
        pair: GearUsagePair,
        session_factory: Any,
        note: str | None = None,
        checkin_at: date | None = None,
        usage_dates: AssetUsageDates | None = None,
    ) -> bool:
        """Return (check in) the asset a (journal, asset) pair checked out.

        Works from the pair's ``snipeit_checkout`` sync metadata row rather than
        the journal/gear-usage tables, so this still works after the journal (and
        its cascade-deleted usage data) is gone — e.g. when triggered by
        ``JournalDeleted``. A no-op when no successful checkout was recorded.
        Idempotency is enforced via a ``snipeit_checkin`` sync metadata row,
        mirroring :meth:`push_checkout_create`.

        Args:
            pair: The (journal, asset) pair whose checkout should be reversed.
            session_factory: Async session factory for DB queries.
            note: Optional note recorded on the Snipe-IT check-in (the usage
                window, when known).
            checkin_at: The local date the asset was returned. Sent as Snipe-IT's
                ``checkin_at`` so the check-in is backdated; ``None`` lets
                Snipe-IT stamp the check-in now (e.g. on journal deletion).
            usage_dates: The usage's own checkout and check-in times. Snipe-IT
                sets the asset's last check-in to now (and a historical checkout
                replaced its last checkout), so after a posted check-in each is
                restored to the later of these and the asset's dates from before
                the checkout. ``None`` leaves the asset's dates as Snipe-IT set
                them (e.g. on journal deletion, when now is right).

        Returns:
            ``True`` only when a check-in was actively performed against Snipe-IT;
            ``False`` for any no-op (no checkout, already checked in) or terminal
            non-retryable outcome (403/404).

        Raises:
            SnipeItSyncInProgress: Another worker holds this journal's check-in.
                The caller's event must be retried rather than acknowledged: a
                checkout-date change arriving now could otherwise never supersede
                the check-in once it lands.
        """
        journal_id = pair.journal_id
        snipeit_asset_id = pair.asset_id
        # 1. Confirm a successful checkout exists.
        async with session_factory() as session:
            checkout_result = await session.execute(
                text("""
                    SELECT sync_status, reference_data
                    FROM sync_metadata
                    WHERE user_id = :user_id
                      AND integration_source = 'snipeit_checkout'
                      AND external_id = :external_id
                """),
                {"user_id": self._user_id, "external_id": pair.checkout_external_id},
            )
            checkout_row = checkout_result.fetchone()

        if not checkout_row or checkout_row.sync_status != "success":
            logger.debug(
                "Skipping checkin: no successful checkout recorded for the pair",
                journal_id=journal_id,
                snipeit_asset_id=snipeit_asset_id,
            )
            return False

        external_id = pair.checkin_external_id

        # 2. Acquire a distributed lock by marking the checkin as pending.
        async with session_factory() as session:
            async with session.begin():
                # Key on (integration_source, external_id) — the table's unique
                # key — so the lock and finalize always target exactly this row.
                checkin_meta_result = await session.execute(
                    text("""
                        SELECT sync_status, extract(epoch from (now() - updated_at)) as age_seconds
                        FROM sync_metadata
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_checkin'
                          AND external_id = :external_id
                        FOR UPDATE SKIP LOCKED
                    """),
                    {"user_id": self._user_id, "external_id": external_id},
                )
                row = checkin_meta_result.fetchone()
                if row:
                    if row.sync_status == "success":
                        logger.debug(
                            "Skipping checkin: already checked in",
                            journal_id=journal_id,
                        )
                        return False
                    if (
                        row.sync_status == "pending"
                        and row.age_seconds is not None
                        and row.age_seconds < IN_FLIGHT_LOCK_SECONDS
                    ):
                        raise SnipeItSyncInProgress(
                            f"Check-in of {external_id} is in flight"
                        )

                    await session.execute(
                        text("""
                            UPDATE sync_metadata
                            SET sync_status = 'pending', updated_at = now()
                            WHERE user_id = :user_id
                              AND integration_source = 'snipeit_checkin'
                              AND external_id = :external_id
                        """),
                        {"user_id": self._user_id, "external_id": external_id},
                    )
                else:
                    insert_result = await session.execute(
                        text("""
                            INSERT INTO sync_metadata
                                (user_id, internal_uuid, integration_source, external_id,
                                 last_synced_at, version_hash, sync_status,
                                 error_message, retry_count, created_at, updated_at)
                            VALUES
                                (:user_id, :internal_uuid, 'snipeit_checkin', :external_id,
                                 now(), 'PENDING', 'pending', NULL, 0, now(), now())
                            ON CONFLICT (user_id, integration_source, external_id)
                            DO NOTHING
                            RETURNING id
                        """),
                        {
                            "user_id": self._user_id,
                            "internal_uuid": str(journal_id),
                            "external_id": external_id,
                        },
                    )
                    if not insert_result.fetchone():
                        raise SnipeItSyncInProgress(
                            f"Check-in of {external_id} is locked by another worker"
                        )

        # 3. Build the checkin payload and POST to Snipe-IT.
        payload: dict[str, Any] = {}
        if note:
            payload["note"] = note
        if checkin_at:
            payload["checkin_at"] = checkin_at.isoformat()

        # A checkout linked to existing Snipe-IT history may already have been
        # returned there too; link that check-in rather than POST another.
        checkout_log_id = self._recorded_log_id(checkout_row.reference_data)
        linked_log_id: int | None = None
        restore_baseline: AssetUsageDates | None = None
        try:
            if checkin_at and checkout_log_id is not None:
                linked_log_id = await self._find_unlinked_activity(
                    asset_id=snipeit_asset_id,
                    action_type="checkin from",
                    day=checkin_at.isoformat(),
                    source="snipeit_checkin",
                    journal_id=journal_id,
                    external_id=external_id,
                    session_factory=session_factory,
                    after_log_id=checkout_log_id,
                )
            if linked_log_id is None:
                if usage_dates is not None:
                    restore_baseline = await self._checkin_restore_baseline(
                        snipeit_asset_id, checkout_row.reference_data
                    )
                await self._api_client.checkin_asset(
                    asset_id=snipeit_asset_id,
                    payload=payload,
                )
        except SnipeItAPIError as exc:
            # 403/404 is non-retryable: the asset is already returned / gone (404)
            # or we are not permitted to return it (403). Record a terminal
            # outcome so the periodic sweep and update reconcile stop re-attempting
            # it (a 'failed' row would be re-selected every sweep).
            if exc.status_code in (403, 404):
                logger.warning(
                    "Snipe-IT checkin failed (not found/forbidden); marking terminal",
                    journal_id=journal_id,
                    snipeit_asset_id=snipeit_asset_id,
                    status_code=exc.status_code,
                )
                await self._finalize_checkin(
                    journal_id,
                    external_id,
                    session_factory,
                    error_message=f"{TERMINAL_ERROR_PREFIX} API {exc.status_code}",
                    checkin_at=checkin_at,
                )
                return False

            await self._unlock_pending_checkin(
                journal_id, external_id, session_factory, str(exc)[:255]
            )
            raise
        except _RELEASES_LOCK as exc:
            await self._unlock_pending_checkin(
                journal_id, external_id, session_factory, _failure_message(exc)
            )
            raise

        # 4. Record the checkin as successful.
        await self._finalize_checkin(
            journal_id,
            external_id,
            session_factory,
            checkin_at=checkin_at,
            snipeit_log_id=linked_log_id,
        )

        if linked_log_id is not None:
            logger.info(
                "Linked existing Snipe-IT check-in",
                journal_id=journal_id,
                snipeit_asset_id=snipeit_asset_id,
                snipeit_log_id=linked_log_id,
            )
            return False

        logger.info(
            "Successfully checked in asset to Snipe-IT",
            journal_id=journal_id,
            snipeit_asset_id=snipeit_asset_id,
        )
        if usage_dates is not None and restore_baseline is not None:
            # A checkout linked to existing history left Snipe-IT's own date,
            # unless the worker read the asset first: it posted that checkout
            # itself and linked it only because the response was lost.
            worker_checkout = (
                checkout_log_id is None
                or AssetUsageDates.from_reference(checkout_row.reference_data)
                is not None
            )
            await self._restore_asset_dates(
                pair,
                restore_baseline.latest(usage_dates).payload(
                    include_checkout=worker_checkout
                ),
                session_factory,
            )
        return True

    async def _checkin_restore_baseline(
        self, asset_id: int, checkout_reference: object
    ) -> AssetUsageDates | None:
        """Return the asset dates a check-in's restore must not move backwards.

        These are the dates read before the journal's checkout. A checkout
        recorded without them (before they were kept, or linked to existing
        history) falls back to the asset as it is now: still checked out, so its
        last check-in is the one before this usage. ``None`` when that read
        fails, as restoring against nothing could move a later date back.
        """
        kept = AssetUsageDates.from_reference(checkout_reference)
        if kept is not None:
            return kept
        try:
            asset = await self._api_client.get_asset(asset_id)
        except Exception:  # noqa: BLE001
            logger.warning(
                "Could not read Snipe-IT asset dates; they will not be restored",
                snipeit_asset_id=asset_id,
                exc_info=True,
            )
            return None
        return AssetUsageDates.from_asset(asset)

    async def _restore_asset_dates(
        self, pair: GearUsagePair, payload: dict[str, str], session_factory: Any
    ) -> None:
        """PATCH an asset's last checkout/check-in after a posted check-in.

        Never raises: the check-in is already recorded, and raising would retry,
        and so re-post, a check-in Snipe-IT already has. A transient failure
        (see :func:`_is_restore_retryable`) is kept on the check-in row instead,
        for the pair's next reconcile to retry (:meth:`_retry_pending_restore`);
        a PATCH Snipe-IT rejected is only logged. A worker dying before the
        failure is kept loses the restore, leaving the dates as Snipe-IT set
        them.
        """
        if not payload:
            return
        try:
            await self._api_client.update_asset(pair.asset_id, payload)
        except Exception as exc:  # noqa: BLE001
            if not _is_restore_retryable(exc):
                logger.warning(
                    "Snipe-IT rejected the asset dates restored after check-in",
                    journal_id=pair.journal_id,
                    snipeit_asset_id=pair.asset_id,
                    exc_info=True,
                )
                return
            logger.warning(
                "Failed to restore Snipe-IT asset dates after check-in; "
                "keeping them for the next sync",
                journal_id=pair.journal_id,
                snipeit_asset_id=pair.asset_id,
                exc_info=True,
            )
            await self._save_pending_restore(
                pair,
                PendingRestore(payload=payload, failed_at=datetime.now(tz=UTC)),
                session_factory,
            )

    async def _save_pending_restore(
        self, pair: GearUsagePair, pending: PendingRestore, session_factory: Any
    ) -> None:
        """Keep a failed restore on the pair's check-in row; never raises."""
        try:
            async with session_factory() as session:
                async with session.begin():
                    await session.execute(
                        text("""
                            UPDATE sync_metadata
                            SET reference_data = (
                                    COALESCE(reference_data::jsonb, '{}'::jsonb)
                                    || jsonb_build_object(
                                        CAST(:key AS text), CAST(:pending AS jsonb))
                                )::text,
                                updated_at = now()
                            WHERE user_id = :user_id
                              AND integration_source = 'snipeit_checkin'
                              AND external_id = :external_id
                        """),
                        {
                            "user_id": self._user_id,
                            "external_id": pair.checkin_external_id,
                            "key": _PENDING_ASSET_DATES,
                            "pending": json.dumps(pending.to_reference()),
                        },
                    )
        except Exception:  # noqa: BLE001
            logger.error(
                "Failed to keep a failed Snipe-IT asset date restore; "
                "it will not be retried",
                journal_id=pair.journal_id,
                snipeit_asset_id=pair.asset_id,
                exc_info=True,
            )

    async def _retry_pending_restore(
        self,
        pair: GearUsagePair,
        checkin_reference: object,
        zone: str | None,
        session_factory: Any,
    ) -> bool:
        """Send a check-in's kept asset-date restore again.

        The asset is read first, and a date Snipe-IT shows as later than the
        failure (read in ``zone``, see :func:`_snipeit_zone`) is left alone: it
        was set by a checkout or check-in since, which the kept, older date
        must not undo. The restore is forgotten once sent, or once Snipe-IT
        rejects it, and kept while it still fails transiently.

        Returns:
            ``False`` while the restore is still pending, so the caller holds
            the pair: another checkout of it would read the wrong dates as the
            ones to restore. ``True`` otherwise, including when none was kept.

        Raises:
            SnipeItRateLimitError: Snipe-IT is still rate limiting; the restore
                is kept for a later sync.
        """
        pending = PendingRestore.from_reference(checkin_reference)
        if pending is None:
            return True
        try:
            asset = await self._api_client.get_asset(pair.asset_id)
            payload = pending.still_due(AssetUsageDates.from_asset(asset), zone)
            if payload:
                await self._api_client.update_asset(pair.asset_id, payload)
        except SnipeItRateLimitError:
            raise
        except Exception as exc:  # noqa: BLE001
            if _is_restore_retryable(exc):
                logger.warning(
                    "Retried Snipe-IT asset date restore failed; keeping it",
                    journal_id=pair.journal_id,
                    snipeit_asset_id=pair.asset_id,
                    exc_info=True,
                )
                return False
            logger.warning(
                "Snipe-IT rejected a retried asset date restore; dropping it",
                journal_id=pair.journal_id,
                snipeit_asset_id=pair.asset_id,
                exc_info=True,
            )
        await self._clear_pending_restore(pair, pending, session_factory)
        return True

    async def _clear_pending_restore(
        self, pair: GearUsagePair, pending: PendingRestore, session_factory: Any
    ) -> None:
        """Forget a kept restore, unless a newer one has replaced it since."""
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("""
                        UPDATE sync_metadata
                        SET reference_data = (reference_data::jsonb - :key)::text,
                            updated_at = now()
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_checkin'
                          AND external_id = :external_id
                          AND reference_data::jsonb -> :key
                              = CAST(:pending AS jsonb)
                    """),
                    {
                        "user_id": self._user_id,
                        "external_id": pair.checkin_external_id,
                        "key": _PENDING_ASSET_DATES,
                        "pending": json.dumps(pending.to_reference()),
                    },
                )

    async def _finalize_checkin(
        self,
        journal_id: int,
        external_id: str,
        session_factory: Any,
        error_message: str | None = None,
        checkin_at: date | None = None,
        snipeit_log_id: int | None = None,
    ) -> None:
        """Mark a checkin sync row terminal (``success``) so it is not retried.

        Used both for a confirmed return and for non-retryable 403/404 outcomes
        (which carry an ``error_message`` for diagnostics). A terminal ``success``
        row removes the journal from the periodic sweep's selection.
        """
        reference: dict[str, Any] = {
            "checkin_at": checkin_at.isoformat() if checkin_at else None
        }
        if snipeit_log_id is not None:
            reference["snipeit_log_id"] = snipeit_log_id
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("""
                        UPDATE sync_metadata
                        SET version_hash = 'CHECKED_IN',
                            last_synced_at = now(),
                            sync_status = 'success',
                            error_message = :error_message,
                            reference_data = :reference_data,
                            updated_at = now()
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_checkin'
                          AND internal_uuid = :internal_uuid
                          AND external_id = :external_id
                    """),
                    {
                        "user_id": self._user_id,
                        "internal_uuid": str(journal_id),
                        "external_id": external_id,
                        "error_message": error_message,
                        "reference_data": json.dumps(reference),
                    },
                )

    async def _unlock_pending_checkin(
        self,
        journal_id: int,
        external_id: str,
        session_factory: Any,
        error_message: str,
    ) -> None:
        """Mark a pending checkin sync as failed to release the lock for future retries."""
        try:
            async with session_factory() as session:
                async with session.begin():
                    await session.execute(
                        text("""
                            UPDATE sync_metadata
                            SET sync_status = 'failed',
                                updated_at = now(),
                                error_message = :error_message
                            WHERE user_id = :user_id
                              AND integration_source = 'snipeit_checkin'
                              AND internal_uuid = :internal_uuid
                              AND external_id = :external_id
                        """),
                        {
                            "user_id": self._user_id,
                            "internal_uuid": str(journal_id),
                            "external_id": external_id,
                            "error_message": error_message,
                        },
                    )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Failed to unlock pending checkin",
                journal_id=journal_id,
                error=str(exc),
            )

    async def reconcile_gear_usage(
        self,
        journal_id: int,
        session_factory: Any,
        *,
        asset_id: int | None = None,
    ) -> None:
        """Reconcile a GEAR_USAGE journal's Snipe-IT state after an update.

        Each gear item the journal lists is reconciled as its own (journal,
        asset) pair (see :meth:`_reconcile_pair`). A pair recorded for a gear
        item the journal no longer lists — removed, or the whole GEAR_USAGE type
        dropped — is released (see :meth:`_release_removed_pair`). ``asset_id``
        limits this to that one pair, whether it is reconciled or released, and
        touches no other.
        """
        data = await self._fetch_journal_and_gear_usages(journal_id, session_factory)
        if not data:
            return
        journal_row, usages = data
        recorded = await self._recorded_checkouts(journal_id, session_factory)

        # Removed items first: an asset leaves before its replacement is taken.
        listed = {usage.asset_id for usage in usages}
        for recorded_asset_id, checkout_row in recorded.items():
            if asset_id is not None and recorded_asset_id != asset_id:
                continue
            if recorded_asset_id not in listed:
                await self._release_removed_pair(
                    GearUsagePair(journal_id, recorded_asset_id),
                    checkout_row,
                    session_factory,
                    zone=_snipeit_zone(journal_row),
                )

        for usage in usages:
            if usage.asset_id is None:
                continue
            if asset_id is not None and usage.asset_id != asset_id:
                continue
            await self._reconcile_pair(
                GearUsagePair(journal_id, usage.asset_id),
                journal_row,
                usage,
                recorded.get(usage.asset_id),
                session_factory,
            )

    async def _recorded_checkouts(
        self, journal_id: int, session_factory: Any
    ) -> dict[int, Any]:
        """The journal's checkout rows, with their check-ins, by asset id."""
        async with session_factory() as session:
            result = await session.execute(
                text(f"""
                    SELECT co.sync_status, co.external_id, co.reference_data,
                           extract(epoch from (now() - co.updated_at)) AS age_seconds,
                           ci.sync_status AS checkin_status,
                           ci.error_message AS checkin_error,
                           ci.reference_data AS checkin_reference
                    FROM sync_metadata co
                    LEFT JOIN sync_metadata ci ON {_CHECKIN_OF_CHECKOUT}
                    WHERE co.user_id = :user_id
                      AND co.integration_source = 'snipeit_checkout'
                      AND co.internal_uuid = :journal_id
                """),
                {"user_id": self._user_id, "journal_id": str(journal_id)},
            )
            rows = result.fetchall()
        recorded: dict[int, Any] = {}
        for row in rows:
            recorded_asset_id = _checkout_asset_id(row.external_id)
            if recorded_asset_id is not None:
                recorded[recorded_asset_id] = row
        return recorded

    async def _reconcile_pair(
        self,
        pair: GearUsagePair,
        journal_row: Any,
        usage: _GearUsage,
        checkout_row: Any,
        session_factory: Any,
    ) -> None:
        """Reconcile one (journal, asset) pair's Snipe-IT state.

        Desired state: the asset is checked out on the local checkout date and,
        once the usage period has ended, checked in on its local check-in date.
        Snipe-IT's activity log cannot be edited, so history is only added where
        it is missing:

        - No successful checkout: create it (which checks the asset straight
          back in when the period is already past).
        - The checkout date changed after the asset was checked in: supersede
          the recorded pair and record a new checkout and check-in.
        - The checkout was linked to another usage's log entry (one at another
          time of that day) and the asset is back: release the linked pair and
          record the item's own.
        - Otherwise: check the asset in once the period has ended. This is a
          no-op when already checked in, so a changed check-in date alone is not
          re-recorded. If the check-in closes a checkout recorded on an older
          date, the corrected pair is recorded straight after.

        A checkout recorded before its dates were stored, or one whose check-in
        ended in a terminal 403/404 (the asset may still be out), is never
        superseded.

        Before any of that, a checked-in pair's restore of the asset's dates
        that failed is sent again (:meth:`_retry_pending_restore`), and the
        pair is left alone while it still fails: superseding it would check the
        asset out again with the wrong dates read as the ones to restore.
        """
        journal_id = pair.journal_id
        if not checkout_row or checkout_row.sync_status != "success":
            # No successful checkout yet — create it (handles immediate checkin).
            if self._snipeit_user_id:
                await self._push_pair_checkout(
                    pair, journal_row, usage, session_factory
                )
            return

        zone = _snipeit_zone(journal_row)
        if (
            checkout_row.checkin_status == "success"
            and not await self._retry_pending_restore(
                pair, checkout_row.checkin_reference, zone, session_factory
            )
        ):
            return
        checkout_date = usage.checkout_date or journal_row.event_date_range_start
        checkin_date = usage.checkin_date or journal_row.event_date_range_end

        recorded_checkout_at = self._recorded_checkout_at(checkout_row.reference_data)
        checkout_at = _format_date_for_snipeit(checkout_date, zone)
        checkout_date_changed = (
            recorded_checkout_at is not None
            and checkout_at is not None
            and recorded_checkout_at != checkout_at
        )
        if (
            checkout_date_changed
            and checkout_row.checkin_status == "success"
            and checkout_row.checkin_error is None
        ):
            if await self._asset_is_free(
                checkout_row.external_id, journal_id=journal_id
            ) and await self._supersede_checkout(
                pair,
                recorded_reference=checkout_row.reference_data,
                session_factory=session_factory,
                reason="checkout date changed",
            ):
                await self._push_pair_checkout(
                    pair, journal_row, usage, session_factory
                )
            return

        if (
            not checkout_date_changed
            and checkout_row.checkin_status == "success"
            and checkout_row.checkin_error is None
            and await self._linked_to_another_checkout(
                checkout_row.external_id,
                checkout_row.reference_data,
                at=_snipeit_datetime(checkout_date, zone),
            )
        ):
            if await self._asset_is_free(
                checkout_row.external_id, journal_id=journal_id
            ) and await self._supersede_checkout(
                pair,
                recorded_reference=checkout_row.reference_data,
                session_factory=session_factory,
                reason="linked log entry belongs to another checkout",
            ):
                await self._push_pair_checkout(
                    pair, journal_row, usage, session_factory
                )
            return

        if _usage_period_has_ended(checkin_date):
            note = (
                f"Usage period {checkout_at} "
                f"to {_format_date_for_snipeit(checkin_date, zone)}"
            )
            checked_in = await self.push_checkin_create(
                pair,
                session_factory=session_factory,
                note=note,
                checkin_at=_snipeit_checkin_at(_local_date(checkin_date, zone)),
                usage_dates=AssetUsageDates.from_instants(
                    checkout_date, checkin_date, zone
                ),
            )
            if checked_in and checkout_date_changed:
                # That check-in closed a checkout recorded on the old date; with
                # the asset back, the pass above now records the corrected pair.
                await self.reconcile_gear_usage(
                    journal_id, session_factory, asset_id=pair.asset_id
                )

    async def _release_removed_pair(
        self,
        pair: GearUsagePair,
        checkout_row: Any,
        session_factory: Any,
        *,
        zone: str | None,
    ) -> None:
        """Undo what Snipe-IT holds for a gear item the journal no longer lists.

        A pair whose checkout and check-in are both recorded is history, and
        Snipe-IT's log cannot be edited, so it is kept. A pair still checked out
        is checked in now and then forgotten, so adding the item back records a
        new pair. A kept pair whose restore of the asset's dates failed has it
        sent again (in ``zone``, see :meth:`_retry_pending_restore`). A failed attempt may still have checked the asset out, so it
        is returned if nothing else may hold it, then forgotten; while something
        else may hold it, the pair is kept for a later sync to retry.

        Raises:
            SnipeItSyncInProgress: The pair's checkout, or another pair's
                checkout of the asset, is in flight.
        """
        if checkout_row.sync_status == "success":
            if checkout_row.checkin_status == "success":
                await self._retry_pending_restore(
                    pair, checkout_row.checkin_reference, zone, session_factory
                )
                return
            if await self.push_checkin_create(
                pair,
                session_factory=session_factory,
                note="Removed from the gear usage journal",
            ):
                await self._forget_pair(pair, session_factory)
            return
        _raise_if_checkout_in_flight(pair, checkout_row)
        if await self._return_abandoned_asset(
            pair, checkout_row, session_factory=session_factory
        ):
            await self._forget_pair(pair, session_factory)

    async def release_deleted_journal(
        self, journal_id: int, session_factory: Any
    ) -> None:
        """Release every (journal, asset) pair a deleted gear-usage journal recorded.

        The journal's gear items are gone with it, so its pairs are read from
        the checkout sync rows. A successful checkout is checked in. A failed or
        abandoned attempt may still have checked the asset out (a lost
        response), so the asset is returned if nothing else may hold it, and the
        pair is then forgotten either way: unlike a removed gear item, no later
        sync reaches a deleted journal's rows, so a kept row would never be
        retried. While another pair may hold the asset it is left out — the
        recoverable choice — to be returned by that pair's own check-in.

        Raises:
            SnipeItSyncInProgress: A pair's checkout is being posted now; the
                event is redelivered, and checks the asset in once it lands. A
                post that outlives the lock lands after its rows are forgotten,
                which every abandoned lock already accepts. Raised too while
                another journal's checkout of an abandoned pair's asset is in
                flight: its outcome decides whether the asset is returned.
        """
        recorded = await self._recorded_checkouts(journal_id, session_factory)
        for asset_id, checkout_row in sorted(recorded.items()):
            pair = GearUsagePair(journal_id, asset_id)
            if checkout_row.sync_status == "success":
                await self.push_checkin_create(
                    pair,
                    session_factory=session_factory,
                    note=_JOURNAL_DELETED_NOTE,
                )
                continue
            _raise_if_checkout_in_flight(pair, checkout_row)
            if not await self._return_abandoned_asset(
                pair,
                checkout_row,
                session_factory=session_factory,
                note=_JOURNAL_DELETED_NOTE,
            ):
                logger.warning(
                    "Leaving a deleted journal's asset out: another pair may hold it",
                    journal_id=journal_id,
                    snipeit_asset_id=asset_id,
                )
            await self._forget_pair(pair, session_factory)

    async def _forget_pair(self, pair: GearUsagePair, session_factory: Any) -> None:
        """Delete a (journal, asset) pair's checkout and check-in sync rows."""
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("""
                        DELETE FROM sync_metadata
                        WHERE user_id = :user_id
                          AND ((integration_source = 'snipeit_checkout'
                                AND external_id = :checkout_external_id)
                               OR (integration_source = 'snipeit_checkin'
                                   AND external_id = :checkin_external_id))
                    """),
                    {
                        "user_id": self._user_id,
                        "checkout_external_id": pair.checkout_external_id,
                        "checkin_external_id": pair.checkin_external_id,
                    },
                )
        logger.info(
            "Released a Snipe-IT pair",
            journal_id=pair.journal_id,
            snipeit_asset_id=pair.asset_id,
        )

    async def _asset_is_free(self, external_id: object, *, journal_id: int) -> bool:
        """Whether a checkout row's asset is checked in, so a new pair can be recorded.

        This journal's check-in does not mean the asset is free now: another
        usage may have it out, and Snipe-IT refuses to check out an asset that
        is. The recorded pair is then kept, to be re-recorded by a later update.
        """
        asset_id = _checkout_asset_id(external_id)
        if asset_id is None:
            return False
        try:
            asset = await self._api_client.get_asset(asset_id)
        except SnipeItAPIError as exc:
            if exc.status_code in (403, 404):
                return False
            raise
        if asset.assigned_to is not None:
            logger.info(
                "Keeping recorded Snipe-IT pair while the asset is checked out",
                journal_id=journal_id,
                snipeit_asset_id=asset_id,
            )
            return False
        return True

    async def _supersede_checkout(
        self,
        pair: GearUsagePair,
        *,
        recorded_reference: str,
        session_factory: Any,
        reason: str,
    ) -> bool:
        """Release a pair's recorded checkout and check-in so a new pair is made.

        The checkout row is reset to ``failed``, which :meth:`_push_pair_checkout`
        retries, and the check-in row is removed. The reset only matches while
        the row still holds ``recorded_reference``, so a concurrent update that
        read the same dates matches nothing and returns ``False`` instead of
        recording a second pair.
        """
        async with session_factory() as session:
            async with session.begin():
                result = await session.execute(
                    text("""
                        UPDATE sync_metadata
                        SET sync_status = 'failed',
                            error_message = :error_message,
                            updated_at = now()
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_checkout'
                          AND external_id = :external_id
                          AND sync_status = 'success'
                          AND reference_data = :recorded_reference
                        RETURNING id
                    """),
                    {
                        "user_id": self._user_id,
                        "external_id": pair.checkout_external_id,
                        "recorded_reference": recorded_reference,
                        "error_message": f"Superseded: {reason}",
                    },
                )
                if result.fetchone() is None:
                    logger.debug(
                        "Skipping checkout supersede: already superseded",
                        journal_id=pair.journal_id,
                        snipeit_asset_id=pair.asset_id,
                    )
                    return False
                await session.execute(
                    text("""
                        DELETE FROM sync_metadata
                        WHERE user_id = :user_id
                          AND integration_source = 'snipeit_checkin'
                          AND external_id = :external_id
                    """),
                    {"user_id": self._user_id, "external_id": pair.checkin_external_id},
                )

        logger.info(
            "Superseded Snipe-IT checkout",
            journal_id=pair.journal_id,
            snipeit_asset_id=pair.asset_id,
            reason=reason,
        )
        return True

    async def _linked_to_another_checkout(
        self, external_id: object, reference_data: object, *, at: str | None
    ) -> bool:
        """Whether a linked checkout's log entry is another checkout's, not this one's.

        Only a checkout linked without reading the asset first is checked: one
        the worker read the asset for was posted by it and linked only because
        the response was lost. Such an entry with a time of day other than
        ``at`` is another usage of the asset that day, which a checkout used to
        link before posted entries were kept.
        """
        log_id = self._recorded_log_id(reference_data)
        if log_id is None or AssetUsageDates.from_reference(reference_data) is not None:
            return False
        asset_id = _checkout_asset_id(external_id)
        if asset_id is None:
            return False
        linked = await self._matching_activity(
            asset_id=asset_id,
            action_type="checkout",
            matches=lambda activity: activity.id == log_id,
        )
        return any(not _activity_matches_time(activity, at) for activity in linked)

    @staticmethod
    def _recorded_reference(reference_data: object) -> dict[str, Any]:
        """Decode a sync row's ``reference_data``, or ``{}`` when it holds none."""
        if not isinstance(reference_data, str):
            return {}
        try:
            recorded = json.loads(reference_data)
        except ValueError:
            return {}
        return recorded if isinstance(recorded, dict) else {}

    @classmethod
    def _recorded_checkout_at(cls, reference_data: object) -> str | None:
        """Return the ``checkout_at`` a checkout sync row recorded, if any."""
        value = cls._recorded_reference(reference_data).get("checkout_at")
        return value if isinstance(value, str) else None

    @classmethod
    def _recorded_posting(cls, reference_data: object) -> bool:
        """Whether a checkout attempt got as far as posting to Snipe-IT."""
        return cls._recorded_reference(reference_data).get(_POSTING) is True

    @classmethod
    def _recorded_log_id(cls, reference_data: object) -> int | None:
        """Return the Snipe-IT log id a sync row was linked to, if any."""
        value = cls._recorded_reference(reference_data).get("snipeit_log_id")
        return value if isinstance(value, int) else None


def _later(first: datetime | None, second: datetime | None) -> datetime | None:
    """Return the later of two optional datetimes (a missing one loses)."""
    return max((value for value in (first, second) if value is not None), default=None)


@dataclass(frozen=True)
class AssetUsageDates:
    """An asset's last checkout and check-in, as Snipe-IT's naive wall-clock times.

    Snipe-IT sets an asset's ``last_checkin`` to the moment a check-in is posted
    and its ``last_checkout`` to whatever a checkout says, so recording past
    usage leaves both wrong. The dates read before the worker checks an asset
    out are kept on the checkout sync row, and after the check-in each is
    restored to the later of that value and the usage's own date, so importing
    an older trip never makes an asset look less recently used.
    """

    last_checkout: datetime | None = None
    last_checkin: datetime | None = None

    @classmethod
    def from_asset(cls, asset: SnipeItAsset) -> AssetUsageDates:
        """Read the dates of a ``GET /hardware/{id}`` response."""
        return cls(
            last_checkout=parse_wall_clock(
                asset.last_checkout.datetime if asset.last_checkout else None
            ),
            last_checkin=parse_wall_clock(
                asset.last_checkin.datetime if asset.last_checkin else None
            ),
        )

    @classmethod
    def from_instants(
        cls,
        checkout: date | datetime | None,
        checkin: date | datetime | None,
        zone: str | None,
    ) -> AssetUsageDates:
        """The usage's own checkout and check-in, read in Snipe-IT's zone."""
        return cls(
            last_checkout=_snipeit_wall_clock(checkout, zone),
            last_checkin=_snipeit_wall_clock(checkin, zone),
        )

    @classmethod
    def from_reference(cls, reference_data: object) -> AssetUsageDates | None:
        """Return the dates a checkout sync row kept, or ``None`` if it kept none."""
        kept = SnipeItSyncService._recorded_reference(reference_data).get(
            _ASSET_DATES_BEFORE
        )
        if not isinstance(kept, dict):
            return None
        return cls(
            last_checkout=parse_wall_clock(kept.get("last_checkout")),
            last_checkin=parse_wall_clock(kept.get("last_checkin")),
        )

    def to_reference(self) -> dict[str, str | None]:
        """The dates as kept on a checkout sync row's ``reference_data``."""
        return {
            "last_checkout": _format_wall_clock(self.last_checkout),
            "last_checkin": _format_wall_clock(self.last_checkin),
        }

    def latest(self, other: AssetUsageDates) -> AssetUsageDates:
        """Each date as the later of this one and ``other``'s."""
        return AssetUsageDates(
            last_checkout=_later(self.last_checkout, other.last_checkout),
            last_checkin=_later(self.last_checkin, other.last_checkin),
        )

    def payload(self, *, include_checkout: bool) -> dict[str, str]:
        """The ``PATCH /hardware/{id}`` fields setting the dates that are known."""
        fields = {"last_checkin": self.last_checkin}
        if include_checkout:
            fields["last_checkout"] = self.last_checkout
        return {
            name: value.strftime(SNIPEIT_DATETIME_FORMAT)
            for name, value in fields.items()
            if value is not None
        }


@dataclass(frozen=True)
class PendingRestore:
    """An asset-date restore that failed after its check-in, kept to retry.

    ``payload`` is the ``PATCH /hardware/{id}`` body the check-in computed; it
    cannot be computed again later, as the asset's dates are by then the wrong
    ones it was meant to replace. ``failed_at`` is when it failed, so a retry
    can tell a date set since then from the one Snipe-IT stamped on the
    check-in.
    """

    payload: dict[str, str]
    failed_at: datetime

    @classmethod
    def from_reference(cls, reference_data: object) -> PendingRestore | None:
        """Return the restore a check-in sync row kept, or ``None``."""
        kept = SnipeItSyncService._recorded_reference(reference_data).get(
            _PENDING_ASSET_DATES
        )
        if not isinstance(kept, dict):
            return None
        payload = kept.get("payload")
        try:
            failed_at = datetime.fromisoformat(str(kept.get("failed_at")))
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        return cls(
            payload={str(name): str(value) for name, value in payload.items()},
            failed_at=failed_at,
        )

    def to_reference(self) -> dict[str, Any]:
        """The restore as kept on a check-in sync row's ``reference_data``."""
        return {"payload": self.payload, "failed_at": self.failed_at.isoformat()}

    def still_due(self, current: AssetUsageDates, zone: str | None) -> dict[str, str]:
        """The fields to send, leaving out each date set after the failure.

        ``current`` is the asset as Snipe-IT shows it now, in its naive wall
        clock, so the failure time is read in the same ``zone``.
        """
        failed_at = _snipeit_wall_clock(self.failed_at, zone)
        now_shown = {
            "last_checkout": current.last_checkout,
            "last_checkin": current.last_checkin,
        }
        return {
            name: value
            for name, value in self.payload.items()
            if (shown := now_shown.get(name)) is None
            or failed_at is None
            or shown <= failed_at
        }


@dataclass(frozen=True)
class UnsyncedGearUsage:
    """A (journal, asset) pair whose Snipe-IT checkout or check-in is unfinished.

    It may be for a gear item the journal no longer lists; reconciling the pair
    releases it then.
    """

    journal_id: int
    asset_id: int
    checkout_at: datetime

    @property
    def pair(self) -> GearUsagePair:
        """The (journal, asset) pair to reconcile."""
        return GearUsagePair(self.journal_id, self.asset_id)


async def fetch_unsynced_gear_usage(
    session_factory: Any, user_id: str
) -> list[UnsyncedGearUsage]:
    """Return a user's gear usage pairs that a push left unfinished.

    Drives the periodic sweep. A pair is selected when its checkout:

    - failed, unless the failure is terminal (``TERMINAL_ERROR_PREFIX``): an
      edit still retries those, but a sweep would only fail them again;
    - is pending past ``IN_FLIGHT_LOCK_SECONDS``, so its worker died;
    - succeeded with no check-in, once the usage period has ended, or at once
      when the journal no longer lists the item (it was removed while out);
    - succeeded and was checked in, but the restore of the asset's dates after
      that check-in failed and is kept for a retry.

    Only pairs a push was attempted for are selected — every processed event
    writes the checkout row before calling Snipe-IT — so journals written
    before Snipe-IT or the gear item was connected are not backfilled.

    Pairs come grouped by asset, oldest checkout first: an asset's earlier
    usage has to be checked back in before its later one can be checked out.
    """
    async with session_factory() as session:
        result = await session.execute(
            text(f"""
                SELECT j.id AS journal_id,
                       co.external_id AS checkout_external_id,
                       COALESCE(u.checkout_date, j.event_date_range_start)
                           AS checkout_date
                FROM sync_metadata co
                JOIN journals j ON j.id::text = co.internal_uuid
                LEFT JOIN (
                    journal_gear_usage_items u
                    JOIN sync_metadata asset
                        ON asset.integration_source = 'snipeit'
                        AND asset.internal_uuid = CAST(u.gear_item_id AS TEXT)
                )
                    ON u.journal_id = j.id
                    AND co.external_id
                        = 'snipeit_checkout:' || asset.external_id || ':' || j.id
                LEFT JOIN sync_metadata ci
                    ON {_CHECKIN_OF_CHECKOUT}
                    AND ci.sync_status = 'success'
                WHERE co.integration_source = 'snipeit_checkout'
                  AND j.user_id = :user_id
                  AND (
                      (co.sync_status = 'failed'
                       AND COALESCE(co.error_message, '') NOT LIKE :terminal)
                      OR (co.sync_status = 'pending'
                          AND co.updated_at
                              < now() - make_interval(secs => :in_flight))
                      OR (co.sync_status = 'success'
                          AND ci.id IS NULL
                          AND (u.gear_item_id IS NULL
                               OR COALESCE(u.checkin_date, j.event_date_range_end)
                                  < now()))
                      OR (co.sync_status = 'success'
                          AND ci.id IS NOT NULL
                          AND ci.reference_data::jsonb ? :pending_restore)
                  )
            """),
            {
                "user_id": user_id,
                "terminal": f"{TERMINAL_ERROR_PREFIX}%",
                "in_flight": IN_FLIGHT_LOCK_SECONDS,
                "pending_restore": _PENDING_ASSET_DATES,
            },
        )
        rows = result.fetchall()

    unsynced: list[UnsyncedGearUsage] = []
    for row in rows:
        asset_id = _checkout_asset_id(row.checkout_external_id)
        if asset_id is None:
            continue
        unsynced.append(
            UnsyncedGearUsage(
                journal_id=row.journal_id,
                asset_id=asset_id,
                checkout_at=row.checkout_date,
            )
        )
    unsynced.sort(
        key=lambda usage: (usage.asset_id, usage.checkout_at, usage.journal_id)
    )
    return unsynced
