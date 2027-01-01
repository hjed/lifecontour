"""Integration tests: ticking and un-ticking a recurring task through
``PATCH /api/tasks/{id}``.

The one request every checkbox in the web app sends — the list page's, the
dashboard's and the journal page's. What the copy holds is proved in
``tests/integration/tasks/test_task_service_recurrence_integration.py``; this
file is about the request reaching it, and the answer staying the task named.
"""

from datetime import UTC, datetime

import pytest
from core_shared.models.history import Provenance
from core_shared.models.tasks import NoDateRecurrence, SeriesRecurrence, TaskStatus
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from tests.integration.series_merge_seeding import seed_member
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    USER_ID,
    create_list_task,
    seed_series,
    seed_task_list_id,
    task_events,
)

pytestmark = pytest.mark.integration


async def _complete(client: AsyncClient, task_id: int, **attributes: str) -> Response:
    return await _patch(client, task_id, status="done", **attributes)


async def _patch(client: AsyncClient, task_id: int, **attributes: str) -> Response:
    return await client.patch(
        f"/api/tasks/{task_id}",
        json={
            "data": {
                "type": "tasks",
                "id": str(task_id),
                "attributes": attributes,
            }
        },
    )


@pytest.mark.parametrize(
    ("attributes", "text"),
    [({}, "pack the head torch"), ({"text": "pack both"}, "pack both")],
)
async def test_completing_leaves_the_next_copy_made_in_the_ui(
    authenticated_client: AsyncClient,
    async_connection: AsyncConnection,
    task_repository: SqlTaskRepository,
    attributes: dict[str, str],
    text: str,
) -> None:
    list_id = await seed_task_list_id(async_connection)
    task_id = await create_list_task(
        async_connection, task_list_id=list_id, recurrence=NoDateRecurrence()
    )

    response = await _complete(authenticated_client, task_id, **attributes)

    assert response.status_code == 200
    assert response.json()["data"]["id"] == str(task_id)
    assert response.json()["data"]["attributes"]["status"] == "done"

    (copy,) = await task_repository.find_open_tasks_on_list(list_id, USER_ID)
    assert (copy.recurrence_of_task_id, copy.text) == (task_id, text)
    (created,) = await task_events(async_connection, task_id=copy.id)
    assert created.payload["source"] == Provenance.UI.value
    assert created.payload["changed_by"] == "ui"


async def test_completing_in_a_series_until_it_runs_out(
    authenticated_client: AsyncClient,
    async_connection: AsyncConnection,
    task_repository: SqlTaskRepository,
) -> None:
    """The first completion recurs into the last journal; the copy's says so."""
    list_id = await seed_task_list_id(async_connection)
    series_id = await seed_series(async_connection)
    first, last = [
        await seed_member(
            async_connection,
            series_id,
            title="Weekly review",
            start=datetime(2026, 8, day, 9, 0, tzinfo=UTC),
        )
        for day in (1, 8)
    ]
    task_id = await create_list_task(
        async_connection,
        task_list_id=list_id,
        due_journal_id=first,
        recurrence=SeriesRecurrence(series_id=series_id),
    )

    recurred = await _complete(authenticated_client, task_id)
    (copy,) = await task_repository.find_open_tasks_on_list(list_id, USER_ID)
    assert copy.id is not None
    stopped = await _complete(authenticated_client, copy.id)
    read = await authenticated_client.get(f"/api/tasks/{copy.id}")

    assert copy.due_journal_id == last
    assert recurred.json()["data"]["attributes"]["stopped_series_name"] is None
    for answer in (stopped, read):
        assert answer.status_code == 200
        attributes = answer.json()["data"]["attributes"]
        assert attributes["stopped_series_name"] == "Weekly review"
    assert await task_repository.find_open_tasks_on_list(list_id, USER_ID) == []


async def test_another_users_recurring_task_is_not_found_and_leaves_no_copy(
    authenticated_client: AsyncClient,
    async_connection: AsyncConnection,
    task_repository: SqlTaskRepository,
) -> None:
    list_id = await seed_task_list_id(async_connection, user_id=OTHER_USER_ID)
    task_id = await create_list_task(
        async_connection,
        task_list_id=list_id,
        recurrence=NoDateRecurrence(),
        user_id=OTHER_USER_ID,
    )

    response = await _complete(authenticated_client, task_id)

    assert response.status_code == 404

    (only,) = await task_repository.find_open_tasks_on_list(list_id, OTHER_USER_ID)
    assert only.id == task_id


async def test_reopening_keeps_the_copy_and_only_it_recurs(
    authenticated_client: AsyncClient,
    async_connection: AsyncConnection,
    task_repository: SqlTaskRepository,
) -> None:
    list_id = await seed_task_list_id(async_connection)
    task_id = await create_list_task(
        async_connection, task_list_id=list_id, recurrence=NoDateRecurrence()
    )
    await _complete(authenticated_client, task_id)

    response = await _patch(authenticated_client, task_id, status="not_done")

    assert response.status_code == 200
    assert response.json()["data"]["id"] == str(task_id)
    assert response.json()["data"]["attributes"]["status"] == "not_done"
    original, copy = await task_repository.find_open_tasks_on_list(list_id, USER_ID)
    assert (original.id, original.recurrence) == (task_id, None)
    assert (copy.recurrence_of_task_id, copy.recurrence) == (
        task_id,
        NoDateRecurrence(),
    )


async def test_reopening_another_users_recurring_task_changes_nothing(
    authenticated_client: AsyncClient,
    async_connection: AsyncConnection,
    task_repository: SqlTaskRepository,
) -> None:
    list_id = await seed_task_list_id(async_connection, user_id=OTHER_USER_ID)
    task_id = await create_list_task(
        async_connection,
        task_list_id=list_id,
        recurrence=NoDateRecurrence(),
        status=TaskStatus.DONE,
        user_id=OTHER_USER_ID,
    )

    response = await _patch(authenticated_client, task_id, status="not_done")

    assert response.status_code == 404
    theirs = await task_repository.find_by_id(task_id, OTHER_USER_ID)
    assert theirs is not None
    assert (theirs.status, theirs.recurrence) == (TaskStatus.DONE, NoDateRecurrence())
