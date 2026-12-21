"""The copy a recurring task makes of itself when it is completed.

The copy takes the completed task's place on its list and keeps its text, flag,
icon and recurrence setting. It leaves the past behind: the creating journal,
the old date and the closed status stay with the original, which it names in
``recurrence_of_task_id`` (spec *Recurring Tasks*).

Contacts are link rows rather than fields of the entity, so the service copies
them.
"""

from datetime import date
from typing import assert_never

from .entities import Task
from .task_recurrence import IntervalRecurrence, NoDateRecurrence, SeriesRecurrence


def next_recurring_copy(completed: Task, completed_on: date) -> Task | None:
    """The unsaved not-done copy ``completed`` leaves, or ``None`` for no copy.

    ``completed_on`` is the day it was completed in the user's timezone; an
    interval counts from there, whenever the task had been due. A task that does
    not recur makes no copy, and neither does one in series mode, whose next
    journal cannot be known from the task alone.
    """
    match completed.recurrence:
        case None | SeriesRecurrence():
            return None
        case NoDateRecurrence():
            due_date = None
        case IntervalRecurrence(interval=interval):
            due_date = interval.after(completed_on)
        case _:
            assert_never(completed.recurrence)

    return Task(
        user_id=completed.user_id,
        text=completed.text,
        task_list_id=completed.task_list_id,
        position=completed.position,
        due_date=due_date,
        flagged=completed.flagged,
        icon=completed.icon,
        recurrence=completed.recurrence,
        recurrence_of_task_id=completed.id,
    )
