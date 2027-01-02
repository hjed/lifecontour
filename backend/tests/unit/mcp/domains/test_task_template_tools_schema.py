"""Unit tests for the task template MCP tools' schemas, as a client sees them."""

from typing import Any

from core_shared.models.tasks import RegenerationMode, TaskIcon, TaskListArchiveFilter
from fastmcp import Client, FastMCP

from app.api.common.identifiers import INT32_MAX
from app.mcp.domains.tasks.tools import register_task_tools


async def _tool(name: str) -> Any:
    mcp: FastMCP[None] = FastMCP(name="Test")
    register_task_tools(mcp)
    async with Client(mcp) as client:
        return {tool.name: tool for tool in await client.list_tools()}[name]


class TestGetTaskTemplate:
    async def test_it_takes_one_bounded_id(self) -> None:
        schema = (await _tool("get_task_template")).input_schema

        assert schema["required"] == ["template_id"]
        (template_id,) = schema["properties"].values()
        assert (template_id["minimum"], template_id["maximum"]) == (1, INT32_MAX)

    async def test_a_templates_task_has_nowhere_to_put_a_status_or_a_date(
        self,
    ) -> None:
        answer = (await _tool("get_task_template")).output_schema["properties"]

        assert set(answer["tasks"]["items"]["properties"]) == {
            "id",
            "text",
            "flagged",
            "icon",
            "contacts",
        }

    async def test_it_publishes_the_regeneration_modes(self) -> None:
        answer = (await _tool("get_task_template")).output_schema["properties"]
        series, _null = answer["attached_series"]["anyOf"]

        assert series["properties"]["regeneration_mode"]["enum"] == [
            mode.value for mode in RegenerationMode
        ]


class TestListTaskTemplates:
    async def test_it_offers_exactly_the_archived_filters(self) -> None:
        schema = (await _tool("list_task_templates")).input_schema

        (archived,) = schema["properties"].values()
        assert archived["enum"] == [each.value for each in TaskListArchiveFilter]
        assert archived["default"] == "active"


class TestCreateTaskTemplate:
    async def test_it_takes_a_name_and_an_icon_from_the_fixed_set(self) -> None:
        schema = (await _tool("create_task_template")).input_schema

        assert set(schema["properties"]) == {"name", "icon"}
        assert schema["required"] == ["name"]
        icon, _null = schema["properties"]["icon"]["anyOf"]
        assert icon["enum"] == [each.value for each in TaskIcon]
