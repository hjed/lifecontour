"""Integration tests: the task list tools, met with an instance list.

The MCP half of
``tests/integration/api/test_timely_instance_list_endpoints.py``.
"""

from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from tests.integration.mcp.http_helpers import (
    extract_typed_tool_result,
    sessionless_mcp_headers,
    sessionless_mcp_request,
)
from tests.integration.tasks.task_seeding import SeededCopies, seed_copies

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def copies(clean_database: AsyncConnection) -> SeededCopies:
    return await seed_copies(clean_database, SqlJournalRepository(clean_database))


async def _call(client: Any, tool: str, **arguments: Any) -> dict[str, Any]:
    response = await client.post(
        "/mcp-server/mcp",
        json=sessionless_mcp_request(
            "tools/call", {"name": tool, "arguments": arguments}
        ),
        headers=sessionless_mcp_headers("tools/call", tool),
    )
    assert response.status_code == 200
    return extract_typed_tool_result(response.text)


async def _list_ids(client: Any, tool: str, **arguments: Any) -> list[int]:
    result = await _call(client, tool, **arguments)
    return [int(task_list["id"]) for task_list in result["lists"]]


async def test_the_default_listing_returns_the_timely_one_only(
    authenticated_lifespan_client: Any, copies: SeededCopies
) -> None:
    async with authenticated_lifespan_client() as client:
        listed = await _list_ids(client, "list_task_lists")
        everything = await _list_ids(client, "list_task_lists", archived="all")

    assert listed == [copies.timely_id]
    assert everything == [copies.hidden_id, copies.timely_id]


async def test_next_copies_are_returned_when_asked_for(
    authenticated_lifespan_client: Any, copies: SeededCopies
) -> None:
    async with authenticated_lifespan_client() as client:
        listed = await _list_ids(client, "list_task_lists", include_next_copies=True)

    assert listed == [copies.hidden_id, copies.timely_id]


async def test_a_move_answers_the_listing(
    authenticated_lifespan_client: Any, copies: SeededCopies
) -> None:
    async with authenticated_lifespan_client() as client:
        moved = await _list_ids(
            client, "move_task_list", task_list_id=copies.timely_id, index=0
        )

    assert moved == [copies.timely_id]


async def test_a_hidden_one_is_still_on_its_journal(
    authenticated_lifespan_client: Any, copies: SeededCopies
) -> None:
    async with authenticated_lifespan_client() as client:
        on_journal = await _call(
            client, "list_journal_task_lists", journal_id=copies.hidden_journal_id
        )

    assert [each["task_list"]["id"] for each in on_journal["task_lists"]] == [
        copies.hidden_id
    ]
