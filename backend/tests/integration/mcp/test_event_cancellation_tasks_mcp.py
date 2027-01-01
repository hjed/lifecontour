"""Cancelling or restoring an event over MCP, and the recurring task due in it."""

from typing import Any

import pytest
import pytest_asyncio
from core_shared.models.history import Provenance
from core_shared.models.journals import EventState
from core_shared.models.tasks import TaskStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.mcp.http_helpers import call_mcp_tool, call_mcp_tool_error
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    USER_ID,
    seed_task_list_id,
    task_events,
)
from tests.integration.tasks.weekly_series_seeding import (
    Row,
    Weekly,
    routine,
    seed_weekly,
    set_event_state,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CARRIED_ON = [
    Row(TaskStatus.CANCELLED, 0, True),
    Row(TaskStatus.NOT_DONE, 1, True),
]
RESTORED = [
    Row(TaskStatus.NOT_DONE, 0, False),
    Row(TaskStatus.NOT_DONE, 1, True),
]
CANCEL: dict[str, Any] = {"type_data": {"event": {"event_state": "cancelled"}}}


async def _seed_event_series(conn: AsyncConnection, user_id: str = USER_ID) -> Weekly:
    weekly = await seed_weekly(
        conn, await seed_task_list_id(conn, user_id=user_id), user_id=user_id
    )
    await set_event_state(
        conn, weekly.journals[0], EventState.CONFIRMED, user_id=user_id
    )
    return weekly


@pytest_asyncio.fixture
async def weekly(clean_database: AsyncConnection) -> Weekly:
    return await _seed_event_series(clean_database)


async def _update(client: Any, weekly: Weekly, request: dict[str, Any]) -> None:
    await call_mcp_tool(
        client,
        "update_journal_entry",
        {"journal_id": weekly.journals[0], "request": request},
    )


async def test_cancelling_the_event_cancels_its_task_as_the_agent(
    authenticated_lifespan_client: Any, clean_database: AsyncConnection, weekly: Weekly
) -> None:
    async with authenticated_lifespan_client() as client:
        await _update(client, weekly, CANCEL)

    assert await routine(clean_database, weekly) == CARRIED_ON
    events = await task_events(clean_database)
    assert len(events) == len(CARRIED_ON)
    for event in events:
        assert event.payload["source"] == Provenance.MCP.value
        assert event.payload["changed_by"] == "mcp"


@pytest.mark.parametrize("types", [["NOTE"], ["EVENT"]])
async def test_replacing_a_cancelled_events_types_restores_its_task(
    authenticated_lifespan_client: Any,
    clean_database: AsyncConnection,
    weekly: Weekly,
    types: list[str],
) -> None:
    """Keeping EVENT rebuilds the event without its state, so it is live again."""
    calendar_id = await clean_database.scalar(
        text("SELECT calendar_id FROM journal_calendar_info WHERE journal_id = :id"),
        {"id": weekly.journals[0]},
    )
    async with authenticated_lifespan_client() as client:
        await _update(client, weekly, CANCEL)
        await _update(
            client,
            weekly,
            {
                "types": types,
                "type_data": {"event": {"calendar_id": str(calendar_id)}},
            },
        )

    assert await routine(clean_database, weekly) == RESTORED


async def test_another_users_event_cannot_be_cancelled(
    authenticated_lifespan_client: Any, clean_database: AsyncConnection
) -> None:
    theirs = await _seed_event_series(clean_database, OTHER_USER_ID)

    async with authenticated_lifespan_client() as client:
        payload = await call_mcp_tool_error(
            client,
            "update_journal_entry",
            {"journal_id": theirs.journals[0], "request": CANCEL},
        )

    assert "error" in payload
    assert await routine(clean_database, theirs) == [Row(TaskStatus.NOT_DONE, 0, True)]
