"""The bounds the upcoming listing's query compares against."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import date

    from core_shared.models.journals import EventDateRange


@dataclass(frozen=True, kw_only=True)
class UpcomingTaskBounds:
    """What a task's dates are compared with to be fetched for the dashboard.

    Instants for the stored journal ranges and dates for the stored due
    dates, both already resolved in the acting user's timezone, so the query
    compares like with like and never converts a zone itself.

    Built by :func:`app.core.tasks.services.upcoming_bounds.upcoming_task_bounds`
    from the selection's own window and overdue allowance, so the query
    cannot fetch less than the selection would show.

    Attributes:
        window: The instants of the window's days, from today; a journal-only
            task's due journal must overlap them
        overdue_window: The same span reaching back over the overdue
            allowance; a list task's due journal must overlap it
        first_due_date: The earliest due date that can still be shown
        last_due_date: The window's last day
    """

    window: EventDateRange
    overdue_window: EventDateRange
    first_due_date: date
    last_due_date: date

    def __post_init__(self) -> None:
        """Refuse bounds the factory would never build.

        Raises:
            ValueError: The two windows end apart, the overdue window starts
                after the window, or the due dates are out of order.
        """
        if self.overdue_window.end != self.window.end:
            raise ValueError("The overdue window must end where the window does")
        if self.overdue_window.start > self.window.start:
            raise ValueError("The overdue window must not start after the window")
        if self.first_due_date > self.last_due_date:
            raise ValueError("The first due date must not follow the last")
