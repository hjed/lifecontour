"""Unit tests for an upcoming task as ``list_upcoming_tasks`` hands it over."""

from __future__ import annotations

import datetime

import pytest
from core_shared.models.tasks import (
    TaskJournalRef,
    TaskListRef,
    TaskReadModel,
    build_task_read_model,
)

from app.mcp.domains.tasks.read_models import task_read_mcp, upcoming_task_mcp
from tests.unit.tasks.task_doubles import TASK_LIST_ID, make_list_task

pytestmark = pytest.mark.unit

TODAY = datetime.date(2026, 8, 11)
PACKING = TaskListRef(id=TASK_LIST_ID, name="Packing", icon=None, archived=False)
TRIP = TaskJournalRef(
    id=990,
    title="Hut trip",
    date=TODAY + datetime.timedelta(days=6),
    last_day=TODAY + datetime.timedelta(days=7),
    cancelled=False,
)


def list_model(
    *, due_date: datetime.date | None, list_journal: TaskJournalRef | None
) -> TaskReadModel:
    return build_task_read_model(
        task=make_list_task(due_date=due_date),
        creating_journal=None,
        due_journal=None,
        intermediate_journals=[],
        contacts=[],
        task_list=PACKING,
        today=TODAY,
        list_journal=list_journal,
    )


def test_a_surfaced_task_names_its_list_and_the_journal_that_surfaced_it() -> None:
    answer = upcoming_task_mcp(list_model(due_date=None, list_journal=TRIP))

    assert answer.task_list is not None
    assert answer.task_list.name == "Packing"
    assert answer.surfacing_journal is not None
    assert answer.surfacing_journal.model_dump() == {
        "id": 990,
        "title": "Hut trip",
        "date": TRIP.date,
        "cancelled": False,
    }


def test_a_dated_task_carries_null() -> None:
    answer = upcoming_task_mcp(list_model(due_date=TODAY, list_journal=TRIP))

    assert answer.surfacing_journal is None


def test_it_is_the_read_answer_with_one_field_more() -> None:
    model = list_model(due_date=None, list_journal=TRIP)

    answer = upcoming_task_mcp(model).model_dump()
    del answer["surfacing_journal"]

    assert answer == task_read_mcp(model).model_dump()
