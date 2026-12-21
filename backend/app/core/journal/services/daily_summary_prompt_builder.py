"""Prompt builder for daily journal summaries.

Constructs a structured prompt for the AI model, grounded in the day's
actual journal content and metadata.

**Forward-looking material is rendered for the current day only.** A summary of
last Tuesday describes last Tuesday, not what was scheduled after it, so the
agenda and task sections are emitted only when the day being summarised is
today in the user's timezone — the same judgement the assembler makes before
reading either. Two guards for one rule is deliberate: the assembler's saves a
query, this one is what the rule can be asserted at without a database.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core_shared.models.contacts.important_date_types import ImportantDateType
from core_shared.models.tasks import LapseReason, TaskStatus, upcoming_task_day

from app.core.journal.services.briefing_entries import (
    BriefingEntry,
    SurfacedList,
    briefing_entries,
)
from app.core.settings.timezone_utils import (
    DEFAULT_TIMEZONE,
    format_datetime,
    now_in_tz,
    resolve_timezone,
    to_user_tz,
)

if TYPE_CHECKING:
    from datetime import date, datetime, time

    from core_shared.models.tasks import TaskReadModel

    from app.core.contacts.models.upcoming_dates import UpcomingContactDate
    from app.core.journal.models.agenda import AgendaEntry
    from app.core.journal.services.daily_summary_models import DailySummaryInput

# Truncate content beyond this length to keep prompts bounded
MAX_CONTENT_LENGTH = 500

# And the same bound on a task's text, which needs one for the same reason.
#
# **Two columns reach this prompt unbounded, and these are they.** Every other
# string interpolated below comes from a bounded ``VARCHAR`` — a journal title
# is 500, a contact name 100, a location 500 — so it cannot be the thing that
# blows a request. ``journals.content`` is ``TEXT``, which is why
# ``MAX_CONTENT_LENGTH`` has always existed; ``tasks.text`` is ``TEXT`` too, and
# migration 0105 calls it "deliberately unbounded". One arbitrarily large task
# would otherwise push the whole request past the model's limit and fail the
# day's summary outright — a per-day outage caused by a single row. Raised by
# the pull request's automated review.
MAX_TASK_TEXT_LENGTH = 500

# Caps on the agenda material one prompt may carry. Adding the agenda, and later
# the week's tasks and contact dates, grows a prompt that used to hold journals
# alone, so each input group is bounded rather than left to a busy day. Neither
# cap truncates silently: what is left out is counted in the prompt, because a
# model told "and 6 more" can say the day was full, while one handed a quietly
# shortened list will describe it as complete.
MAX_AGENDA_ENTRIES = 20
MAX_AGENDA_PARTICIPANTS = 10

# The week's tasks get the same treatment and the same numbers, deliberately:
# two groups of one-line commitments budgeted differently would need a reason,
# and there is none. What bounds the group underneath is the seven-day window
# itself; these bound the pathological week within it.
MAX_TASK_ENTRIES = 20
MAX_TASK_CONTACTS = 10

# How many of a surfaced list's tasks its one line names, the rest being
# counted: as many as its row on the dashboard's Tasks card expands to.
MAX_SURFACED_LIST_TASKS = 5

# The week's contact dates, budgeted against the same number for the same
# reason: a fourth group of one-line items, and a different cap would need an
# argument there is not one for. What bounds the group underneath is the
# seven-day window itself.
#
# **There is deliberately no ``MAX_DATE_TEXT_LENGTH``, and the check is not
# "it is a VARCHAR".** Two strings reach this section: the custom type's name,
# which is ``custom_date_types.name``, a ``VARCHAR(100)`` (migration 0044); and
# the contact's display name, which is **not a column at all** —
# ``Contact.get_display_name`` returns the nickname or joins first, middle and
# last, each ``String(100)``. Composed, it is bounded at roughly three hundred
# characters, which is all that matters: unlike ``tasks.text`` and
# ``journals.content``, no single row here can push a request past the model's
# limit. Do not "fix" this by trusting a column type that is not the source.
MAX_DATE_ENTRIES = 20

# What each kind of important date is called when the prompt names it.
#
# The full words rather than the contact editor's ``Marriage Ann.`` / ``Work
# Ann.``, which are abbreviated to fit a 140px select trigger: a prompt has no
# width limit, and an abbreviation the model has to expand is a worse input than
# the phrase it stands for. ``CUSTOM`` is absent because a custom date has no
# label of ours — the user named it, and the user is the only authority on what
# one means.
_DATE_TYPE_LABELS: dict[ImportantDateType, str] = {
    ImportantDateType.BIRTHDAY: "Birthday",
    ImportantDateType.MARRIAGE_ANNIVERSARY: "Marriage anniversary",
    ImportantDateType.WORK_ANNIVERSARY: "Work anniversary",
    ImportantDateType.FIRST_MET: "First met",
}


def _capped(value: str, cap: int) -> str:
    """``value`` at most ``cap`` characters, with an ellipsis when it was cut.

    Used for the two values in this prompt that come from unbounded ``TEXT``
    columns — a journal's content and a task's text. The ellipsis is the point:
    a model that can see the value was cut will not treat a sentence that stops
    mid-word as the whole commitment, which is the same honesty the counted
    remainders give the capped *lists*.
    """
    return value if len(value) <= cap else value[:cap] + "..."


def _overflow_note(omitted: int, *, subject: str, cap: int) -> str:
    """``(3 further tasks due on this day are not listed; …)`` — or nothing.

    The counted remainder every capped **list** in this prompt ends with. A
    model told "and 6 more" can say the day was full; one handed a quietly
    shortened list will describe it as complete.

    **Shared only once a third caller appeared.** The upcoming-tasks phase left
    this duplicated between the agenda and the week's tasks on the grounds that
    parameterising the noun *and* the phrase would produce a template neither
    caller could read. The past-day resolutions made it a third copy, and with
    only ``subject`` varying — *events on this day*, *tasks or lists in this window*,
    *tasks due on this day* — each call site still reads as its own sentence.
    The agenda's wording moved from "the agenda above" to "the list above" with
    that extraction; nothing asserted the old phrase.

    Returning ``""`` for nothing omitted keeps the caller's decision at the
    caller, the way :func:`_with_people` returns ``None``.
    """
    if not omitted:
        return ""
    return (
        f"({omitted} further {subject} are not listed; "
        f"the list above is capped at {cap}.)"
    )


def _with_people(names: list[str], cap: int) -> str | None:
    """``with A, B and 2 more`` — or nothing at all when there is nobody.

    Shared by the agenda's participants and a task's contacts because it is one
    concept, not two that happen to look alike: name the people, cap the list,
    and **count** what was left out rather than trimming it silently. A model
    told "and 2 more" can say a meeting was crowded; one handed a quietly
    shortened list will describe it as complete.

    Returning ``None`` rather than an empty string keeps the caller's decision
    ("is there a clause to append?") at the caller, where the rest of the line
    is being assembled.
    """
    if not names:
        return None

    shown = names[:cap]
    omitted = len(names) - len(shown)
    clause = f"with {', '.join(shown)}"
    if omitted:
        clause += f" and {omitted} more"
    return clause


class DailySummaryPromptBuilder:
    """Builds structured prompts for daily summary generation."""

    def build(
        self,
        summary_input: DailySummaryInput,
        now: datetime | None = None,
        timezone: str = DEFAULT_TIMEZONE,
    ) -> str:
        """Build a complete prompt from the assembled day input.

        All times/dates are rendered in ``timezone`` (the user's preferred
        timezone) with explicit timezone labels so the model never assumes UTC.

        Sections:
        1. System instructions
        2. Day overview (date, counts)
        3. Today's agenda (current day only)
        4. Tasks due in the week ahead (current day only)
        5. Important contact dates coming up (current day only)
        6. How this day's tasks resolved (past day only)
        7. Journal entries (title, content, types, contacts, mood)
        8. Previous summary (for incremental update)
        9. Output format specification
        """
        sections: list[str] = []

        # 1. System instructions — current time in the user's timezone
        now_local = now_in_tz(timezone, now)

        sections.append(self._build_system_instructions(now_local, timezone))

        # 2. Day overview (temporal context is relative to the user's local date)
        temporal_context = self._temporal_context(
            summary_input.summary_date, now_local.date()
        )
        sections.append(self._build_day_overview(summary_input, temporal_context))

        # 3. Today's agenda — nothing at all for any other day
        agenda_section = self._build_agenda(summary_input, temporal_context, timezone)
        if agenda_section:
            sections.append(agenda_section)

        # 4. The week's commitments — nothing at all for any other day
        tasks_section = self._build_upcoming_tasks(summary_input, temporal_context)
        if tasks_section:
            sections.append(tasks_section)

        # 5. Whose dates are coming up — nothing at all for any other day
        dates_section = self._build_upcoming_dates(summary_input, temporal_context)
        if dates_section:
            sections.append(dates_section)

        # 6. How this day's commitments resolved — a past day's, and only a
        #    past day's. Mutually exclusive with the sections above, so the
        #    forward-looking material and this occupy one slot in the prompt
        #    rather than competing for it.
        resolutions_section = self._build_past_day_tasks(
            summary_input, temporal_context
        )
        if resolutions_section:
            sections.append(resolutions_section)

        # 7. Journal entries
        entries_section = self._build_journal_entries(summary_input)
        if entries_section:
            sections.append(entries_section)

        # 8. Previous summary
        if summary_input.previous_summary:
            sections.append(
                self._build_previous_summary(summary_input.previous_summary)
            )

        # 9. Output format
        sections.append(self._build_output_format())

        return "\n\n".join(sections)

    def _build_system_instructions(self, now: datetime, timezone: str) -> str:
        current_time = format_datetime(now, timezone)
        return (
            "You are summarising a user's day based on their journal entries.\n"
            f"Current System Time: {current_time}\n"
            "Times and dates are shown in the user's local timezone unless a "
            "different timezone is named beside them.\n"
            "Use this time context to differentiate between past events, today's events, and upcoming future events.\n"
            "Before writing the summary, use the available tools to gather context:\n"
            "- Use get_contact_journals to review recent meetings and interactions with each contact involved in the day's entries.\n"
            "- Use search_journals, get_contact, or global_search for any other context you need.\n"
            "Look for open follow-ups, commitments, or upcoming events the user should remember or action today.\n"
            "Keep the summary short.\n"
            "Be practical and descriptive rather than speculative.\n"
            # Widened rather than joined by a second sentence: two grounding
            # rules naming different sources is a contradiction the model is
            # free to resolve by discarding whichever group is newest.
            "Do not invent information not present in the journals, the agenda, "
            "the tasks, the upcoming contact dates or the tool results you were "
            "given.\n"
            "Do not invent commitments the user did not make.\n"
            "Do not rewrite the journal record — just summarise.\n"
            "Do not restate the day's agenda, journals, tasks, upcoming dates or "
            "other listed material item by item — the user can already see those "
            "lists.\n"
            "Your value is in connecting them: what one implies for another, what "
            "needs preparing, what is likely to clash.\n"
            "If mood data is present, mention the general mood direction."
        )

    @staticmethod
    def _temporal_context(summary_date: date, today: date) -> str:
        """Where ``summary_date`` sits relative to the user's local today.

        Extracted from the overview because it is now two questions' answer: how
        to label the day, *and* whether forward-looking material belongs in the
        prompt at all.
        """
        if summary_date < today:
            return "Past"
        if summary_date == today:
            return "Today"
        return "Future"

    def _build_day_overview(
        self, summary_input: DailySummaryInput, temporal_context: str
    ) -> str:
        date_str = summary_input.summary_date.isoformat()

        lines = [
            f"## Day Overview: {date_str} ({temporal_context})",
            f"- Journal count: {summary_input.journal_count}",
            f"- Event count: {summary_input.event_count}",
        ]
        if summary_input.contact_names:
            contacts_str = ", ".join(sorted(set(summary_input.contact_names)))
            lines.append(f"- Contacts involved: {contacts_str}")
        if summary_input.mood_values:
            avg = sum(summary_input.mood_values) / len(summary_input.mood_values)
            lines.append(f"- Average mood: {avg:.1f}")
        return "\n".join(lines)

    def _build_agenda(
        self,
        summary_input: DailySummaryInput,
        temporal_context: str,
        timezone: str,
    ) -> str:
        """The day's scheduled events, for the current day and no other.

        An empty agenda contributes nothing rather than an empty heading: a
        heading with no rows under it reads to a model as a section it should
        account for, and a quiet day is not a fact worth a heading of its own.
        """
        if temporal_context != "Today" or not summary_input.agenda:
            return ""

        shown = summary_input.agenda[:MAX_AGENDA_ENTRIES]
        omitted = len(summary_input.agenda) - len(shown)

        lines = [
            "## Today's Agenda",
            "The events scheduled on this day, in the order the user sees them.",
            "Every time below is the user's own local time, so they can be "
            "compared with each other directly. Where an event belongs to a "
            "different timezone, its own local time and zone follow in brackets.",
            "Entries marked [CANCELLED] did not go ahead — never describe one as "
            "something the user is doing.",
        ]
        lines.extend(
            self._agenda_line(entry, timezone, summary_input.summary_date)
            for entry in shown
        )
        note = _overflow_note(
            omitted, subject="events on this day", cap=MAX_AGENDA_ENTRIES
        )
        if note:
            lines.append(note)
        return "\n".join(lines)

    @classmethod
    def _agenda_line(cls, entry: AgendaEntry, timezone: str, day: date) -> str:
        """One agenda entry as a single line.

        **The time comes from the clock columns, never from the instant.** An
        entry's ``starts_at`` is stored in whatever zone wrote it, so rendering a
        clock time from it would assert an hour in a zone the row does not
        record — the defect the agenda's own read exists to avoid. A timed event
        with no clock columns therefore gets no time rather than a wrong one.

        **And those clock times are the *event's*, not the reader's.** Migration
        0045 derives them ``AT TIME ZONE jci.timezone``, so a 09:00 New York
        meeting stores ``09:00`` however far from New York the user is; a null
        zone means UTC.

        Naming the zone beside such a time is **not enough on its own**, because
        the entry is on this agenda by *instant* overlap and its own local date
        may be the day before or after: 23:00 on a New York Monday is on a
        Sydney user's Tuesday, and "23:00 (America/New_York)" under a Tuesday
        heading reads as a late-night Tuesday event when it is really 15:00
        Tuesday afternoon. So an entry in another zone leads with the **user's**
        clock time — derived from the stored instant, which is arithmetic rather
        than invention — and carries the event's own time and zone behind it.
        Every time on the agenda is then directly comparable with every other,
        which is what the model needs to notice a clash.
        """
        parts: list[str] = []
        if entry.is_cancelled:
            parts.append("[CANCELLED]")

        # Only a rendered time can be misread, so the zone travels with the time
        # or not at all: an all-day entry happens on a date and has no clock
        # value for a zone to qualify.
        zone = entry.timezone or DEFAULT_TIMEZONE
        elsewhere = zone != timezone

        if entry.is_all_day:
            parts.append("All day:")
        elif entry.start_time is not None:
            reader = resolve_timezone(timezone)
            local = cls._reader_span(
                to_user_tz(entry.starts_at, reader),
                to_user_tz(entry.ends_at, reader),
                day,
            )
            if elsewhere:
                parts.append(f"{local} ({cls._event_local_time(entry)} {zone}):")
            else:
                parts.append(f"{local}:")

        parts.append(entry.title)
        if entry.location:
            parts.append(f"(at {entry.location})")

        people = _with_people(
            [person.name for person in entry.participants], MAX_AGENDA_PARTICIPANTS
        )
        if people:
            parts.append(people)

        return f"- {' '.join(parts)}"

    @staticmethod
    def _span(start: datetime | time, end: datetime | time | None) -> str:
        """``HH:MM-HH:MM``, or just the start when there is no end."""
        return f"{start:%H:%M}-{end:%H:%M}" if end is not None else f"{start:%H:%M}"

    @staticmethod
    def _reader_span(start: datetime, end: datetime, day: date) -> str:
        """The entry's span in the reader's zone, dated when it leaves ``day``.

        **A timed entry can begin before this day and end after it.** The agenda
        matches timed events by overlap precisely so that a multi-day trip
        appears on the days in the middle of it, and for those the two clock
        values belong to different dates: a Monday-to-Wednesday event shows
        ``09:00`` and ``17:00`` that are two days apart. Rendered as
        ``09:00-17:00`` on the Tuesday it reads as an ordinary Tuesday
        appointment, and as ``09:00-09:00`` — the common case, where a trip
        starts and ends at the same hour — it reads as an event of no duration
        at all. Both invite the model to reason about a clash that does not
        exist and to miss the one that does.

        So the dates are shown whenever either end falls outside ``day``, and
        omitted when neither does, which is the ordinary case and the one that
        should stay terse.
        """
        if start.date() == day and end.date() == day:
            return f"{start:%H:%M}-{end:%H:%M}"
        return f"{start:%d %b %H:%M} - {end:%d %b %H:%M}"

    @classmethod
    def _event_local_time(cls, entry: AgendaEntry) -> str:
        """The entry's clock columns — its own local time, whatever zone that is."""
        return cls._span(entry.start_time, entry.end_time) if entry.start_time else ""

    @classmethod
    def _build_upcoming_tasks(
        cls, summary_input: DailySummaryInput, temporal_context: str
    ) -> str:
        """The commitments due in the week ahead, for the current day and no other.

        The second of the two guards on the same rule, the first being the
        assembler's — which does not read the listing at all unless the day is
        the user's today. Each resolves the local date through the same pair
        underneath, so the two cannot disagree, and having the rendering half
        here is what makes "a past-day prompt carries no forward-looking
        material" assertable without a database.

        **What is absent is stated, because silence would mislead.** The listing
        has already dropped done, cancelled and lapsed tasks, so a model handed
        the survivors alone would reasonably read them as everything the user
        has on. Saying so also stops it describing a quiet week as an idle one.

        An empty week contributes nothing rather than an empty heading, the
        stance :meth:`_build_agenda` already takes and for the same reason.

        The overflow sentence below deliberately stays a copy of the agenda's
        rather than being lifted alongside :func:`_with_people`. That helper is
        one concept in two places; this is two sentences that share a shape —
        what is left out of an agenda is *events on this day*, and what is left
        out here is *tasks or lists in this window*. Parameterising the noun and the
        phrase would leave a template neither caller could read.
        """
        upcoming = summary_input.upcoming_tasks
        if temporal_context != "Today" or upcoming is None or not upcoming.tasks:
            return ""

        entries = briefing_entries(upcoming.tasks)
        shown = entries[:MAX_TASK_ENTRIES]
        omitted = len(entries) - len(shown)

        lines = [
            "## Tasks Due Soon",
            "The user's outstanding commitments: overdue tasks first, oldest "
            "first, then those due between today and "
            f"{upcoming.window.last_day:%d %b} — the next "
            f"{upcoming.window.days_ahead} days — soonest first.",
            "An overdue task is on one of the user's lists and still open on its "
            "list; it has not been dropped.",
            "Tasks already done, cancelled or lapsed, undated tasks on any other "
            "list and tasks on archived lists are deliberately absent, so every "
            "line below is still outstanding.",
        ]
        if any(isinstance(entry, SurfacedList) for entry in shown):
            lines.append(
                "A line that starts with a list is one the user keeps for the "
                "journal it names, such as a packing list for a trip. The date is "
                "the journal's; the tasks have none, so never describe them as due "
                "or overdue."
            )
        lines.extend(
            cls._entry_line(entry, upcoming.window.first_day) for entry in shown
        )
        note = _overflow_note(
            omitted,
            subject="tasks or lists in this window",
            cap=MAX_TASK_ENTRIES,
        )
        if note:
            lines.append(note)
        return "\n".join(lines)

    @classmethod
    def _entry_line(cls, entry: BriefingEntry, today: date) -> str:
        if isinstance(entry, SurfacedList):
            return cls._surfaced_list_line(entry, today)
        return cls._task_line(entry, today)

    @classmethod
    def _surfaced_list_line(cls, entry: SurfacedList, today: date) -> str:
        """A list kept for a journal this week, as a single line.

        Dated as its row on the dashboard is: the journal's first day, or today
        while it is under way.
        """
        day = upcoming_task_day(entry.tasks[0], today)
        count = len(entry.tasks)
        tasks = (
            "1 open task with no date of its own"
            if count == 1
            else f"{count} open tasks with no date of their own"
        )
        named = [
            _capped(model.task.text, MAX_TASK_TEXT_LENGTH)
            for model in entry.tasks[:MAX_SURFACED_LIST_TASKS]
        ]
        if count > len(named):
            named.append(f"and {count - len(named)} more")
        return (
            f'- List "{entry.name}" for "{entry.journal.title}" '
            f"({day:%d %b}, {cls._relative_day(day, today)}), {tasks}: "
            f"{'; '.join(named)}"
        )

    @classmethod
    def _task_line(cls, model: TaskReadModel, today: date) -> str:
        """One commitment as a single line.

        **No timezone is named and none is needed.** ``TaskJournalRef.date`` is
        a date the read service already resolved in the acting user's zone, so
        unlike an agenda entry — whose clock columns are the *event's* local
        time — there is no second zone here for a reader to be misled by. Do not
        "fix" this by qualifying it.

        The relative label is not decoration: the model is being asked to notice
        what needs preparing, and a bare ``30 Apr`` makes it do date arithmetic
        against a system time several sections earlier to find out whether that
        is urgent.

        **The day is the one the dashboard's chip shows**
        (:func:`~core_shared.models.tasks.upcoming_task_day`): the due date or
        the due journal's first day, today for a task in a journal under way,
        and its own past day for an overdue task. An overdue task says "now
        overdue" rather than "overdue since", because it became overdue only
        once that day — or its journal's last day — had ended.

        A task is placed by its list when it is on one and by the journal it is
        due in when it has one; a list task may have either, both or (on this
        surface, never) neither.

        **The text is capped**, unlike the journal title beside it. ``tasks.text``
        is the only unbounded column this line reads — see
        :data:`MAX_TASK_TEXT_LENGTH` — and capping the *number* of tasks does
        nothing about the size of one.
        """
        due_day = upcoming_task_day(model, today)
        when = f"Due {due_day:%d %b} ({cls._relative_day(due_day, today)})"
        parts = [
            f"{when}, now overdue:" if model.overdue else f"{when}:",
            _capped(model.task.text, MAX_TASK_TEXT_LENGTH),
            *cls._placement(model),
        ]
        return f"- {' '.join(parts)}"

    @staticmethod
    def _placement(model: TaskReadModel) -> list[str]:
        """Where a task lives and who it involves, shared by both task lines.

        Its list when it is on one, the journal it is due in when it has one —
        a list task may have either or both — then its people.
        """
        parts: list[str] = []
        if model.task_list is not None:
            parts.append(f'(on list "{model.task_list.name}")')
        if model.due_journal is not None:
            parts.append(f'(in "{model.due_journal.title}")')
        people = _with_people(
            [contact.display_name for contact in model.contacts], MAX_TASK_CONTACTS
        )
        if people:
            parts.append(people)
        return parts

    @classmethod
    def _build_upcoming_dates(
        cls, summary_input: DailySummaryInput, temporal_context: str
    ) -> str:
        """Whose important dates are coming up, on the current day and no other.

        The third of the day's forward-looking groups, and the one the
        specification names last: *"important contact dates falling in the next
        seven days"*, over the same window the tasks section covers. The read is
        the contacts domain's own — the dashboard's section and
        ``list_upcoming_important_dates`` are answered by it too — so the
        recurrence rule, the leap-day substitution and the ranking all arrive
        with the answer and none of them is re-derived here.

        **Two guards for one rule, as the three sections above.** The assembler
        skips the read entirely unless the day is the user's today; this decides
        the rendering. Each resolves the local date through the same pair
        underneath, so the two cannot disagree, and having the rendering half
        here is what makes "a past-day prompt carries no forward-looking
        material" assertable without a database.

        **The section says outright that these are not appointments**, because
        the model is reading them a few lines below the day's agenda and would
        otherwise describe a birthday as something on the calendar. A recurring
        date is notice that a day is significant, not a commitment anybody made.

        An empty week contributes nothing rather than an empty heading, the
        stance the other three sections already take.
        """
        upcoming = summary_input.upcoming_dates
        if temporal_context != "Today" or upcoming is None or not upcoming.dates:
            return ""

        shown = upcoming.dates[:MAX_DATE_ENTRIES]
        omitted = len(upcoming.dates) - len(shown)

        lines = [
            "## Important Dates Coming Up",
            "Important dates in the user's contacts, soonest first, falling "
            f"between today and {upcoming.window.last_day:%d %b} — the next "
            f"{upcoming.window.days_ahead} days.",
            "These are recurring dates, not appointments: nobody has scheduled "
            "anything for them.",
        ]
        lines.extend(
            cls._date_line(entry, upcoming.window.first_day) for entry in shown
        )
        note = _overflow_note(
            omitted, subject="contact dates in this window", cap=MAX_DATE_ENTRIES
        )
        if note:
            lines.append(note)
        return "\n".join(lines)

    @classmethod
    def _date_line(cls, entry: UpcomingContactDate, today: date) -> str:
        """One coming-up date as a single line.

        **No timezone is named and none is needed**, for the reason
        :meth:`_task_line` gives: an occurrence is a ``date`` the contacts read
        resolved against the acting user's today, not a clock time in some other
        zone. The relative label is the same helper the week's tasks use, so the
        whole prompt says "in 3 days" one way; ``occurrence.days_away`` is the
        same arithmetic and is deliberately not a second source for it.

        The derived years travel with the date so the model need not infer them,
        which is what the phase asks for — and they are **worded by type**, the
        split ``important_date_occurrence`` states when it explains why it
        returns a bare count: "turns 35" is what one says about a birthday and
        "35 years" about an anniversary.
        """
        occurrence = entry.occurrence
        line = (
            f"- {occurrence.occurs_on:%d %b} "
            f"({cls._relative_day(occurrence.occurs_on, today)}): "
            f"{entry.contact.display_name} — {cls._date_type_label(entry)}"
        )
        if occurrence.years is not None:
            line += (
                f", turns {occurrence.years}"
                if occurrence.important_date.date_type is ImportantDateType.BIRTHDAY
                else f", {occurrence.years} years"
            )
        if occurrence.observed_for_leap_day:
            # The flag's whole reason for existing. Left unsaid, the model tells
            # the user a 29 February birthday falls on the 28th.
            line += " (29 February, observed on the 28th this year)"
        return line

    @staticmethod
    def _date_type_label(entry: UpcomingContactDate) -> str:
        """What to call this kind of date.

        A custom type is named by the user, so the row's own name is the label —
        and the fallback exists because ``custom_date_type_name`` is populated by
        a ``LEFT JOIN``: a custom row whose type has been deleted would otherwise
        render an empty phrase where a noun belongs.
        """
        stored = entry.occurrence.important_date
        if stored.date_type is ImportantDateType.CUSTOM:
            return stored.custom_date_type_name or "Important date"
        return _DATE_TYPE_LABELS[stored.date_type]

    @classmethod
    def _build_past_day_tasks(
        cls, summary_input: DailySummaryInput, temporal_context: str
    ) -> str:
        """What was due on this day and how it stands, for a past day and no other.

        The complement of :meth:`_build_upcoming_tasks`, not a variant of it: that
        section lists what is still outstanding in the week ahead, this one lists
        what was due on a day gone by *including* the commitments already settled.
        Their guards are mutually exclusive — ``Past`` here, ``Today`` there — so
        a task due today can never be rendered twice in one prompt.

        **The section says outright that the statuses are current.** They are read
        at generation time and nothing replays field history, so a day
        regenerated after a lapsed task was finally completed reports it as done.
        Left unsaid, a model reading "done" beside a past date would narrate the
        user finishing it *on the day* — which the data does not say, and which is
        false exactly when the honest answer matters most.

        The second of the two guards on the temporal rule, the assembler's being
        the first. Each resolves the local date through the same pair underneath,
        so the two cannot disagree, and having the rendering half here is what
        makes "a past-day prompt carries no forward-looking material" assertable
        without a database.

        An empty day contributes nothing rather than an empty heading, the stance
        both sections above already take.
        """
        resolved = summary_input.past_day_tasks
        if temporal_context != "Past" or not resolved:
            return ""

        shown = resolved[:MAX_TASK_ENTRIES]
        omitted = len(resolved) - len(shown)

        lines = [
            "## Tasks Due On This Day",
            "The commitments due on this day — in its journals, or on a list by "
            "date — and how each one stands now.",
            "These are current statuses rather than a reconstruction of the day: a "
            "task finished later reads as done here, so describe where things "
            "stand rather than what the user did on the day.",
        ]
        lines.extend(cls._past_task_line(model) for model in shown)
        note = _overflow_note(
            omitted, subject="tasks due on this day", cap=MAX_TASK_ENTRIES
        )
        if note:
            lines.append(note)
        return "\n".join(lines)

    @classmethod
    def _past_task_line(cls, model: TaskReadModel) -> str:
        """One resolved commitment as a single line.

        **No date, unlike the forward-looking line.** Those tasks are spread over
        a week, so each needs its due date and a relative label to be placed at
        all; every task here is due on the day the prompt is already headed with,
        and repeating it would be noise the model has to read past. The list and
        the journal are what distinguish one from another.

        The text is capped for the reason :data:`MAX_TASK_TEXT_LENGTH` gives —
        ``tasks.text`` is unbounded whichever section renders it, and a cap on the
        list is not a cap on an item.
        """
        parts = [
            _capped(model.task.text, MAX_TASK_TEXT_LENGTH),
            *cls._placement(model),
        ]
        return f"- {' '.join(parts)} — {cls._resolution(model)}"

    @staticmethod
    def _resolution(model: TaskReadModel) -> str:
        """How this commitment stands now, in the words the product already uses.

        Derived rather than stored: the status is the task's own and the lapse is
        the verdict ``build_task_read_model`` already reached, so this can never
        disagree with the marker the user sees on the journal. The vocabulary
        deliberately mirrors the frontend's ``statusWording`` and ``lapseWording``
        (``frontend/src/lib/task-display.ts``) — the summary and the UI describing
        one task in two vocabularies is how a user comes to think they are two
        different things.

        The two lapse causes are worded apart because they are different news:
        "the day went by" and "the meeting was called off" ask the user for
        different things, which is why the rule returns a reason rather than a
        boolean.

        A list task never lapses: past its date it is **overdue**, the word
        today's briefing and the Tasks card use for it.
        """
        if model.task.status is TaskStatus.DONE:
            return "done"
        if model.task.status is TaskStatus.CANCELLED:
            return "cancelled"
        if model.lapse_reason is LapseReason.DUE_JOURNAL_CANCELLED:
            return "still not done; lapsed, its due journal was cancelled"
        if model.lapse_reason is LapseReason.DATE_PASSED:
            return "still not done; lapsed, the day passed"
        if model.overdue:
            return "still not done; now overdue"
        # A not-done task due in a journal that is still under way: the day being
        # summarised is behind the user, but the journal runs on past it, so the
        # task is neither lapsed nor overdue until the journal has ended.
        return "still not done"

    @staticmethod
    def _relative_day(due: date, today: date) -> str:
        """How far off a due date is, in the words a person would use."""
        days = (due - today).days
        if days == 0:
            return "today"
        if days == 1:
            return "tomorrow"
        if days == -1:
            return "yesterday"
        if days < 0:
            return f"{-days} days ago"
        return f"in {days} days"

    def _build_journal_entries(self, summary_input: DailySummaryInput) -> str:
        if not summary_input.journals:
            return ""

        lines = ["## Journal Entries"]
        for i, entry in enumerate(summary_input.journals, 1):
            lines.append(f"\n### Entry {i}: {entry.title}")
            if entry.types:
                lines.append(f"Types: {', '.join(entry.types)}")
            if entry.series_names:
                lines.append(
                    f"Series: {', '.join(entry.series_names)} "
                    "(recurring/related series this entry belongs to)"
                )
            if entry.contact_names:
                lines.append(f"Contacts: {', '.join(entry.contact_names)}")
            if entry.mood_value is not None:
                lines.append(f"Mood: {entry.mood_value}")
            if entry.energy_level is not None:
                lines.append(f"Energy: {entry.energy_level}")
            lines.append(f"Content: {_capped(entry.content, MAX_CONTENT_LENGTH)}")

        return "\n".join(lines)

    def _build_previous_summary(self, previous_summary: str) -> str:
        return (
            "## Previous Summary (for context — update or replace as needed)\n"
            f"{previous_summary}"
        )

    def _build_output_format(self) -> str:
        return (
            "## Output Format\n"
            "Respond with a JSON object containing a single field:\n"
            '{"summary_text": "Your summary of the day here."}\n'
            "The summary_text must be exactly two paragraphs separated by a blank line:\n"
            "1. A concise summary of the day (mention the general mood direction if mood data is present).\n"
            "2. Things the user should remember or action today, drawing on recent meetings and interactions "
            "with the day's contacts. If there is genuinely nothing to remember or action, say so briefly."
        )
