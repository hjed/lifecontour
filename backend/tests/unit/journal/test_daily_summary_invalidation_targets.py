"""Unit tests for which days a change makes a daily summary stale.

The rule this module pins is the whole of ITER18-005 Phase 7's mapping, and it
is a *span* rule rather than a date one. ``SqlJournalRepository.get_all``
selects a day's journals by **overlap** —
``event_date_range_end >= :start AND event_date_range_start <= :end`` — so a
journal running Friday to Sunday is part of three days' summaries, and a change
to it makes three stale. The handler this phase replaces mapped every journal to
a single date, which is the first of the four defects ITER18-004 Phase 4f
recorded against it.

Every span here is built from instants rather than dates, because the local span
is where a UTC reading gives a different answer, and a rule that only holds at
midday is not a rule.
"""

import datetime
from zoneinfo import ZoneInfo

import pytest
from core_shared.models.date_window import upcoming_window
from core_shared.models.journals import EventDateRange

from app.core.journal.services.daily_summary_invalidation_targets import (
    DaySpan,
    InvalidationTarget,
    day_span_of,
    reaches_todays_briefing,
    surfaces_on_todays_briefing,
    targets_for_journal,
    targets_for_list_task_due_date,
    targets_for_task_due_span,
)

USER_ID = "test-user-123"

SYDNEY = ZoneInfo("Australia/Sydney")
LOS_ANGELES = ZoneInfo("America/Los_Angeles")
UTC_ZONE = ZoneInfo("UTC")

TODAY = datetime.date(2026, 4, 27)


def _day(day: int) -> datetime.date:
    """A date in April 2026, so the cases read as offsets from ``TODAY``."""
    return datetime.date(2026, 4, day)


def _range(start: datetime.datetime, end: datetime.datetime) -> EventDateRange:
    return EventDateRange(start=start, end=end)


class TestDaySpanRejectsWhatIsNotASpan:
    """A reversed span is a caller's bug, not a question with an empty answer."""

    def test_a_last_day_before_the_first_is_refused(self) -> None:
        with pytest.raises(ValueError, match="must not precede"):
            DaySpan(first_day=_day(27), last_day=_day(26))

    def test_a_single_day_is_a_span(self) -> None:
        span = DaySpan(first_day=_day(27), last_day=_day(27))

        assert span.contains(_day(27))
        assert not span.contains(_day(28))


class TestClippingASpanToThePast:
    """A task's past-day half is the part of its span already behind the user."""

    def test_a_span_wholly_before_today_is_kept_whole(self) -> None:
        span = DaySpan(first_day=_day(20), last_day=_day(22))

        assert span.clipped_before(TODAY) == span

    def test_a_span_crossing_today_keeps_only_the_days_before_it(self) -> None:
        span = DaySpan(first_day=_day(25), last_day=_day(29))

        assert span.clipped_before(TODAY) == DaySpan(
            first_day=_day(25), last_day=_day(26)
        )

    def test_a_span_starting_today_clips_to_nothing(self) -> None:
        span = DaySpan(first_day=TODAY, last_day=_day(30))

        assert span.clipped_before(TODAY) is None

    def test_a_span_wholly_ahead_clips_to_nothing(self) -> None:
        span = DaySpan(first_day=_day(30), last_day=_day(30))

        assert span.clipped_before(TODAY) is None


