"""Unit tests for the lines today's briefing gives the Tasks card's tasks."""

from datetime import date, timedelta

import pytest
from core_shared.models.tasks import (
    Task,
    TaskJournalRef,
    TaskListRef,
    TaskReadModel,
    build_task_read_model,
    select_upcoming_tasks,
    upcoming_window,
)

from app.core.journal.services.briefing_entries import SurfacedList, briefing_entries

TODAY = date(2026, 4, 27)
TRIP = TaskJournalRef(
    id=700,
    title="Hut trip",
    date=TODAY + timedelta(days=4),
    last_day=TODAY + timedelta(days=6),
    cancelled=False,
)


def _on_list(
    task_id: int, list_name: str, *, list_id: int, due_date: date | None = None
) -> TaskReadModel:
    """A task on a list kept for the trip, in its list's order by id."""
    return build_task_read_model(
        task=Task(
            id=task_id,
            user_id="user123",
            text=f"task {task_id}",
            task_list_id=list_id,
            position=task_id,
            due_date=due_date,
        ),
        creating_journal=None,
        due_journal=None,
        intermediate_journals=[],
        contacts=(),
        task_list=TaskListRef(id=list_id, name=list_name, icon=None, archived=False),
        today=TODAY,
        list_journal=TRIP,
    )


def _described(
    *models: TaskReadModel,
) -> list[int | None | tuple[str, list[int | None]]]:
    """Each entry the card's own selection yields: a task's id, or a list's."""
    selected = select_upcoming_tasks(models, upcoming_window(TODAY)).tasks
    return [
        (entry.name, [model.task.id for model in entry.tasks])
        if isinstance(entry, SurfacedList)
        else entry.task.id
        for entry in briefing_entries(selected)
    ]


@pytest.mark.unit
class TestBriefingEntries:
    def test_a_lists_undated_tasks_share_one_entry(self) -> None:
        """Its dated task keeps an entry of its own and is not repeated."""
        assert _described(
            _on_list(1, "Packing", list_id=50),
            _on_list(2, "Packing", list_id=50, due_date=TODAY + timedelta(days=1)),
            _on_list(3, "Packing", list_id=50),
        ) == [2, ("Packing", [1, 3])]

    def test_two_lists_for_one_journal_stay_apart(self) -> None:
        """And a later dated task follows both, in the card's order."""
        assert _described(
            _on_list(1, "Packing", list_id=50),
            _on_list(2, "Food", list_id=51),
            _on_list(3, "Packing", list_id=50),
            _on_list(4, "Chores", list_id=52, due_date=TODAY + timedelta(days=5)),
        ) == [("Packing", [1, 3]), ("Food", [2]), 4]

    def test_nothing_has_no_entries(self) -> None:
        assert briefing_entries(()) == []

    def test_a_list_entry_carries_the_journal_that_surfaced_it(self) -> None:
        (entry,) = briefing_entries((_on_list(1, "Packing", list_id=50),))

        assert isinstance(entry, SurfacedList)
        assert entry.journal == TRIP
