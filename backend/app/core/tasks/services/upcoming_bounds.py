"""Turning the upcoming window into the bounds its query compares against."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from core_shared.models.tasks import OVERDUE_DASHBOARD_DAYS, upcoming_window

from app.core.journal.services.journal_date_resolver import local_window, today_in
from app.core.tasks.models.upcoming_bounds import UpcomingTaskBounds

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

    from core_shared.models.journals import EventDateRange
    from core_shared.models.tasks import UpcomingWindow


def upcoming_task_bounds(window: UpcomingWindow, zone: ZoneInfo) -> UpcomingTaskBounds:
    """The query bounds for a window, in the acting user's timezone.

    The look back is :data:`OVERDUE_DASHBOARD_DAYS` before the window's first
    day: an overdue task is shown until that many days after the day its date
    passed, so its due date or its due journal's last day is no earlier.

    Args:
        window: The days the selection judges against; its first day is today
        zone: The acting user's timezone
    """
    first_overdue_day = window.first_day - datetime.timedelta(
        days=OVERDUE_DASHBOARD_DAYS
    )
    return UpcomingTaskBounds(
        window=local_window(window.first_day, window.last_day, zone),
        overdue_window=local_window(first_overdue_day, window.last_day, zone),
        first_due_date=first_overdue_day,
        last_due_date=window.last_day,
    )


def timely_window(
    zone: ZoneInfo, now: datetime.datetime | None = None
) -> EventDateRange:
    """The dashboard's upcoming window in ``zone``, as instants.

    An instance list is timely once its journal starts by the window's end.
    """
    return upcoming_task_bounds(upcoming_window(today_in(zone, now)), zone).window
