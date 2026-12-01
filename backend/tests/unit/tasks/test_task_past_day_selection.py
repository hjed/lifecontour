"""Which of the tasks due on a past day its summary tells.

``select_tasks_due_on_past_day`` is pure: it reads only what a
``TaskReadModel`` carries. Every task due in the day's journals, or due on the
day by date, is told in whatever status it now stands — except a task on an
archived list, which the daily summary never shows, and a list task whose due
journal is cancelled, which is undated while it stays cancelled.
"""

import datetime

import pytest
from core_shared.models.tasks import (
    LapseReason,
    Task,
    TaskStatus,
    select_tasks_due_on_past_day,
)
from core_shared.models.tasks.read_model import (
    TaskJournalRef,
    TaskListRef,
    TaskReadModel,
    build_task_read_model,
)

pytestmark = pytest.mark.unit

TODAY = datetime.date(2026, 4, 27)
THE_DAY = datetime.date(2026, 4, 25)
LIST_ID = 50


def _journal(*, cancelled: bool = False) -> TaskJournalRef:
    return TaskJournalRef(
        id=700, title="Site visit", date=THE_DAY, last_day=THE_DAY, cancelled=cancelled
    )


def _journal_only(
    task_id: int,
    *,
    status: TaskStatus = TaskStatus.NOT_DONE,
    cancelled: bool = False,
) -> TaskReadModel:
    due = _journal(cancelled=cancelled)
    return build_task_read_model(
        task=Task(
            id=task_id,
            user_id="user123",
            text=f"journal task {task_id}",
            creating_journal_id=1,
            due_journal_id=due.id,
            status=status,
        ),
        creating_journal=TaskJournalRef(
            id=1, title="arose", date=THE_DAY, last_day=THE_DAY, cancelled=False
        ),
        due_journal=due,
        intermediate_journals=[],
        contacts=(),
        task_list=None,
        today=TODAY,
    )


def _on_a_list(
    task_id: int,
    *,
    due_date: datetime.date | None = None,
    due_journal: TaskJournalRef | None = None,
    status: TaskStatus = TaskStatus.NOT_DONE,
    archived: bool = False,
) -> TaskReadModel:
    return build_task_read_model(
        task=Task(
            id=task_id,
            user_id="user123",
            text=f"list task {task_id}",
            task_list_id=LIST_ID,
            position=0,
            due_date=due_date,
            due_journal_id=None if due_journal is None else due_journal.id,
            status=status,
        ),
        creating_journal=None,
        due_journal=due_journal,
        intermediate_journals=[],
        contacts=(),
        task_list=TaskListRef(id=LIST_ID, name="Chores", icon=None, archived=archived),
        today=TODAY,
    )


def _ids(models: list[TaskReadModel]) -> list[int | None]:
    return [model.task.id for model in models]


class TestEveryOutcomeIsTold:
    """A past day reports how each commitment resolved, so no status is dropped."""

    @pytest.mark.parametrize("status", list(TaskStatus))
    def test_a_journal_only_task_in_any_status(self, status: TaskStatus) -> None:
        model = _journal_only(1, status=status)

        assert select_tasks_due_on_past_day([model]) == [model]

    def test_a_journal_only_task_lapsed_by_a_cancelled_journal(self) -> None:
        """Its outcome is the news: the meeting it was owed in was called off."""
        model = _journal_only(1, cancelled=True)
        assert model.lapse_reason is LapseReason.DUE_JOURNAL_CANCELLED

        assert select_tasks_due_on_past_day([model]) == [model]

    @pytest.mark.parametrize("status", list(TaskStatus))
    def test_a_list_task_due_that_day_by_date(self, status: TaskStatus) -> None:
        model = _on_a_list(1, due_date=THE_DAY, status=status)

        assert select_tasks_due_on_past_day([model]) == [model]

    @pytest.mark.parametrize("status", list(TaskStatus))
    def test_a_list_task_due_in_the_days_journal(self, status: TaskStatus) -> None:
        model = _on_a_list(1, due_journal=_journal(), status=status)

        assert select_tasks_due_on_past_day([model]) == [model]


class TestWhatThePastDayLeavesOut:
    """The summary's exclusions, which are not about status."""

    @pytest.mark.parametrize(
        "model",
        [
            _on_a_list(1, due_date=THE_DAY, archived=True),
            _on_a_list(1, due_journal=_journal(), archived=True),
        ],
        ids=["by-date", "in-a-journal"],
    )
    def test_a_task_on_an_archived_list(self, model: TaskReadModel) -> None:
        assert select_tasks_due_on_past_day([model]) == []

    def test_a_list_task_whose_due_journal_is_cancelled(self) -> None:
        """Undated while its journal stays cancelled, so not due that day."""
        model = _on_a_list(1, due_journal=_journal(cancelled=True))

        assert select_tasks_due_on_past_day([model]) == []


def test_the_order_given_is_kept() -> None:
    """The read already ordered the day; a second ordering could disagree."""
    models = [
        _on_a_list(3, due_date=THE_DAY),
        _journal_only(1),
        _on_a_list(4, due_date=THE_DAY, archived=True),
        _on_a_list(2, due_journal=_journal()),
    ]

    assert _ids(select_tasks_due_on_past_day(models)) == [3, 1, 2]
