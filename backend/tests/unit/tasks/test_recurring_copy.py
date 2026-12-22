"""Unit tests for the copy a recurring task makes when it is completed.

What the copy keeps, what it leaves behind and how it is dated (spec *Recurring
Tasks*). Storing it, and linking its contacts, is the service's and proven
against a real database.
"""

from dataclasses import replace
from datetime import date
from uuid import uuid4

import pytest
from core_shared.models.tasks import (
    IntervalRecurrence,
    NoDateRecurrence,
    RecurrenceInterval,
    RecurrenceIntervalUnit,
    SeriesRecurrence,
    Task,
    TaskIcon,
    TaskRecurrence,
    TaskStatus,
    next_recurring_copy,
)

pytestmark = pytest.mark.unit

COMPLETED_ON = date(2026, 11, 20)
OLD_DUE_DATE = date(2026, 11, 15)
EVERY_TWO_WEEKS = IntervalRecurrence(
    interval=RecurrenceInterval(count=2, unit=RecurrenceIntervalUnit.WEEK)
)

IN_A_SERIES = SeriesRecurrence(series_id=uuid4())


def _completed(recurrence: TaskRecurrence | None) -> Task:
    """A done task with something in every field a copy keeps or drops."""
    return Task(
        id=7,
        user_id="test-user-123",
        text="water the ferns",
        creating_journal_id=11,
        task_list_id=99,
        position=4,
        due_date=OLD_DUE_DATE,
        flagged=True,
        icon=TaskIcon.STAR,
        recurrence=recurrence,
        recurrence_of_task_id=3,
        status=TaskStatus.DONE,
    )


class TestNextRecurringCopy:
    def test_the_copy_keeps_the_task_and_leaves_its_past_behind(self) -> None:
        """Text, marks, place and setting; no creating journal, date or id."""
        copy = next_recurring_copy(
            _completed(NoDateRecurrence()), COMPLETED_ON, next_journal_id=None
        )

        assert copy == Task(
            user_id="test-user-123",
            text="water the ferns",
            task_list_id=99,
            position=4,
            flagged=True,
            icon=TaskIcon.STAR,
            recurrence=NoDateRecurrence(),
            recurrence_of_task_id=7,
            status=TaskStatus.NOT_DONE,
        )

    def test_an_interval_counts_from_the_completion_day(self) -> None:
        """Not from the day the completed task was due."""
        copy = next_recurring_copy(
            _completed(EVERY_TWO_WEEKS), COMPLETED_ON, next_journal_id=None
        )

        assert copy is not None
        assert copy.due_date == date(2026, 12, 4)
        assert copy.recurrence == EVERY_TWO_WEEKS

    def test_an_interval_replaces_a_due_journal_with_a_date(self) -> None:
        completed = replace(
            _completed(EVERY_TWO_WEEKS), due_date=None, due_journal_id=22
        )

        copy = next_recurring_copy(completed, COMPLETED_ON, next_journal_id=None)

        assert copy is not None
        assert copy.due_journal_id is None
        assert copy.due_date == date(2026, 12, 4)

    def test_a_series_copy_is_due_in_the_next_journal(self) -> None:
        """Whatever the completed task was due on."""
        completed = _completed(IN_A_SERIES)

        copy = next_recurring_copy(completed, COMPLETED_ON, next_journal_id=33)

        assert copy is not None
        assert (copy.due_journal_id, copy.due_date) == (33, None)
        assert copy.recurrence == IN_A_SERIES
        assert copy.recurrence_of_task_id == completed.id

    @pytest.mark.parametrize("recurrence", [None, IN_A_SERIES])
    def test_no_copy_without_a_recurrence_or_a_next_journal(
        self, recurrence: TaskRecurrence | None
    ) -> None:
        completed = _completed(recurrence)

        assert (
            next_recurring_copy(completed, COMPLETED_ON, next_journal_id=None) is None
        )