class TestTheLocalSpanOfAnEventDateRange:
    """The span is local days, and the zone is the acting user's.

    Each case is one where reading the instants in UTC answers differently.
    """

    def test_a_single_day_event_spans_one_day(self) -> None:
        span = day_span_of(
            _range(
                datetime.datetime(2026, 4, 27, 9, 0, tzinfo=datetime.UTC),
                datetime.datetime(2026, 4, 27, 10, 0, tzinfo=datetime.UTC),
            ),
            UTC_ZONE,
        )

        assert span == DaySpan(first_day=_day(27), last_day=_day(27))

    def test_a_multi_day_event_spans_every_day_it_touches(self) -> None:
        span = day_span_of(
            _range(
                datetime.datetime(2026, 4, 24, 18, 0, tzinfo=datetime.UTC),
                datetime.datetime(2026, 4, 26, 8, 0, tzinfo=datetime.UTC),
            ),
            UTC_ZONE,
        )

        assert span == DaySpan(first_day=_day(24), last_day=_day(26))

    def test_the_span_is_read_in_the_users_zone_not_utc_far_east(self) -> None:
        """22:00 UTC on the 26th is already the 27th in Sydney."""
        span = day_span_of(
            _range(
                datetime.datetime(2026, 4, 26, 22, 0, tzinfo=datetime.UTC),
                datetime.datetime(2026, 4, 26, 23, 0, tzinfo=datetime.UTC),
            ),
            SYDNEY,
        )

        assert span == DaySpan(first_day=_day(27), last_day=_day(27))

    def test_the_span_is_read_in_the_users_zone_not_utc_far_west(self) -> None:
        """02:00 UTC on the 27th is still the 26th in Los Angeles."""
        span = day_span_of(
            _range(
                datetime.datetime(2026, 4, 27, 2, 0, tzinfo=datetime.UTC),
                datetime.datetime(2026, 4, 27, 3, 0, tzinfo=datetime.UTC),
            ),
            LOS_ANGELES,
        )

        assert span == DaySpan(first_day=_day(26), last_day=_day(26))

    def test_an_event_ending_at_local_midnight_reaches_the_following_day(self) -> None:
        """Deliberate, and the same answer the day query gives.

        ``get_all`` selects on ``event_date_range_end >= :start``, and the
        following day's window starts at that very instant, so the journal is in
        that day's summary. The span has to agree or the day would never be
        invalidated.
        """
        span = day_span_of(
            _range(
                datetime.datetime(2026, 4, 27, 20, 0, tzinfo=datetime.UTC),
                datetime.datetime(2026, 4, 28, 0, 0, tzinfo=datetime.UTC),
            ),
            UTC_ZONE,
        )

        assert span == DaySpan(first_day=_day(27), last_day=_day(28))


class TestTargetsForAJournalChange:
    """A journal change makes every day of its span stale — old span included."""

    def test_one_span_is_one_target(self) -> None:
        span = DaySpan(first_day=_day(24), last_day=_day(26))

        assert targets_for_journal(USER_ID, span) == frozenset(
            {InvalidationTarget(user_id=USER_ID, span=span)}
        )

    def test_a_move_carries_the_day_the_journal_left(self) -> None:
        """The first of the four defects ITER18-004 Phase 4f recorded."""
        was = DaySpan(first_day=_day(20), last_day=_day(20))
        now = DaySpan(first_day=_day(27), last_day=_day(27))

        assert targets_for_journal(USER_ID, was, now) == frozenset(
            {
                InvalidationTarget(user_id=USER_ID, span=was),
                InvalidationTarget(user_id=USER_ID, span=now),
            }
        )

    def test_a_move_within_one_day_collapses_to_a_single_target(self) -> None:
        """An edit that moved the clock but not the day costs one statement."""
        span = DaySpan(first_day=_day(27), last_day=_day(27))

        assert targets_for_journal(USER_ID, span, span) == frozenset(
            {InvalidationTarget(user_id=USER_ID, span=span)}
        )

    def test_no_spans_is_nothing_to_invalidate(self) -> None:
        assert targets_for_journal(USER_ID) == frozenset()


