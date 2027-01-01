"""Integration tests: the task list tools, met with a template.

The MCP half of ``tests/integration/api/test_template_list_endpoints.py``: the
read tools answer a template as a missing list, and the tools that would put a
task on it say that it is a template.
"""

from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.mcp.http_helpers import (
    extract_mcp_tool_error,
    sessionless_mcp_headers,
    sessionless_mcp_request,
)
from tests.integration.tasks.task_seeding import (
    SeededTemplate,
    create_list_task,
    seed_task_list_id,
    seed_template,
)

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def template(clean_database: AsyncConnection) -> SeededTemplate:
    return await seed_template(clean_database)


async def _refused(client: Any, tool: str, **arguments: Any) -> dict[str, Any]:
    response = await client.post(
        "/mcp-server/mcp",
        json=sessionless_mcp_request(
            "tools/call", {"name": tool, "arguments": arguments}
        ),
        headers=sessionless_mcp_headers("tools/call", tool),
    )
    assert response.status_code == 200
    return extract_mcp_tool_error(response.text)


@pytest.mark.parametrize("tool", ["get_task_list", "list_task_list_tasks"])
async def test_reading_a_template_says_what_a_missing_list_does(
    authenticated_lifespan_client: Any, template: SeededTemplate, tool: str
) -> None:
    missing_id = template.task_list_id + 1000

    async with authenticated_lifespan_client() as client:
        refusal = await _refused(client, tool, task_list_id=template.task_list_id)
        missing = await _refused(client, tool, task_list_id=missing_id)

    assert refusal["error"] == missing["error"]
    assert refusal["message"] == missing["message"].replace(
        str(missing_id), str(template.task_list_id)
    )


async def test_creating_a_task_on_a_template_is_refused(
    authenticated_lifespan_client: Any, template: SeededTemplate
) -> None:
    async with authenticated_lifespan_client() as client:
        refusal = await _refused(
            client,
            "create_task",
            text="pack the stove",
            task_list_id=template.task_list_id,
        )

    assert refusal["error"] == "Task error"
    assert "template" in refusal["message"]


async def test_moving_a_task_onto_a_template_is_refused(
    authenticated_lifespan_client: Any,
    clean_database: AsyncConnection,
    template: SeededTemplate,
) -> None:
    list_id = await seed_task_list_id(clean_database)
    task_id = await create_list_task(clean_database, task_list_id=list_id)

    async with authenticated_lifespan_client() as client:
        refusal = await _refused(
            client,
            "move_task_to_list",
            task_id=task_id,
            task_list_id=template.task_list_id,
        )

    assert refusal["error"] == "Task error"
    assert "template" in refusal["message"]
