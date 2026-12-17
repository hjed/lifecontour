"""The journal that surfaces an undated task through its list.

A list may be associated with one journal — a packing list for a trip — and
that is what lets its undated tasks reach the dashboard while the journal is
coming up or under way (spec *Association with a journal*). The association
never dates a task: a task with a date of its own keeps it.

**Pure and derived on read**, like :mod:`.list_dates`: cancelling the journal
stops the surfacing and un-cancelling restores it, because nothing is stored.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .task_status import TaskStatus

if TYPE_CHECKING:
    import datetime

    from .list_dates import ListTaskDue
    from .read_model import TaskJournalRef, TaskListRef


def derive_surfacing_journal(
    *,
    status: TaskStatus,
    due: ListTaskDue | None,
    task_list: TaskListRef | None,
    list_journal: TaskJournalRef | None,
    today: datetime.date,
) -> TaskJournalRef | None:
    """The list's journal when it surfaces this task, otherwise ``None``.

    It does for an open, undated task on an unarchived list, while the journal
    is neither cancelled nor over. A task whose own due journal is cancelled is
    undated, so its list's journal may surface it.

    How far ahead the journal may be is not judged here: that is the window a
    caller asks :func:`~.upcoming.select_upcoming_tasks` for.

    Args:
        status: The task's current status
        due: The task's own due, ``None`` when it is undated
        task_list: The list it is on, ``None`` for a journal-only task
        list_journal: The journal that list is associated with, if any
        today: Today's date, in the user's timezone
    """
    if status is not TaskStatus.NOT_DONE or due is not None:
        return None
    if task_list is None or task_list.archived:
        return None
    if list_journal is None or list_journal.cancelled or list_journal.last_day < today:
        return None
    return list_journal