class TestTargetsForATaskChange:
    """A task's days follow its **due** journal, and the two halves differ.

    Today's summary lists not-done tasks whose due journal overlaps the week
    ahead and has not ended; a past day's summary lists what was due in that
    day's journals, which is the overlap set again. So a past span invalidates
    the days it covers, a future one invalidates today, and one under way
    invalidates both — as one range, since the days run on into today.
    """

    window = upcoming_window(TODAY)

    def _targets(self, span: DaySpan) -> frozenset[InvalidationTarget]:
        return targets_for_task_due_span(USER_ID, span, today=TODAY, window=self.window)

    def test_a_task_due_on_a_past_day_invalidates_that_day(self) -> None:
        span = DaySpan(first_day=_day(20), last_day=_day(20))

        assert self._targets(span) == frozenset(
            {InvalidationTarget(user_id=USER_ID, span=span)}
        )

    def test_a_task_due_in_a_past_multi_day_journal_invalidates_every_day(self) -> None:
        span = DaySpan(first_day=_day(20), last_day=_day(22))

        assert self._targets(span) == frozenset(
            {InvalidationTarget(user_id=USER_ID, span=span)}
        )

    def test_a_task_due_today_invalidates_today(self) -> None:
        span = DaySpan(first_day=TODAY, last_day=TODAY)

        assert self._targets(span) == frozenset(
            {InvalidationTarget.for_day(USER_ID, TODAY)}
        )

    def test_a_task_due_inside_the_week_invalidates_today_and_not_its_own_day(
        self,
    ) -> None:
        """The forward-looking half is rendered on **today's** prompt, nowhere else."""
        span = DaySpan(first_day=_day(30), last_day=_day(30))

        assert self._targets(span) == frozenset(
            {InvalidationTarget.for_day(USER_ID, TODAY)}
        )

    def test_the_last_day_of_the_window_is_inside_it(self) -> None:
        span = DaySpan(
            first_day=_day(27) + datetime.timedelta(days=7),
            last_day=_day(27) + datetime.timedelta(days=7),
        )

        assert self._targets(span) == frozenset(
            {InvalidationTarget.for_day(USER_ID, TODAY)}
        )

    def test_a_day_past_the_window_invalidates_nothing(self) -> None:
        span = DaySpan(
            first_day=_day(27) + datetime.timedelta(days=8),
            last_day=_day(27) + datetime.timedelta(days=8),
        )

        assert self._targets(span) == frozenset()

    def test_a_span_crossing_today_invalidates_its_past_days_and_today(
        self,
    ) -> None:
        """A journal under way: its days behind the user describe it, and it is
        also on today's briefing, because its tasks are due today until it ends.

        One range rather than two, since the days are consecutive.
        """
        span = DaySpan(first_day=_day(25), last_day=_day(29))

        assert self._targets(span) == frozenset(
            {
                InvalidationTarget(
                    user_id=USER_ID,
                    span=DaySpan(first_day=_day(25), last_day=TODAY),
                )
            }
        )

    def test_a_span_ending_today_still_reaches_today(self) -> None:
        """On the journal's last day its tasks are still due today."""
        span = DaySpan(first_day=_day(24), last_day=TODAY)

        assert self._targets(span) == frozenset(
            {InvalidationTarget(user_id=USER_ID, span=span)}
        )

    def test_a_span_that_ended_yesterday_does_not_reach_today(self) -> None:
        """Once it is over its tasks are late, and off today's briefing."""
        span = DaySpan(first_day=_day(22), last_day=_day(26))

        assert self._targets(span) == frozenset(
            {InvalidationTarget(user_id=USER_ID, span=span)}
        )


