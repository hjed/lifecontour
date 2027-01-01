"""Integration tests: ``set_task_status`` completes and reopens a recurring task.

The MCP twin of ``tests/integration/api/test_task_recurrence_endpoints.py``.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from core_shared.models.history import Provenance
from core_shared.models.tasks import NoDateRecurrence, SeriesRecurrence, TaskStatus
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from tests.integration.mcp.http_helpers import (
    extract_mcp_tool_error,
    extract_typed_tool_result,
    sessionless_mcp_headers,
    sessionless_mcp_request,
)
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


async def _complete(client: Any, task_id: int) -> str:
    return await _call(client, "set_task_status", task_id=task_id, status="done")


async def _reopen(client: Any, task_id: int) -> str:
    return await _call(client, "set_task_status", task_id=task_id, status="not_done")


async def _call(client: Any, tool: str, **arguments: Any) -> str:
    response = await client.post(
        "/mcp-server/mcp",
        json=sessionless_mcp_request(
            "tools/call",
            {"name": tool, "arguments": arguments},
        ),
        headers=sessionless_mcp_headers("tools/call", tool),
    )
    assert response.status_code == 200
    return str(response.text)


async def test_completing_leaves_the_next_copy_made_by_the_agent(
    authenticated_lifespan_client: Any, clean_database: AsyncConnection
) -> None:
    list_id = await seed_task_list_id(clean_database)
    task_id = await create_list_task(
        clean_database, task_list_id=list_id, recurrence=NoDateRecurrence()
    )

    async with authenticated_lifespan_client() as client:
        completed = extract_typed_tool_result(await _complete(client, task_id))

    assert (completed["id"], completed["status"]) == (task_id, "done")
    (copy,) = await SqlTaskRepository(clean_database).find_open_tasks_on_list(
        list_id, USER_ID
    )
    assert copy.recurrence_of_task_id == task_id
    (created,) = await task_events(clean_database, task_id=copy.id)
    assert created.payload["source"] == Provenance.MCP.value
    assert created.payload["changed_by"] == "mcp"


async def test_completing_in_a_series_until_it_runs_out(
    authenticated_lifespan_client: Any, clean_database: AsyncConnection
) -> None:
    """The first completion recurs into the last journal; the copy's says so."""
    tasks = SqlTaskRepository(clean_database)
    list_id = await seed_task_list_id(clean_database)
    series_id = await seed_series(clean_database)
    first, last = [
        await seed_member(
            clean_database,
            series_id,
            title="Weekly review",
            start=datetime(2026, 8, day, 9, 0, tzinfo=UTC),
        )
        for day in (1, 8)
    ]
    task_id = await create_list_task(
        clean_database,
        task_list_id=list_id,
        due_journal_id=first,
        recurrence=SeriesRecurrence(series_id=series_id),
    )

    async with authenticated_lifespan_client() as client:
        recurred = extract_typed_tool_result(await _complete(client, task_id))
        (copy,) = await tasks.find_open_tasks_on_list(list_id, USER_ID)
        assert copy.id is not None
        stopped = extract_typed_tool_result(await _complete(client, copy.id))
        read = extract_typed_tool_result(
            await _call(client, "get_task", task_id=copy.id)
        )

    assert copy.due_journal_id == last
    assert recurred["stopped_series_name"] is None
    assert stopped["stopped_series_name"] == "Weekly review"
    assert read["stopped_series_name"] == "Weekly review"
    assert await tasks.find_open_tasks_on_list(list_id, USER_ID) == []


async def test_another_users_recurring_task_is_not_found_and_leaves_no_copy(
    authenticated_lifespan_client: Any, clean_database: AsyncConnection
) -> None:
    list_id = await seed_task_list_id(clean_database, user_id=OTHER_USER_ID)
    task_id = await create_list_task(
        clean_database,
        task_list_id=list_id,
        recurrence=NoDateRecurrence(),
        user_id=OTHER_USER_ID,
    )

    async with authenticated_lifespan_client() as client:
        refused = extract_mcp_tool_error(await _complete(client, task_id))

    assert refused["error"] == "Not found"
    (only,) = await SqlTaskRepository(clean_database).find_open_tasks_on_list(
        list_id, OTHER_USER_ID
    )
    assert only.id == task_id


async def test_reopening_keeps_the_copy_and_only_it_recurs(
    authenticated_lifespan_client: Any, clean_database: AsyncConnection
) -> None:
    list_id = await seed_task_list_id(clean_database)
    task_id = await create_list_task(
        clean_database, task_list_id=list_id, recurrence=NoDateRecurrence()
    )

    async with authenticated_lifespan_client() as client:
        await _complete(client, task_id)
        reopened = extract_typed_tool_result(await _reopen(client, task_id))

    assert (reopened["id"], reopened["status"]) == (task_id, "not_done")
    original, copy = await SqlTaskRepository(clean_database).find_open_tasks_on_list(
        list_id, USER_ID
    )
    assert (original.id, original.recurrence) == (task_id, None)
    assert (copy.recurrence_of_task_id, copy.recurrence) == (
        task_id,
        NoDateRecurrence(),
    )


async def test_reopening_another_users_recurring_task_changes_nothing(
    authenticated_lifespan_client: Any, clean_database: AsyncConnection
) -> None:
    list_id = await seed_task_list_id(clean_database, user_id=OTHER_USER_ID)
    task_id = await create_list_task(
        clean_database,
        task_list_id=list_id,
        recurrence=NoDateRecurrence(),
        status=TaskStatus.DONE,
        user_id=OTHER_USER_ID,
    )

    async with authenticated_lifespan_client() as client:
        refused = extract_mcp_tool_error(await _reopen(client, task_id))

    assert refused["error"] == "Not found"
    theirs = await SqlTaskRepository(clean_database).find_by_id(task_id, OTHER_USER_ID)
    assert theirs is not None
    assert (theirs.status, theirs.recurrence) == (TaskStatus.DONE, NoDateRecurrence())
