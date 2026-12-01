"""Which of the tasks due on a past day its summary tells.

A past day's summary reports what was due that day and how each commitment
stands now: the tasks due in its journals, of either kind, and list tasks whose
due date was that day. Every status is part of the answer — a finished
commitment is what "how did the day resolve" asks about — so nothing is dropped
for being done, cancelled or lapsed.

Two things are dropped, and neither is about status:

- **a task on an archived list** — archiving hides a list's tasks from the
  daily summary;
- **a list task whose due journal is cancelled** — it is undated while the
  journal stays cancelled, so it was not due on the day. A journal-only task in
  a cancelled journal stays: its lapse is the news.

**Pure**, like :mod:`.upcoming`: it reads only what a :class:`TaskReadModel`
carries, so the archived flag and the cancellation the read service already
resolved are the ones judged here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .read_model import TaskReadModel

__all__ = ["select_tasks_due_on_past_day"]


def select_tasks_due_on_past_day(
    models: Iterable[TaskReadModel],
) -> list[TaskReadModel]:
    """The tasks a past day's summary tells, in the order given.

    Args:
        models: The tasks due in the day's journals or on its date, already
            ordered by the read

    Returns:
        Those the summary shows, order unchanged.
    """
    return [model for model in models if _is_told(model)]


def _is_told(model: TaskReadModel) -> bool:
    if model.task_list is None:
        return True
    return not model.task_list.archived and model.due() is not None
