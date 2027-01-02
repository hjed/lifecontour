"""Unit tests for the upcoming listing's query bounds.

The listing's query and the pure selection above it must agree about which
tasks can be on the dashboard, so the bounds are derived from the same window
and the same overdue allowance the selection reads, and refuse to disagree
with each other.
"""

from __future__ import annotations

import datetime
from zoneinfo import ZoneInfo

import pytest
from core_shared.models.journals import EventDateRange
from core_shared.models.tasks import OVERDUE_DASHBOARD_DAYS, upcoming_window

from app.core.tasks.models.upcoming_bounds import UpcomingTaskBounds
from app.core.tasks.services.upcoming_bounds import timely_window, upcoming_task_bounds

pytestmark = pytest.mark.unit

TODAY = datetime.date(2026, 8, 11)
UTC_ZONE = ZoneInfo("UTC")
KIRITIMATI = ZoneInfo("Pacific/Kiritimati")
MIDWAY = ZoneInfo("Pacific/Midway")


def midnight(day: datetime.date, zone: ZoneInfo) -> datetime.datetime:
    """Local midnight at the start of ``day``."""
    return datetime.datetime.combine(day, datetime.time.min, zone)


class TestUpcomingTaskBounds:
    """What the factory derives from a window and a zone."""

    def test_the_window_runs_from_todays_midnight_to_the_last_days_end(self) -> None:
        bounds = upcoming_task_bounds(upcoming_window(TODAY), UTC_ZONE)

        assert bounds.window.start == midnight(TODAY, UTC_ZONE)
        assert bounds.window.end == midnight(
            TODAY + datetime.timedelta(days=8), UTC_ZONE
        ) - datetime.timedelta(microseconds=1)

    def test_the_overdue_window_starts_the_allowance_earlier(self) -> None:
        """And ends where the window does."""
        bounds = upcoming_task_bounds(upcoming_window(TODAY), UTC_ZONE)

        assert bounds.overdue_window.start == midnight(
            TODAY - datetime.timedelta(days=OVERDUE_DASHBOARD_DAYS), UTC_ZONE
        )
        assert bounds.overdue_window.end == bounds.window.end

    def test_the_due_dates_span_the_allowance_and_the_window(self) -> None:
        bounds = upcoming_task_bounds(upcoming_window(TODAY, 3), UTC_ZONE)

        assert bounds.first_due_date == TODAY - datetime.timedelta(
            days=OVERDUE_DASHBOARD_DAYS
        )
        assert bounds.last_due_date == TODAY + datetime.timedelta(days=3)

    def test_the_instants_are_the_users_days(self) -> None:
        """Kiritimati's midnight is UTC's 10:00 the day before."""
        bounds = upcoming_task_bounds(upcoming_window(TODAY), KIRITIMATI)

        assert bounds.window.start.astimezone(datetime.UTC) == datetime.datetime(
            2026, 8, 10, 10, tzinfo=datetime.UTC
        )
        assert bounds.overdue_window.start.astimezone(
            datetime.UTC
        ) == datetime.datetime(2026, 8, 3, 10, tzinfo=datetime.UTC)


class TestTimelyWindow:
    """One instant that is 11 August in Midway and 12 August in Kiritimati."""

    NOW = datetime.datetime(2026, 8, 11, 12, tzinfo=datetime.UTC)

    @pytest.mark.parametrize(
        ("zone", "today"),
        [(KIRITIMATI, datetime.date(2026, 8, 12)), (MIDWAY, TODAY)],
    )
    def test_it_runs_from_the_users_today_to_the_end_of_day_seven(
        self, zone: ZoneInfo, today: datetime.date
    ) -> None:
        window = timely_window(zone, self.NOW)

        assert window.start == midnight(today, zone)
        assert window.end == midnight(
            today + datetime.timedelta(days=8), zone
        ) - datetime.timedelta(microseconds=1)


class TestBoundsThatDisagreeAreRefused:
    """A hand-built value cannot hold bounds the factory never makes."""

    @staticmethod
    def build(
        *,
        overdue_start: datetime.date = TODAY - datetime.timedelta(days=7),
        overdue_end: datetime.date = TODAY + datetime.timedelta(days=7),
        first_due_date: datetime.date = TODAY - datetime.timedelta(days=7),
    ) -> UpcomingTaskBounds:
        return UpcomingTaskBounds(
            window=EventDateRange(
                start=midnight(TODAY, UTC_ZONE),
                end=midnight(TODAY + datetime.timedelta(days=7), UTC_ZONE),
            ),
            overdue_window=EventDateRange(
                start=midnight(overdue_start, UTC_ZONE),
                end=midnight(overdue_end, UTC_ZONE),
            ),
            first_due_date=first_due_date,
            last_due_date=TODAY + datetime.timedelta(days=7),
        )

    def test_consistent_bounds_are_accepted(self) -> None:
        assert self.build().first_due_date == TODAY - datetime.timedelta(days=7)

    def test_windows_ending_apart_are_refused(self) -> None:
        a_day_late = TODAY + datetime.timedelta(days=8)

        with pytest.raises(ValueError, match="end"):
            self.build(overdue_end=a_day_late)

    def test_an_overdue_window_starting_after_the_window_is_refused(self) -> None:
        tomorrow = TODAY + datetime.timedelta(days=1)

        with pytest.raises(ValueError, match="start"):
            self.build(overdue_start=tomorrow)

    def test_due_dates_out_of_order_are_refused(self) -> None:
        past_the_last = TODAY + datetime.timedelta(days=8)

        with pytest.raises(ValueError, match="due date"):
            self.build(first_due_date=past_the_last)