class TestAListTaskStaysOnTodaysBriefingWhileOverdue:
    """A list task's ended due journal still reaches today for seven days.

    Once its journal is over a list task is overdue rather than lapsed, and the
    card — so the briefing — keeps an overdue task for seven days after its
    journal's last day.
    """

    window = upcoming_window(TODAY)

    def _targets(self, span: DaySpan) -> frozenset[InvalidationTarget]:
        return targets_for_task_due_span(
            USER_ID, span, today=TODAY, window=self.window, stays_overdue=True
        )

    def test_a_journal_ended_three_days_ago_reaches_its_days_and_today(
        self,
    ) -> None:
        """Two targets: the days between are not the task's and stay fresh."""
        span = DaySpan(first_day=_day(22), last_day=_day(24))

        assert self._targets(span) == frozenset(
            {
                InvalidationTarget(user_id=USER_ID, span=span),
                InvalidationTarget.for_day(USER_ID, TODAY),
            }
        )

    def test_the_seventh_overdue_day_still_reaches_today(self) -> None:
        span = DaySpan(first_day=_day(20), last_day=_day(20))

        assert InvalidationTarget.for_day(USER_ID, TODAY) in self._targets(span)

    def test_the_eighth_overdue_day_leaves_today_alone(self) -> None:
        span = DaySpan(first_day=_day(19), last_day=_day(19))

        assert self._targets(span) == frozenset(
            {InvalidationTarget(user_id=USER_ID, span=span)}
        )

    def test_a_journal_under_way_is_still_one_range(self) -> None:
        span = DaySpan(first_day=_day(25), last_day=_day(29))

        assert self._targets(span) == frozenset(
            {
                InvalidationTarget(
                    user_id=USER_ID,
                    span=DaySpan(first_day=_day(25), last_day=TODAY),
                )
            }
        )


class TestTargetsForAListTaskDueDate:
    """A due date is on today's briefing from seven days overdue to the
    window's last day — the card's rule — and on its own day's summary once
    that day is behind the user.
    """

    window = upcoming_window(TODAY)

    def _targets(self, due_date: datetime.date) -> frozenset[InvalidationTarget]:
        return targets_for_list_task_due_date(
            USER_ID, due_date, today=TODAY, window=self.window
        )

    @pytest.mark.parametrize(
        "due_date",
        [TODAY, TODAY + datetime.timedelta(days=7)],
        ids=["today", "last-day-of-window"],
    )
    def test_a_date_still_ahead_reaches_today_alone(
        self, due_date: datetime.date
    ) -> None:
        assert self._targets(due_date) == frozenset(
            {InvalidationTarget.for_day(USER_ID, TODAY)}
        )

    @pytest.mark.parametrize(
        "due_date",
        [TODAY - datetime.timedelta(days=1), TODAY - datetime.timedelta(days=7)],
        ids=["a-day-overdue", "seven-days-overdue"],
    )
    def test_an_overdue_date_reaches_today_and_its_own_day(
        self, due_date: datetime.date
    ) -> None:
        assert self._targets(due_date) == frozenset(
            {
                InvalidationTarget.for_day(USER_ID, TODAY),
                InvalidationTarget.for_day(USER_ID, due_date),
            }
        )

    def test_a_date_past_the_briefing_reaches_its_own_day_alone(self) -> None:
        due_date = TODAY - datetime.timedelta(days=8)

        assert self._targets(due_date) == frozenset(
            {InvalidationTarget.for_day(USER_ID, due_date)}
        )

    def test_a_date_past_the_window_reaches_nothing(self) -> None:
        assert self._targets(TODAY + datetime.timedelta(days=8)) == frozenset()


class TestAJournalThatCanHoldTodaysBriefedTasks:
    """The days a journal's due tasks can be on today's briefing.

    From the week's last day back to seven days ended, where a list task due in
    it is still overdue on the card. Whether it holds any is the caller's read.
    """

    window = upcoming_window(TODAY)

    @pytest.mark.parametrize(
        ("first", "last"),
        [
            (_day(30), _day(30)),
            (TODAY + datetime.timedelta(days=7), TODAY + datetime.timedelta(days=7)),
            (_day(25), _day(29)),
            (_day(20), _day(20)),
        ],
        ids=["this-week", "last-day-of-window", "under-way", "ended-seven-days-ago"],
    )
    def test_a_journal_in_reach_can(
        self, first: datetime.date, last: datetime.date
    ) -> None:
        span = DaySpan(first_day=first, last_day=last)

        assert reaches_todays_briefing(span, today=TODAY, window=self.window)

    @pytest.mark.parametrize(
        ("first", "last"),
        [
            (TODAY + datetime.timedelta(days=8), TODAY + datetime.timedelta(days=8)),
            (_day(19), _day(19)),
        ],
        ids=["past-the-window", "ended-eight-days-ago"],
    )
    def test_a_journal_out_of_reach_cannot(
        self, first: datetime.date, last: datetime.date
    ) -> None:
        span = DaySpan(first_day=first, last_day=last)

        assert not reaches_todays_briefing(span, today=TODAY, window=self.window)


