"""Marking the days a change makes stale, and never generating one.

ITER18-005 Phase 7's invalidation: an event arrives, this decides which days it
makes stale, and those rows are moved to ``PENDING``. The next read of such a
day regenerates it — which is the whole of the phase's laziness requirement.
Four task ticks in a row cost one regeneration because four invalidations of one
day are four ``UPDATE``\\ s and no generations, and a summary is never
regenerated underneath a user because **nothing that could generate one is
injected here**.

It reads five things and writes one: the journal (for the days it occupies), the
task (for the due journal a payload does not name), the task's list (for the
journal that puts its undated tasks on today's briefing), the contact's dates (to
tell a birthday this week from one in November), and the user's timezone (because a
day is local, never UTC's). The day arithmetic itself lives in
:mod:`app.core.journal.services.daily_summary_invalidation_targets`, which is
pure.

**Every payload reaching this class is data, not a call.** It arrives as JSON
through a Redis stream, may have been published by an older deploy, and is
replayed on retry — so a missing key, an unparseable range or a journal that has
since been deleted is answered with "nothing to invalidate" and a log line,
never an exception. An exception here would leave the event unacknowledged and
retry it to the dead-letter table, which costs the invalidations that *were*
possible.
"""

from __future__ import annotations

import dataclasses
import datetime
from typing import TYPE_CHECKING, Any

import structlog
from core_shared.models.contacts.important_date_occurrence import resolve_occurrence
from core_shared.models.contacts.important_date_types import (
    DatePrecision,
    ImportantDateType,
)
from core_shared.models.date_window import DEFAULT_UPCOMING_DAYS_AHEAD, upcoming_window
from core_shared.models.tasks import TaskStatus

from app.core.journal.models.events import parse_event_date_range
from app.core.journal.services.daily_summary_invalidation_targets import (
    DaySpan,
    InvalidationTarget,
    day_span_of,
    reaches_todays_briefing,
    targets_for_journal,
    targets_for_list_task_due_date,
    targets_for_task_due_span,
)
from app.core.journal.services.journal_date_resolver import today_in
from app.core.journal.services.todays_briefing_reach import TodaysBriefingReach

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from zoneinfo import ZoneInfo

    from app.core.contacts.models.repositories import ContactRepository
    from app.core.journal.models.repositories import JournalRepository
    from app.core.journal.services.daily_summary_repository import (
        JournalDailySummaryRepository,
    )
    from app.core.journal.services.journal_date_resolver import JournalDateResolver
    from app.core.tasks.models.repositories import TaskListRepository, TaskRepository

logger = structlog.get_logger()


def _utc_now() -> datetime.datetime:
    """The clock, read **once** per event and handed down from there.

    Module-level so tests can pin it, and read once because an event that
    sampled it twice could build a window against one local day and judge the
    task's own day against the next — the defect ITER18-001 Phase 14 found and
    ITER18-004 Phase 11's review found twice more.
    """
    return datetime.datetime.now(tz=datetime.UTC)


#: Journal events whose subject is a journal that still exists, so its days can
#: be read from the row. ``JournalUpdated`` is here and does one thing more: it
#: may also carry the days the journal *left*.
#:
#: The type events are in the set although the handler this replaces ignored
#: them: ``event_count`` is derived from a journal's types, and removing the
#: EVENT type takes the journal off the day's agenda altogether.
JOURNAL_SPAN_EVENTS = frozenset(
    {
        "JournalCreated",
        "JournalUpdated",
        "JournalTypeAdded",
        "JournalTypeRemoved",
    }
)

#: The deleted journal's days come from the event, because the row is gone.
JOURNAL_DELETED_EVENT = "JournalDeleted"

#: Attaching or detaching a contact on a journal publishes only this, and the
#: summary's ``contact_count`` and contact names are gathered from exactly those
#: relationships. The journal travels on the payload; see the event's docstring.
JOURNAL_CONTACT_EVENT = "ContactSummaryRefreshRequested"

#: Task events whose subject still exists and whose **due** journal decides the
#: days. ``TaskJournalLinked``/``TaskJournalUnlinked`` are deliberately absent:
#: a task's intermediate journals are populated on the read model and never
#: rendered, so attaching one cannot change a prompt.
TASK_SPAN_EVENTS = frozenset(
    {
        "TaskCreated",
        "TaskUpdated",
        "TaskDueJournalRetargeted",
        "TaskJournalLinksRepointed",
        # A dated task joining a list is named by its list on its due day's
        # summary; the event names no journal, so the task is read.
        "TaskListMembershipChanged",
    }
)

