"""The lines today's briefing gives the Tasks card's tasks.

A list surfaced through its journal is one line however many undated tasks it
holds, as it is one row on the card; every other task is a line of its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from core_shared.models.tasks import TaskJournalRef, TaskReadModel


@dataclass(frozen=True)
class SurfacedList:
    """A list's undated open tasks, briefed through the journal it is kept for.

    Attributes:
        name: The list's name
        journal: The journal that surfaced it
        tasks: Its undated open tasks in the list's order, never empty
    """

    name: str
    journal: TaskJournalRef
    tasks: tuple[TaskReadModel, *tuple[TaskReadModel, ...]]


type BriefingEntry = TaskReadModel | SurfacedList


def briefing_entries(tasks: Iterable[TaskReadModel]) -> list[BriefingEntry]:
    """The entries of a selection, in its order.

    Relies on ``select_upcoming_tasks`` keeping each surfaced list's tasks
    together.
    """
    entries: list[BriefingEntry] = []
    for _, run in groupby(tasks, key=_surfaced_list_id):
        first, *rest = tuple(run)
        if first.surfacing_journal is None or first.task_list is None:
            entries.extend((first, *rest))
        else:
            entries.append(
                SurfacedList(
                    name=first.task_list.name,
                    journal=first.surfacing_journal,
                    tasks=(first, *rest),
                )
            )
    return entries


def _surfaced_list_id(model: TaskReadModel) -> int | None:
    return None if model.surfacing_journal is None else model.task.task_list_id
