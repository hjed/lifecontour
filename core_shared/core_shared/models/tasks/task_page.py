"""A page of tasks, with the total the pages are drawn from."""

from dataclasses import dataclass

from .entities import Task
from .read_model import TaskReadModel
from .task_list import TaskListView


@dataclass(frozen=True)
class TaskPage:
    """One page of a paged task read.

    Attributes:
        tasks: The tasks on this page, in the read's order.
        total: How many tasks the read matches across every page — reported
            even for a page past the end, so a caller can still say how many
            there are.
    """

    tasks: tuple[Task, ...]
    total: int


@dataclass(frozen=True)
class TaskReadModelPage:
    """One page of assembled task read models, with the total across pages.

    The read-side twin of :class:`TaskPage`: that one carries the repository's
    entities, this one what the read service assembled from them. Kept a
    separate type rather than a generic so the repository port's contract stays
    exactly what it is.

    Attributes:
        models: The read models on this page, in the read's order.
        total: How many tasks the read matches across every page, reported
            even for a page past the end.
    """

    models: tuple[TaskReadModel, ...]
    total: int


@dataclass(frozen=True)
class TaskListTasks:
    """A list with its tasks: its open ones, and a page of its closed ones.

    Attributes:
        view: The list and its journal, read once for the whole answer.
        open_tasks: Its open tasks in manual order — every one, or a page.
        completed: A page of its done and cancelled tasks, most recently
            closed first, or ``None`` when the caller did not ask for them.
    """

    view: TaskListView
    open_tasks: TaskReadModelPage
    completed: TaskReadModelPage | None


@dataclass(frozen=True)
class AssociatedListTasks:
    """A list associated with a journal, as that journal's page shows it.

    Attributes:
        view: The list, archived or not, with the journal it is associated with.
        open_tasks: Every one of its open tasks, in manual order.
        completed_count: How many of its tasks are done or cancelled.
    """

    view: TaskListView
    open_tasks: tuple[TaskReadModel, ...]
    completed_count: int