#: A deleted task has no row and a deliberately minimal payload, so its day
#: cannot be resolved at all; see :meth:`_targets_for_deleted_task`.
TASK_DELETED_EVENT = "TaskDeleted"

#: A journal delete detaching a list task. Its row is gone by the time this
#: runs; see :meth:`_targets_for_detached_task`.
TASK_JOURNAL_LINKS_REMOVED_EVENT = "TaskJournalLinksRemoved"

#: A list's own fields changing. Only those in :data:`TASK_LIST_SUMMARY_FIELDS`
#: change a summary.
TASK_LIST_UPDATED_EVENT = "TaskListUpdated"

#: The ``TaskListUpdated`` keys that change what a summary says about the
#: list's **dated** tasks: a task line names its list, and an archived list's
#: tasks are on no summary.
TASK_LIST_DATED_TASK_FIELDS = frozenset({"name", "archived_at"})

#: The ``TaskListUpdated`` keys that change a summary at all. The association
#: joins the two above because it puts the list's undated tasks on today's
#: briefing. The icon is never rendered.
TASK_LIST_SUMMARY_FIELDS = TASK_LIST_DATED_TASK_FIELDS | {"associated_journal_id"}

#: Task events that can move a **list** task's due journal, and so take it off
#: its list's undated line or put it there. Their payload names the journals and
#: not the list, so the task is read for it.
LIST_TASK_DUE_JOURNAL_EVENTS = frozenset({"TaskUpdated", "TaskJournalLinksRepointed"})

#: Important-date events. ``ImportantDateAdded`` is a new date;
#: ``ImportantDateUpdated`` is a date edited in place — by the per-date endpoint,
#: or by a whole-contact save that matched it (#1524) — and carries the fields
#: it moved as ``{field: [old, new]}``, which is what lets the date as it *used
#: to* read be tested too.
IMPORTANT_DATE_ADDED_EVENT = "ImportantDateAdded"
IMPORTANT_DATE_UPDATED_EVENT = "ImportantDateUpdated"
IMPORTANT_DATE_DELETED_EVENT = "ImportantDateDeleted"

#: The fields an ``ImportantDateUpdated`` can report as moved.
_EDITABLE_DATE_FIELDS = (
    "date_type",
    "precision",
    "year",
    "month",
    "day",
    "custom_date_type_id",
)

#: A contact save that added or removed dates. This is the **only**
#: announcement that a whole-contact save removed one: the save publishes
#: nothing for the date that went, and ``ImportantDateDeleted`` is published
#: only by the per-date endpoint.
CONTACT_UPDATED_EVENT = "ContactUpdated"

#: Deleting a contact takes its important dates with it, by cascade, and
#: publishes only this — so a summary listing one of those dates would otherwise
#: go on naming a contact that no longer exists. Raised by review.
CONTACT_DELETED_EVENT = "ContactDeleted"

#: The ``changed_fields`` keys that mean a contact's dates are not what the
#: summary was generated from.
#:
#: ``important_dates`` is written only when a save added or removed a date, and
#: names the dates either side; only its presence is read. ``merged_from`` is a
#: contact merge, which re-points the absorbed
#: contact's date rows onto the survivor and deletes the absorbed row: the dates
#: survive but the **name** rendered beside them does not, and a date line
#: renders ``entry.contact.display_name``. Raised by review.
IMPORTANT_DATE_FIELDS = frozenset({"important_dates", "merged_from"})

#: Everything this service handles, in one place so a consumer's subscription
#: and a test's negatives can both be written against it rather than against a
#: list somebody has to remember to extend.
HANDLED_EVENT_TYPES = frozenset(
    JOURNAL_SPAN_EVENTS
    | TASK_SPAN_EVENTS
    | {
        JOURNAL_DELETED_EVENT,
        JOURNAL_CONTACT_EVENT,
        TASK_DELETED_EVENT,
        TASK_JOURNAL_LINKS_REMOVED_EVENT,
        TASK_LIST_UPDATED_EVENT,
        IMPORTANT_DATE_ADDED_EVENT,
        IMPORTANT_DATE_UPDATED_EVENT,
        IMPORTANT_DATE_DELETED_EVENT,
        CONTACT_UPDATED_EVENT,
        CONTACT_DELETED_EVENT,
    }
)


