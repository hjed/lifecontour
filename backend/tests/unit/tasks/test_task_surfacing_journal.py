"""Which journal, if any, surfaces an undated task through its list.

A list may be associated with one journal, and that is the only way an undated
task reaches the dashboard. These cases pin the verdict the read model carries;
whether the journal is inside the window asked for is the selection's, in
``test_task_upcoming_window.py``.
"""

import datetime

import pytest
from core_shared.models.tasks import (
    TaskJournalRef,
    TaskListRef,
    TaskReadModel,
    TaskStatus,
    build_task_read_model,
)

from tests.unit.tasks.task_doubles import (
    DUE_JOURNAL_ID,
    TASK_LIST_ID,
    make_list_task,
    make_task,
)

pytestmark = pytest.mark.unit

TODAY = datetime.date(2026, 8, 11)
TRIP_ID = 700


def days(n: int) -> datetime.date:
    """The day ``n`` days from ``TODAY`` (negative for the past)."""
    return TODAY + datetime.timedelta(days=n)


def journal(
    first: int, last: int | None = None, *, id: int = TRIP_ID, cancelled: bool = False
) -> TaskJournalRef:
    """A journal by the offsets of its first and last day from today."""
    return TaskJournalRef(
        id=id,
        title="Weekend trip",
        date=days(first),
        last_day=days(first if last is None else last),
        cancelled=cancelled,
    )


def build(
    list_journal: TaskJournalRef | None,
    *,
    due_date: datetime.date | None = None,
    due_journal: TaskJournalRef | None = None,
    status: TaskStatus = TaskStatus.NOT_DONE,
    archived: bool = False,
) -> TaskReadModel:
    """A list task's model, undated unless a case dates it."""
    return build_task_read_model(
        task=make_list_task(
            status,
            due_date=due_date,
            due_journal_id=None if due_journal is None else due_journal.id,
        ),
        creating_journal=None,
        due_journal=due_journal,
        intermediate_journals=[],
        contacts=[],
        task_list=TaskListRef(
            id=TASK_LIST_ID, name="Packing", icon=None, archived=archived
        ),
        today=TODAY,
        list_journal=list_journal,
    )


@pytest.mark.parametrize(
    "trip",
    [
        pytest.param(journal(0), id="today"),
        pytest.param(journal(5), id="ahead"),
        pytest.param(journal(-1, 1), id="under-way"),
        pytest.param(journal(-3, 0), id="on-its-last-day"),
    ],
)
def test_a_live_journal_surfaces_its_lists_undated_task(trip: TaskJournalRef) -> None:
    """Until its last day has ended, and without dating the task."""
    model = build(trip)

    assert model.surfacing_journal is trip
    assert model.due() is None
    assert model.overdue is False
    assert model.lapsed is False


@pytest.mark.parametrize(
    "list_journal",
    [
        pytest.param(None, id="unassociated"),
        pytest.param(journal(-3, -1), id="ended-yesterday"),
        pytest.param(journal(2, cancelled=True), id="cancelled-ahead"),
        pytest.param(journal(-1, 1, cancelled=True), id="cancelled-under-way"),
    ],
)
def test_no_live_journal_surfaces_nothing(list_journal: TaskJournalRef | None) -> None:
    assert build(list_journal).surfacing_journal is None


@pytest.mark.parametrize("status", [TaskStatus.DONE, TaskStatus.CANCELLED])
def test_a_closed_task_is_not_surfaced(status: TaskStatus) -> None:
    assert build(journal(2), status=status).surfacing_journal is None


def test_a_task_on_an_archived_list_is_not_surfaced() -> None:
    assert build(journal(2), archived=True).surfacing_journal is None


@pytest.mark.parametrize("due_in", [-2, 0, 30])
def test_a_task_with_a_due_date_is_not_surfaced(due_in: int) -> None:
    """It keeps its own date, overdue or beyond the window included."""
    assert build(journal(2), due_date=days(due_in)).surfacing_journal is None


def test_a_task_with_a_live_due_journal_is_not_surfaced() -> None:
    model = build(journal(2), due_journal=journal(4, id=DUE_JOURNAL_ID))

    assert model.surfacing_journal is None


def test_a_cancelled_due_journal_leaves_the_task_to_its_lists_journal() -> None:
    """Undated while that journal stays cancelled, so the list's surfaces it."""
    trip = journal(2)

    model = build(trip, due_journal=journal(4, id=DUE_JOURNAL_ID, cancelled=True))

    assert model.surfacing_journal is trip


def test_a_cancelled_journal_in_both_roles_surfaces_nothing() -> None:
    cancelled = journal(2, cancelled=True)

    assert build(cancelled, due_journal=cancelled).surfacing_journal is None


def test_a_journal_only_task_is_never_surfaced() -> None:
    """A cancelled due journal lapses it; it has no list to surface through."""
    cancelled = journal(2, id=DUE_JOURNAL_ID, cancelled=True)

    model = build_task_read_model(
        task=make_task(),
        creating_journal=journal(-5, id=11),
        due_journal=cancelled,
        intermediate_journals=[],
        contacts=[],
        task_list=None,
        today=TODAY,
        list_journal=journal(2),
    )

    assert model.lapsed is True
    assert model.surfacing_journal is None
