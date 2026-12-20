"""Input assembler for daily summary generation.

Gathers day-scoped data from repositories and assembles it into
a DailySummaryInput suitable for prompt building.

**The current day's agenda is read through the domain's own agenda port**
rather than through a query of this module's own. The summary and the home
dashboard are two renderings of one day, and a second implementation of "the
user's event journals on this local day" is the way they start disagreeing
about it.

**The week's tasks come through the tasks domain's own listing**, on the same
reasoning: ``TaskReadService.read_models_for_upcoming_window`` is the query the
dashboard's tasks section consumes, exclusions and ordering included, and a
summary that re-derived "what is coming up" would eventually describe a week the
dashboard beneath it does not show.

**The week's important contact dates come through the contacts domain's own
read**, for the third time on the same reasoning:
``UpcomingImportantDatesService.upcoming_dates`` answers the dashboard's
upcoming-dates section and the ``list_upcoming_important_dates`` tool, and it
holds the recurrence rule — which stored ``(month, day)`` pairs can land in the
window, and the 29 February observed on the 28th. Re-deriving any of that here
would be a second copy of a rule with fifty-six unit tests, in a place none of
them could reach.

**A past day gets its own listing instead**, and only ever instead:
``read_models_due_on_day`` reports what was due that day — in its journals, or
on a list by date — and how each commitment stands **now**. The two are complementary rather than
alternatives to one query — the week's window excludes done, cancelled and
lapsed tasks, which are exactly the answers a past day is being asked for — and
their guards are exclusive, so no task can appear in two sections of one prompt.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from core_shared.models.contacts.entities import SummaryStatus
from core_shared.models.tasks import DEFAULT_UPCOMING_DAYS_AHEAD

from app.core.journal.services.agenda import agenda_for_day
from app.core.journal.services.daily_summary_models import (
    DailySummaryInput,
    DailySummaryJournalEntry,
)
from app.core.journal.services.journal_date_resolver import today_in
from app.core.settings.timezone_utils import DEFAULT_TIMEZONE, resolve_timezone

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

    from core_shared.models.tasks import TaskReadModel, UpcomingTasks

    from app.core.contacts.models.upcoming_dates import UpcomingContactDates
    from app.core.contacts.services.upcoming_important_dates_service import (
        UpcomingImportantDatesService,
    )
    from app.core.journal.models.agenda import AgendaEntry
    from app.core.journal.models.repositories import (
        AgendaRepository,
        JournalContactRelationshipRepository,
        JournalRepository,
        JournalSeriesRepository,
        MoodDataRepository,
    )
    from app.core.tasks.services.task_read_service import TaskReadService

    from .daily_summary_repository import JournalDailySummaryRepository

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """The wall clock, in one place so a test can count the readings.

    Named rather than inlined because "how many times did one assembly ask what
    time it is" is the question the answer below turns on, and a module-level
    function is what makes it assertable.
    """
    return datetime.now(UTC)


class DailySummaryInputAssembler:
    """Gathers journal data for a single day and assembles it for summary input."""

    def __init__(
        self,
        journal_repo: JournalRepository,
        mood_repo: MoodDataRepository,
        contact_relationship_repo: JournalContactRelationshipRepository,
        summary_repo: JournalDailySummaryRepository,
        series_repo: JournalSeriesRepository | None = None,
        agenda_repo: AgendaRepository | None = None,
        task_read_service: TaskReadService | None = None,
        upcoming_dates_service: UpcomingImportantDatesService | None = None,
    ) -> None:
        self._journal_repo = journal_repo
        self._mood_repo = mood_repo
        self._contact_relationship_repo = contact_relationship_repo
        self._summary_repo = summary_repo
        self._series_repo = series_repo
        self._agenda_repo = agenda_repo
        self._task_read_service = task_read_service
        self._upcoming_dates_service = upcoming_dates_service

    async def assemble(
        self,
        user_id: str,
        summary_date: date,
        timezone: str = DEFAULT_TIMEZONE,
        *,
        now: datetime | None = None,
    ) -> DailySummaryInput:
        """Assemble input data for a single day's summary.

        Fetches all journals for the given date, along with their types,
        contact relationships, and mood data. The day boundaries are computed
        in the user's ``timezone`` (then converted to UTC for the query) so the
        summary covers the user's local day rather than the UTC day.

        When ``summary_date`` is **today** in that timezone, the day's agenda,
        the week's tasks and the week's important contact dates are gathered
        too. None of the three is for any other day: forward-looking material
        belongs to the current day, and a past day should cost no extra read.

        **The clock is read once, here, and imposed on everything below it.**
        Left to default, each guard and each read would sample the wall clock,
        and an assembly crossing local midnight between two of them would gather
        a window for one day while the rest of the input describes another. One
        reading cannot disagree with itself. ``DailySummaryService`` already
        hands an instant down for the same reason; this closes the hole for
        every other caller.

        ``now`` exists only so the local-midnight boundary can be pinned in
        tests, as ``DailySummaryFreshnessChecker``'s injectable clock is —
        defaulted, so no caller has to hold a clock to ask for a summary.
        """
        moment = now if now is not None else _utc_now()

        # Build the day's bounds in the user's timezone, then convert to UTC
        # for the (UTC-stored) query.
        tz = resolve_timezone(timezone)
        start_date = (
            datetime(
                summary_date.year,
                summary_date.month,
                summary_date.day,
                tzinfo=tz,
            )
            .astimezone(UTC)
            .isoformat()
        )
        end_date = (
            datetime(
                summary_date.year,
                summary_date.month,
                summary_date.day,
                23,
                59,
                59,
                tzinfo=tz,
            )
            .astimezone(UTC)
            .isoformat()
        )

        # Fetch journals for the day
        journals = await self._journal_repo.get_all(
            user_id=user_id,
            start_date=start_date,
            end_date=end_date,
        )

        # Series membership per journal (one bulk lookup)
        series_names_by_journal: dict[int, list[str]] = {}
        journal_ids = [j.id for j in journals if j.id is not None]
        if self._series_repo is not None and journal_ids:
            series_names_by_journal = (
                await self._series_repo.get_series_names_for_journal_ids(
                    journal_ids, user_id
                )
            )

        # Assemble per-journal data
        entries: list[DailySummaryJournalEntry] = []
        all_contact_names: list[str] = []
        mood_values: list[int] = []
        event_count = 0

        for journal in journals:
            # Get types
            types: list[str] = []
            if hasattr(self._journal_repo, "get_types") and journal.id is not None:
                types = await self._journal_repo.get_types(journal.id)

            if "EVENT" in types:
                event_count += 1

            # Get contacts
            entry_contact_names: list[str] = []
            if journal.id is not None:
                rels = await self._contact_relationship_repo.get_by_journal(journal.id)
                for rel in rels:
                    name = getattr(rel, "contact_name", None)
                    if name:
                        entry_contact_names.append(name)
                        all_contact_names.append(name)

            # Get mood data
            mood_value: int | None = None
            energy_level: int | None = None
            if journal.id is not None:
                mood_data = await self._mood_repo.find_by_journal_id(journal.id)
                if mood_data:
                    mood_value = mood_data.mood_value
                    energy_level = mood_data.energy_level
                    if mood_value is not None:
                        mood_values.append(mood_value)

            entries.append(
                DailySummaryJournalEntry(
                    title=journal.title,
                    content=journal.content or "",
                    types=types,
                    contact_names=entry_contact_names,
                    mood_value=mood_value,
                    energy_level=energy_level,
                    series_names=(
                        series_names_by_journal.get(journal.id, [])
                        if journal.id is not None
                        else []
                    ),
                )
            )

        # Check for previous summary
        previous_summary: str | None = None
        existing = await self._summary_repo.find_by_user_and_date(user_id, summary_date)
        if existing and existing.status == SummaryStatus.GENERATED:
            previous_summary = existing.summary_text

        return DailySummaryInput(
            user_id=user_id,
            summary_date=summary_date,
            journals=entries,
            journal_count=len(journals),
            event_count=event_count,
            contact_names=all_contact_names,
            mood_values=mood_values,
            previous_summary=previous_summary,
            agenda=await self._agenda_for(user_id, summary_date, tz, moment),
            upcoming_tasks=await self._upcoming_tasks_for(
                user_id, summary_date, tz, moment
            ),
            upcoming_dates=await self._upcoming_dates_for(
                user_id, summary_date, tz, moment
            ),
            past_day_tasks=await self._past_day_tasks_for(
                user_id, summary_date, journal_ids, tz, moment
            ),
        )

    async def _agenda_for(
        self,
        user_id: str,
        summary_date: date,
        tz: ZoneInfo,
        now: datetime,
    ) -> list[AgendaEntry]:
        """The day's scheduled events, when the day is the user's today.

        Any other day reads nothing at all — not an empty window, no round trip
        — because the answer would be discarded: the prompt renders the agenda
        for the current day only.
        """
        if summary_date != today_in(tz, now):
            return []
        if self._agenda_repo is None:
            return []
        return list(await agenda_for_day(self._agenda_repo, user_id, summary_date, tz))

    async def _upcoming_tasks_for(
        self,
        user_id: str,
        summary_date: date,
        tz: ZoneInfo,
        now: datetime,
    ) -> UpcomingTasks | None:
        """The week's outstanding commitments, when the day is the user's today.

        The dashboard's listing, reused whole rather than re-queried. Its three
        exclusions come with it — done, cancelled and **lapsed** — so a task
        whose due journal has been cancelled is never handed to the model as
        something still outstanding, which is exactly what the phase asks for
        and what a second query would have had to re-derive.

        **List tasks included.** Today's briefing follows the Tasks card's
        rules, so it takes the card's answer whole: dated list tasks in the
        window, overdue ones for seven days (first, oldest first), and no
        undated backlog or archived list. **Less the tasks a list's journal
        surfaces:** the prompt words every task as due on a date, which a
        surfaced task is not, so they are left out until the briefing can
        mention a list.

        ``None`` for any other day, and distinct from an empty answer: a past
        day was never asked, while a today with nothing due is a fact about the
        user's week. The read is skipped rather than filtered afterwards,
        because the answer would be discarded and a past-day summary should cost
        no extra round trip.

        **Both halves of "which day is it" travel: the instant and the zone.**
        Left to itself the read service resolves the zone from ``user_settings``
        — which is right for a surface that asks nothing else, and wrong here,
        because this assembly has *already* read that row to decide the day it
        is summarising. Two reads in one request are two statements under READ
        COMMITTED, so a timezone changed between them yields a prompt labelled
        today in the old zone wrapped around a window and relative due dates
        built in the new one. The window is seconds wide rather than
        milliseconds, since a generation makes a model call. Handing the zone
        down makes the two agree structurally, which is the discipline
        ``_assemble`` already applies one level further in. *Raised by the pull
        request's automated review; the first cut argued the two reads could not
        disagree, and the reason it gave — same row, same request — was true of
        the row and false of the reads.*
        """
        if summary_date != today_in(tz, now):
            return None
        if self._task_read_service is None:
            return None
        upcoming = await self._task_read_service.read_models_for_upcoming_window(
            user_id,
            days_ahead=DEFAULT_UPCOMING_DAYS_AHEAD,
            now=now,
            timezone=tz,
        )
        return replace(
            upcoming,
            tasks=tuple(
                model for model in upcoming.tasks if model.surfacing_journal is None
            ),
        )

    async def _upcoming_dates_for(
        self,
        user_id: str,
        summary_date: date,
        tz: ZoneInfo,
        now: datetime,
    ) -> UpcomingContactDates | None:
        """Whose important dates are coming up, when the day is the user's today.

        The contacts domain's own read, reused whole rather than re-derived. Its
        recurrence rule comes with it — which stored ``(month, day)`` pairs can
        land in the window, the 29 February observed on the 28th, the derived
        count of years, and the ranking by date then contact importance — and
        none of that is written twice. The dashboard's section and the
        ``list_upcoming_important_dates`` tool are answered by the same call, so
        the summary cannot describe a different week from the card beside it.

        ``None`` for any other day, and distinct from an empty answer: a past day
        was never asked, while a today with nothing coming up is a fact about the
        user's week. The read is skipped rather than filtered afterwards, so a
        past-day summary costs no extra round trip.

        **Both halves of "which day is it" travel, and each buys something
        different.** ``today`` pins the day *and* stops the service resolving its
        own through ``JournalDateResolver`` — this assembly has already read
        ``user_settings`` to decide the day it is summarising, and a second read
        is a second statement under READ COMMITTED that can see a timezone change
        the first did not. ``now`` is the instant the contact-importance signals
        measure their thirty-day recency window back from, which ``today`` does
        not pin: supplying only one would leave half the answer sampling its own
        clock, the defect that read's own review found twice.

        There is no ``timezone`` argument to hand down, unlike the tasks
        listing's: ``today`` *is* the resolved answer, so there is nothing left
        for a zone to decide here.
        """
        if summary_date != today_in(tz, now):
            return None
        if self._upcoming_dates_service is None:
            return None
        return await self._upcoming_dates_service.upcoming_dates(
            user_id,
            days_ahead=DEFAULT_UPCOMING_DAYS_AHEAD,
            today=summary_date,
            now=now,
        )

    async def _past_day_tasks_for(
        self,
        user_id: str,
        summary_date: date,
        journal_ids: list[int],
        tz: ZoneInfo,
        now: datetime,
    ) -> list[TaskReadModel] | None:
        """What was due on this day and how it resolved, once the day has gone.

        The mirror of :meth:`_upcoming_tasks_for`, and its complement: this fires
        only for a day already behind the user's today, that one only for today
        itself, so the same task can never be listed in two sections of one
        prompt. A future day gets neither, having resolved nothing and being no
        part of the current day's week.

        **The day's own journals are the question, not a second window over the
        same dates.** They were selected above by *overlap*, so a multi-day
        journal running through the day is one of them; re-deriving the span
        inside the tasks read would answer for a quietly different set of
        journals than the one the prompt goes on to describe.

        **Nothing is reconstructed.** The listing reports each task's status as
        it stands now — ``field_history`` is never replayed — so a past day
        regenerated after a lapsed task was finally completed describes it as
        done. That consequence is the phase's, deliberate, and the honest answer
        to "what became of this": it is what the user sees on the journal.

        ``None`` for any other day, and distinct from an empty answer on the same
        terms the week's window keeps: ``None`` was never asked, while a past day
        with nothing due is a fact about that day. The read is reached even when
        the day holds no journals at all, because a list task can be due on the
        date alone, which leaves this guard purely about *which day it is*.

        Both halves of "which day is it" travel, as they do above and for the
        same reason: one instant and one already-resolved zone, so no two
        decisions in this assembly can disagree about the user's day.
        """
        if summary_date >= today_in(tz, now):
            return None
        if self._task_read_service is None:
            return None
        return await self._task_read_service.read_models_due_on_day(
            user_id,
            summary_date,
            journal_ids,
            now=now,
            timezone=tz,
        )