async def invalidate_days_of_journal(
    journal: Any,
    *,
    date_resolver: JournalDateResolver,
    summary_repo: JournalDailySummaryRepository,
) -> None:
    """Mark stale every day this journal occupies.

    The same rule :class:`DailySummaryInvalidationService` applies to a journal
    event, exposed for the write paths that **publish no event for it to
    consume**. The inbound Google sync has three: a calendar-info-only update, an
    attendee-only update and an upstream cancellation, each of which changes the
    day's agenda through raw SQL with nothing announced.

    Publishing ``JournalUpdated`` from those paths would have been tidier and is
    deliberately not done: the Google worker consumes that event to sync a
    journal *out*, so an inbound change would echo straight back upstream.
    """
    tz = await date_resolver.timezone_for(journal.user_id)
    span = day_span_of(journal.event_date_range, tz)
    await summary_repo.invalidate_for_range(
        journal.user_id, span.first_day, span.last_day
    )
    logger.info(
        "Marked daily summaries stale for a change that publishes no event",
        user_id=journal.user_id,
        first_day=span.first_day.isoformat(),
        last_day=span.last_day.isoformat(),
    )


def _readable_ids(values: Iterable[Any]) -> list[int]:
    """The ids among a payload's values, skipping what is absent or unreadable."""
    ids: list[int] = []
    for value in values:
        if value is None:
            continue
        try:
            ids.append(int(value))
        except TypeError, ValueError:
            logger.debug("Unreadable id on the event", value=value)
    return ids