class TestAJournalThatSurfacesItsLists:
    """The days a journal puts its associated lists on today's briefing.

    From the week's last day until the journal ends, with no overdue look back:
    a list's undated tasks are never late.
    """

    window = upcoming_window(TODAY)

    @pytest.mark.parametrize(
        ("first", "last", "surfaces"),
        [
            (
                TODAY + datetime.timedelta(days=7),
                TODAY + datetime.timedelta(days=9),
                True,
            ),
            (
                TODAY + datetime.timedelta(days=8),
                TODAY + datetime.timedelta(days=9),
                False,
            ),
            (_day(25), TODAY, True),
            (_day(25), TODAY - datetime.timedelta(days=1), False),
        ],
        ids=["starts-on-the-last-day", "past-the-window", "ends-today", "ended"],
    )
    def test_it_does_until_it_ends(
        self, first: datetime.date, last: datetime.date, surfaces: bool
    ) -> None:
        span = DaySpan(first_day=first, last_day=last)

        assert (
            surfaces_on_todays_briefing(span, today=TODAY, window=self.window)
            is surfaces
        )


class TestADoneTaskIsOnNoBriefing:
    """``not_done=False``: today's half is dropped, the past days are kept.

    A done or cancelled task is never on today's briefing, but the summary of
    the day it was due still tells how it stood.
    """

    window = upcoming_window(TODAY)

    def _due_date(self, due_date: datetime.date) -> frozenset[InvalidationTarget]:
        return targets_for_list_task_due_date(
            USER_ID, due_date, today=TODAY, window=self.window, not_done=False
        )

    def _due_span(self, span: DaySpan) -> frozenset[InvalidationTarget]:
        return targets_for_task_due_span(
            USER_ID,
            span,
            today=TODAY,
            window=self.window,
            stays_overdue=True,
            not_done=False,
        )

    def test_an_overdue_date_reaches_only_its_own_day(self) -> None:
        due_date = TODAY - datetime.timedelta(days=2)

        assert self._due_date(due_date) == frozenset(
            {InvalidationTarget.for_day(USER_ID, due_date)}
        )

    def test_a_date_ahead_reaches_nothing(self) -> None:
        assert self._due_date(TODAY + datetime.timedelta(days=2)) == frozenset()

    def test_a_journal_ended_three_days_ago_reaches_only_its_days(self) -> None:
        span = DaySpan(first_day=_day(22), last_day=_day(24))

        assert self._due_span(span) == frozenset(
            {InvalidationTarget(user_id=USER_ID, span=span)}
        )

    def test_a_journal_under_way_reaches_its_days_up_to_yesterday(self) -> None:
        span = DaySpan(first_day=_day(25), last_day=_day(29))

        assert self._due_span(span) == frozenset(
            {
                InvalidationTarget(
                    user_id=USER_ID,
                    span=DaySpan(
                        first_day=_day(25), last_day=TODAY - datetime.timedelta(days=1)
                    ),
                )
            }
        )

    def test_a_journal_ahead_reaches_nothing(self) -> None:
        span = DaySpan(first_day=_day(29), last_day=_day(29))

        assert self._due_span(span) == frozenset()
