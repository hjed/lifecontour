"""A template as its read surfaces show it (spec *Series Template Lists*).

A template's tasks are ideas to copy, not work: they have no status, date,
journal or recurrence, so :class:`TemplateTask` has nowhere to put one.
"""

from dataclasses import dataclass
from uuid import UUID

from .read_model import TaskContactRef
from .series_attachment import RegenerationMode
from .task_icon import TaskIcon
from .task_list import TaskList, TaskListKind


@dataclass(frozen=True, kw_only=True)
class TemplateTask:
    """One task on a template."""

    id: int
    text: str
    flagged: bool
    icon: TaskIcon | None
    contacts: tuple[TaskContactRef, ...]


@dataclass(frozen=True, kw_only=True)
class AttachedSeries:
    """The series a template is attached to, named for display."""

    id: UUID
    name: str
    mode: RegenerationMode


@dataclass(frozen=True, kw_only=True)
class TemplateView:
    """A template as every read and write answers with it.

    Attributes:
        template: The template list itself
        task_count: How many tasks it holds
        copy_count: How many of the owner's lists were copied from it,
            archived ones included; a deleted copy is not counted
        attached_series: The series it is attached to, if any
    """

    template: TaskList
    task_count: int
    copy_count: int
    attached_series: AttachedSeries | None

    def __post_init__(self) -> None:
        """Refuse a list that is not a template."""
        if self.template.kind is not TaskListKind.TEMPLATE:
            raise ValueError(f"Task list {self.template.id} is not a template")


@dataclass(frozen=True, kw_only=True)
class TemplateWithTasks:
    """A template and its tasks, in the user's order."""

    view: TemplateView
    tasks: tuple[TemplateTask, ...]