class DailySummaryInvalidationService:
    """Turns a domain event into the days whose summaries are now stale.

    Deliberately without a generator, a prompt builder or a
    ``DailySummaryService``: the phase requires that an input change never costs
    an AI call, and a class that cannot make one satisfies that by construction
    rather than by discipline.
    """

    def __init__(
        self,
        journal_repo: JournalRepository,
        date_resolver: JournalDateResolver,
        summary_repo: JournalDailySummaryRepository,
        task_repo: TaskRepository,
        task_list_repo: TaskListRepository,
        contact_repo: ContactRepository,
    ) -> None:
        self.journal_repo = journal_repo
        self.date_resolver = date_resolver
        self.summary_repo = summary_repo
        self.task_repo = task_repo
        self.task_list_repo = task_list_repo
        self.briefing_reach = TodaysBriefingReach(journal_repo, task_list_repo)
        self.contact_repo = contact_repo

    async def invalidate_for_event(
        self, event_type: str, event_data: Mapping[str, Any]
    ) -> None:
        """Mark stale every day this event changes. A no-op for anything else.

        Args:
            event_type: The domain event's type
            event_data: Its payload, exactly as it came off the stream
        """
        if event_type in JOURNAL_SPAN_EVENTS:
            targets = await self._targets_for_journal_event(event_type, event_data)
        elif event_type == JOURNAL_DELETED_EVENT:
            targets = await self._targets_for_deleted_journal(event_data)
        elif event_type == JOURNAL_CONTACT_EVENT:
            targets = await self._targets_for_journal_contact_change(event_data)
        elif event_type in TASK_SPAN_EVENTS:
            targets = await self._targets_for_task_event(event_type, event_data)
        elif event_type == TASK_DELETED_EVENT:
            targets = await self._targets_for_deleted_task(event_data)
        elif event_type == TASK_JOURNAL_LINKS_REMOVED_EVENT:
            targets = await self._targets_for_detached_task(event_data)
        elif event_type == TASK_LIST_UPDATED_EVENT:
            targets = await self._targets_for_list_change(event_data)
        elif event_type in (
            IMPORTANT_DATE_ADDED_EVENT,
            IMPORTANT_DATE_UPDATED_EVENT,
            IMPORTANT_DATE_DELETED_EVENT,
            CONTACT_UPDATED_EVENT,
            CONTACT_DELETED_EVENT,
        ):
            targets = await self._targets_for_important_date_event(
                event_type, event_data
            )
        else:
            return

        await self._invalidate(targets)

    async def _invalidate(self, targets: frozenset[InvalidationTarget]) -> None:
        """One guarded statement per span; nothing is created and nothing generates."""
        for target in targets:
            await self.summary_repo.invalidate_for_range(
                target.user_id, target.span.first_day, target.span.last_day
            )
            logger.info(
                "Marked daily summaries stale",
                user_id=target.user_id,
                first_day=target.span.first_day.isoformat(),
                last_day=target.span.last_day.isoformat(),
            )

    async def _targets_for_journal_event(
        self, event_type: str, event_data: Mapping[str, Any]
    ) -> frozenset[InvalidationTarget]:
        """The journal's days now, plus the days it left when they moved.

        And **today**, when the journal holds a not-done task that is — or was,
        before a move — on today's briefing, which names the journal each task
        is due in: a rename, a cancellation or a move changes that line.
        """
        journal_id = event_data.get("journal_id")
        if journal_id is None:
            logger.debug("No journal_id on the event; nothing to invalidate")
            return frozenset()

        journal = await self.journal_repo.find_by_id(int(journal_id))
        if journal is None:
            # Deleted between the write and this consumer running. The deletion
            # event carries the days the journal held *at deletion*, so the only
            # thing lost is the span an update said it had **left** — a journal
            # moved to another day and then deleted before either event was
            # consumed. That day cannot be attributed here: ``JournalUpdated``
            # names no ``user_id`` (unlike ``JournalCreated`` and
            # ``JournalDeleted``), and the row that would have answered is gone.
            # Recorded as a limitation of ITER18-005 Phase 7 rather than closed,
            # because closing it means adding ``user_id`` to that payload across
            # its six publishers. Raised by review.
            logger.debug(
                "Journal no longer exists; its deletion event carries the days",
                journal_id=journal_id,
            )
            return frozenset()

        tz = await self.date_resolver.timezone_for(journal.user_id)
        spans = [day_span_of(journal.event_date_range, tz)]

        previous = self._previous_span(event_type, event_data, tz)
        if previous is not None:
            spans.append(previous)

        targets = targets_for_journal(journal.user_id, *spans)
        today = today_in(tz, _utc_now())
        if await self._holds_briefed_tasks(
            journal.user_id, int(journal_id), spans, today
        ):
            targets |= {InvalidationTarget.for_day(journal.user_id, today)}
        return targets

    async def _holds_briefed_tasks(
        self, user_id: str, journal_id: int, spans: list[DaySpan], today: datetime.date
    ) -> bool:
        """Whether a not-done task due in this journal is on today's briefing.

        The span rule first, so a journal no briefing can reach costs no read.
        """
        window = upcoming_window(today, DEFAULT_UPCOMING_DAYS_AHEAD)
        if not any(
            reaches_todays_briefing(span, today=today, window=window) for span in spans
        ):
            return False
        counts = await self.task_repo.count_not_done_tasks_by_due_journal(
            [journal_id], user_id
        )
        return counts.get(journal_id, 0) > 0

    @staticmethod
    def _previous_span(
        event_type: str, event_data: Mapping[str, Any], tz: Any
    ) -> DaySpan | None:
        """The days a journal occupied *before* an update moved it, if it did.

        ``JournalUpdated`` names only what actually changed, so the absence of
        an ``event_date_range`` pair is the statement that the journal did not
        move — no second span, and one statement rather than two.
        """
        if event_type != "JournalUpdated":
            return None
        changed_fields = event_data.get("changed_fields") or {}
        if not isinstance(changed_fields, dict):
            return None
        pair = changed_fields.get("event_date_range")
        if not isinstance(pair, list | tuple) or len(pair) != 2:
            return None
        previous = parse_event_date_range(pair[0])
        if previous is None:
            return None
        return day_span_of(previous, tz)

    async def _targets_for_deleted_journal(
        self, event_data: Mapping[str, Any]
    ) -> frozenset[InvalidationTarget]:
        """The days a deleted journal occupied, read from the event itself."""
        user_id = event_data.get("user_id")
        event_date_range = parse_event_date_range(event_data.get("event_date_range"))
        if not user_id or event_date_range is None:
            # Published before the range was carried, or by a caller that had no
            # journal loaded. The day keeps its counters until something else
            # changes on it; recorded as a limitation rather than guessed at.
            logger.debug(
                "Deleted journal event carries no days; nothing to invalidate",
                journal_id=event_data.get("journal_id"),
            )
            return frozenset()

        tz = await self.date_resolver.timezone_for(str(user_id))
        return targets_for_journal(str(user_id), day_span_of(event_date_range, tz))

    async def _targets_for_task_event(
        self, event_type: str, event_data: Mapping[str, Any]
    ) -> frozenset[InvalidationTarget]:
        """The days a task change makes stale, via its **due** journal or date.

        A retarget names two journals and yields two answers — the day that lost
        the task and the day that gained it, which is the criterion in its own
        words, and so does a list task's ``TaskUpdated`` that moved its due
        journal, carrying the same pair. Everything else names at most one, and
        any other ``TaskUpdated`` names none: it carries only what changed,
        never an anchor it kept, so the task is read for it.

        A task read is also what reveals a **list** task: one overdue in an
        ended journal stays on today's briefing for a week, and one with a due
        date is on it from a week overdue to the window's end — so ticking off
        an overdue chore refreshes today. The list matters for an undated task
        too: while its journal surfaces it, any change to one of its tasks may
        change the line today's briefing gives it, so today is marked.

        **Both sides of a change are answered.** A due-date edit's ``(old,
        new)`` pair marks the days of the date the task left as well as the one
        it gained, and a task that was on a list before a membership change is
        treated as a list task, so leaving one — and lapsing, where it had
        been overdue — refreshes the briefing that named it.
        """
        user_id = event_data.get("user_id")
        if not user_id:
            logger.debug("No user_id on the task event; nothing to invalidate")
            return frozenset()

        journal_ids = self._due_journal_ids(event_type, event_data)
        due_dates = self._due_date_pair(event_data)
        task_list_ids = self._task_list_ids(event_type, event_data)
        # Only a list task's plain edit moves its due journal in a
        # ``TaskUpdated``.
        on_a_list = bool(journal_ids) and event_type == "TaskUpdated"
        if not journal_ids or event_type in LIST_TASK_DUE_JOURNAL_EVENTS:
            task_id = event_data.get("task_id")
            if task_id is None:
                return frozenset()
            task = await self.task_repo.find_by_id(int(task_id), str(user_id))
            if task is None:
                # Deleted between the write and this consumer running: its
                # deletion event marks today, and the dates this event names
                # are still answered below.
                logger.debug("Task no longer exists", task_id=task_id)
            else:
                if task.task_list_id is not None:
                    task_list_ids.add(task.task_list_id)
                on_a_list = on_a_list or bool(task_list_ids)
                if not journal_ids and task.due_journal_id is not None:
                    journal_ids = [task.due_journal_id]
                if task.due_date is not None:
                    due_dates.add(task.due_date)

        now = _utc_now()
        tz = await self.date_resolver.timezone_for(str(user_id))
        today = today_in(tz, now)
        window = upcoming_window(today, DEFAULT_UPCOMING_DAYS_AHEAD)

        targets: set[InvalidationTarget] = set()
        for due_date in due_dates:
            targets |= targets_for_list_task_due_date(
                str(user_id), due_date, today=today, window=window
            )
        for journal_id in journal_ids:
            journal = await self.journal_repo.find_by_id(journal_id)
            if journal is None:
                # A merge's absorbed journal is deleted by the merge itself, so
                # this is expected rather than exceptional — and the day it was
                # on is covered by its own ``JournalDeleted``, which carries the
                # days it occupied. Those are not today, though, and nothing
                # left can say whether it had put the task on today's briefing.
                targets.add(InvalidationTarget.for_day(str(user_id), today))
                continue
            targets |= targets_for_task_due_span(
                str(user_id),
                day_span_of(journal.event_date_range, tz),
                today=today,
                window=window,
                stays_overdue=on_a_list,
            )
        if await self.briefing_reach.any_list_is_surfaced(
            str(user_id), task_list_ids, tz=tz, today=today
        ):
            targets.add(InvalidationTarget.for_day(str(user_id), today))
        return frozenset(targets)

    @staticmethod
    def _due_date_pair(event_data: Mapping[str, Any]) -> set[datetime.date]:
        """The due dates an edit moved between, from its ``(old, new)`` ISO pair.

        Either side may be ``None`` — a date set or cleared — and a payload
        with no pair names none. A side that does not read as a date is
        skipped and logged, so the other side is still answered.
        """
        changed_fields = event_data.get("changed_fields") or {}
        pair = (
            changed_fields.get("due_date") if isinstance(changed_fields, dict) else None
        )
        if not isinstance(pair, list | tuple):
            return set()
        days: set[datetime.date] = set()
        for value in pair:
            if value is None:
                continue
            try:
                days.add(datetime.date.fromisoformat(str(value)))
            except ValueError:
                logger.debug("Unreadable due date on the task event", due_date=value)
        return days

    @staticmethod
    def _task_list_ids(event_type: str, event_data: Mapping[str, Any]) -> set[int]:
        """The lists a payload names: a new task's, or both sides of a move."""
        if event_type == "TaskCreated":
            return set(_readable_ids([event_data.get("task_list_id")]))
        changed_fields = event_data.get("changed_fields") or {}
        pair = (
            changed_fields.get("task_list_id")
            if isinstance(changed_fields, dict)
            else None
        )
        if not isinstance(pair, list | tuple):
            return set()
        return set(_readable_ids(pair))

    @staticmethod
    def _due_journal_ids(event_type: str, event_data: Mapping[str, Any]) -> list[int]:
        """The due journals a payload names, which is none, one or two.

        ``TaskCreated`` carries the anchor outright. A retarget and a journal
        merge both carry an ``(old, new)`` pair under ``due_journal_id`` — and
        the merge's is conditional, because only some merges move the anchor, so
        its absence means the task's due journal did not change.
        """
        if event_type == "TaskCreated":
            return _readable_ids([event_data.get("due_journal_id")])

        changed_fields = event_data.get("changed_fields") or {}
        if not isinstance(changed_fields, dict):
            return []
        pair = changed_fields.get("due_journal_id")
        if not isinstance(pair, list | tuple):
            return []
        return _readable_ids(pair)

    async def _targets_for_detached_task(
        self, event_data: Mapping[str, Any]
    ) -> frozenset[InvalidationTarget]:
        """Today, when a journal delete took a list task's **due** anchor.

        The task goes undated and leaves today's briefing. The deleted journal's
        own days come from its ``JournalDeleted``; the row that would say
        whether the task was on the briefing is gone, so today is marked, as
        for a deleted task. A lost creating or intermediate link changes no
        prompt.
        """
        changed_fields = event_data.get("changed_fields") or {}
        user_id = event_data.get("user_id")
        if not user_id or not (
            isinstance(changed_fields, dict) and "due_journal_id" in changed_fields
        ):
            return frozenset()
        today = today_in(
            await self.date_resolver.timezone_for(str(user_id)), _utc_now()
        )
        return frozenset({InvalidationTarget.for_day(str(user_id), today)})

    async def _targets_for_list_change(
        self, event_data: Mapping[str, Any]
    ) -> frozenset[InvalidationTarget]:
        """The days a list's own change makes stale.

        Two answers: today, when the line the briefing gives its undated tasks
        may have changed, and the days of its dated tasks when it was archived,
        unarchived or renamed.
        """
        changed_fields = event_data.get("changed_fields") or {}
        user_id = event_data.get("user_id")
        task_list_id = event_data.get("task_list_id")
        if (
            not user_id
            or task_list_id is None
            or not isinstance(changed_fields, dict)
            or not TASK_LIST_SUMMARY_FIELDS & set(changed_fields)
        ):
            return frozenset()

        tz = await self.date_resolver.timezone_for(str(user_id))
        today = today_in(tz, _utc_now())
        targets: frozenset[InvalidationTarget] = frozenset()
        if await self._changed_its_briefing_line(
            str(user_id), int(task_list_id), changed_fields, tz=tz, today=today
        ):
            targets |= {InvalidationTarget.for_day(str(user_id), today)}
        if TASK_LIST_DATED_TASK_FIELDS & set(changed_fields):
            targets |= await self._targets_for_dated_tasks_on(
                str(user_id), int(task_list_id), tz=tz, today=today
            )
        return targets

    async def _changed_its_briefing_line(
        self,
        user_id: str,
        task_list_id: int,
        changed_fields: Mapping[str, Any],
        *,
        tz: ZoneInfo,
        today: datetime.date,
    ) -> bool:
        """Whether a list's change may alter its line on today's briefing.

        **What takes the line away is never tested against the journal's days**:
        an association removed, or an associated list archived. The event is read
        after the fact, when the journal may have moved out of the week or its
        tasks been ticked off, so neither could show the line was never there.
        What adds or rewords it is tested, because only the current state counts.
        """
        old_journal_id, new_journal_id = self._pair_in(
            changed_fields, "associated_journal_id"
        )
        if old_journal_id is not None:
            return True
        if await self.briefing_reach.any_journal_surfaces_lists(
            user_id, _readable_ids([new_journal_id]), tz=tz, today=today
        ):
            return True
        if not TASK_LIST_DATED_TASK_FIELDS & set(changed_fields):
            return False

        _, archived_at = self._pair_in(changed_fields, "archived_at")
        if archived_at is None:
            return await self.briefing_reach.any_list_is_surfaced(
                user_id, {task_list_id}, tz=tz, today=today
            )
        task_list = (
            await self.task_list_repo.find_by_ids([task_list_id], user_id)
        ).get(task_list_id)
        return task_list is None or task_list.associated_journal_id is not None

    @staticmethod
    def _pair_in(changed_fields: Mapping[str, Any], field: str) -> tuple[Any, Any]:
        """A field's ``(old, new)`` pair, or ``(None, None)`` when it has none."""
        pair = changed_fields.get(field)
        if not isinstance(pair, list | tuple) or len(pair) != 2:
            return None, None
        return pair[0], pair[1]

    async def _targets_for_dated_tasks_on(
        self, user_id: str, task_list_id: int, *, tz: ZoneInfo, today: datetime.date
    ) -> frozenset[InvalidationTarget]:
        """The days of every dated task on a list.

        Each task is answered as a list task's change is: today while it is
        open and on the briefing, and the past days it was due — by due date or
        due journal — whatever its status. The due journals are read in one
        batch.
        """
        tasks = await self.task_repo.find_dated_tasks_on_list(task_list_id, user_id)
        window = upcoming_window(today, DEFAULT_UPCOMING_DAYS_AHEAD)
        journal_ids = sorted(
            {task.due_journal_id for task in tasks if task.due_journal_id is not None}
        )
        spans = (
            {
                journal.id: day_span_of(journal.event_date_range, tz)
                for journal in await self.journal_repo.find_by_ids_for_user(
                    user_id, journal_ids
                )
            }
            if journal_ids
            else {}
        )

        targets: set[InvalidationTarget] = set()
        for task in tasks:
            not_done = task.status is TaskStatus.NOT_DONE
            if task.due_date is not None:
                targets |= targets_for_list_task_due_date(
                    user_id,
                    task.due_date,
                    today=today,
                    window=window,
                    not_done=not_done,
                )
            span = spans.get(task.due_journal_id)
            if span is not None:
                targets |= targets_for_task_due_span(
                    user_id,
                    span,
                    today=today,
                    window=window,
                    stays_overdue=True,
                    not_done=not_done,
                )
        return frozenset(targets)

    async def _targets_for_deleted_task(
        self, event_data: Mapping[str, Any]
    ) -> frozenset[InvalidationTarget]:
        """Today, and only today, because no day can be resolved.

        ``TaskDeleted``'s payload is deliberately minimal — that domain's
        standing decision, so a delete costs one statement and no read — and the
        row is gone, so its due journal is unknowable. Today is marked because a
        task the user has deleted still named in today's prose is the visible
        harm. **A past day that named it goes on doing so**, and that is
        recorded as a limitation of this phase rather than hidden here.
        """
        user_id = event_data.get("user_id")
        if not user_id:
            return frozenset()
        today = today_in(
            await self.date_resolver.timezone_for(str(user_id)), _utc_now()
        )
        return frozenset({InvalidationTarget.for_day(str(user_id), today)})

    async def _targets_for_important_date_event(
        self, event_type: str, event_data: Mapping[str, Any]
    ) -> frozenset[InvalidationTarget]:
        """The current day of the contact's owner, when the date makes it stale.

        **Whose day?** The owner's: every contact event names it, and only the
        owner's summary can mention their contact. An event that names no owner
        marks nothing - whose day it is cannot be guessed, and marking every
        user's would be a guess.

        **Which of them?** Only those whose week the date falls in, when there
        is a row left to ask - so adding a birthday six months away costs no AI
        call. An edit is tested as it now reads *and* as it used to read: a
        date moved out of the week leaves a stale line just as one moved in
        leaves a missing one. When the row is gone, or the old reading cannot be
        rebuilt - a deletion, or the aggregate row that is a whole-contact
        save's only announcement of one - there is nothing to test and today is
        marked unconditionally.
        """
        user_id = event_data.get("user_id")
        if not user_id:
            logger.warning(
                "Contact event names no owner; nothing to invalidate",
                event_type=event_type,
                contact_id=event_data.get("contact_id"),
            )
            return frozenset()
        if event_type == CONTACT_UPDATED_EVENT and not self._touched_important_dates(
            event_data
        ):
            return frozenset()

        # ``None`` means there is nothing to test against the window.
        readings: list[Any] | None = None
        if event_type in (IMPORTANT_DATE_ADDED_EVENT, IMPORTANT_DATE_UPDATED_EVENT):
            stored = await self._stored_date(event_data)
            if stored is not None:
                readings = [stored]
                if event_type == IMPORTANT_DATE_UPDATED_EVENT:
                    before = self._before_edit(stored, event_data)
                    readings = None if before is None else [stored, before]

        tz: ZoneInfo = await self.date_resolver.timezone_for(str(user_id))
        today = today_in(tz, _utc_now())
        window = upcoming_window(today, DEFAULT_UPCOMING_DAYS_AHEAD)
        if readings is not None and all(
            resolve_occurrence(
                reading, first_day=window.first_day, last_day=window.last_day
            )
            is None
            for reading in readings
        ):
            return frozenset()
        return frozenset({InvalidationTarget.for_day(str(user_id), today)})

    @staticmethod
    def _touched_important_dates(event_data: Mapping[str, Any]) -> bool:
        """Whether this contact save changed what the dates section would say.

        Two keys mean it did, and they are different events wearing one type.
        ``important_dates`` is a ``("count:2", "count:1")`` pair — strings, not
        numbers — written only when the count moved, so its presence *is* the
        question being asked. ``merged_from`` is a contact merge: the absorbed
        contact's date rows are re-pointed onto the survivor and the absorbed
        row is deleted, so the dates live on under a **different name** — and a
        date line renders the contact's display name, so a summary generated
        before the merge goes on naming somebody who no longer exists.

        A contact whose name merely changed publishes neither key, and that
        stays a recorded limitation rather than an invalidation.
        """
        changed_fields = event_data.get("changed_fields") or {}
        if not isinstance(changed_fields, dict):
            return False
        return bool(IMPORTANT_DATE_FIELDS & set(changed_fields))

    @staticmethod
    def _before_edit(stored: Any, event_data: Mapping[str, Any]) -> Any:
        """The date as it read before this edit, or ``None`` if unknowable.

        The stored row with the edit's old values put back. Rebuilt through the
        dataclass, so its own validation decides whether those values ever made
        a date; a payload that does not is treated as having no before-image.
        """
        changed_fields = event_data.get("changed_fields")
        if not isinstance(changed_fields, dict):
            return None

        old: dict[str, Any] = {}
        for name in _EDITABLE_DATE_FIELDS:
            change = changed_fields.get(name)
            if isinstance(change, (list, tuple)) and len(change) == 2:
                old[name] = change[0]
        try:
            if "date_type" in old:
                old["date_type"] = ImportantDateType(old["date_type"])
            if "precision" in old:
                old["precision"] = DatePrecision(old["precision"])
            return dataclasses.replace(stored, **old)
        except TypeError, ValueError:
            return None

    async def _stored_date(self, event_data: Mapping[str, Any]) -> Any:
        """The row this event is about, or ``None`` when it cannot be read.

        Read through the contact's dates rather than by id alone because that is
        the port this domain has; the list is a handful of rows. ``None`` — a
        missing id, a contact since deleted, a date since removed — falls
        through to marking today, which is the safe answer when the window
        cannot be tested.
        """
        contact_id = event_data.get("contact_id")
        date_id = event_data.get("date_id")
        if contact_id is None or date_id is None:
            return None
        dates: Iterable[Any] = await self.contact_repo.get_important_dates(
            int(contact_id)
        )
        return next((row for row in dates if row.id == int(date_id)), None)

    async def _targets_for_journal_contact_change(
        self, event_data: Mapping[str, Any]
    ) -> frozenset[InvalidationTarget]:
        """A day's people changed, so its counters and its agenda did."""
        if event_data.get("journal_id") is None:
            # A contact edit or a manual refresh: no journal, no day.
            return frozenset()
        return await self._targets_for_journal_event(
            "ContactSummaryRefreshRequested", event_data
        )
