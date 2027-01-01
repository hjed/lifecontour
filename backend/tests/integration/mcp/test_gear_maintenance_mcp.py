"""MCP tools read and write every gear item of a GEAR_MAINTENANCE journal."""

from collections.abc import Callable
from typing import Any

import pytest

from tests.integration.mcp.http_helpers import call_mcp_tool, call_mcp_tool_error


async def _gear_items(client: Any, *names: str) -> list[str]:
    created = [
        await call_mcp_tool(client, "create_gear_item", {"name": name})
        for name in names
    ]
    return [str(item["id"]) for item in created]


async def _maintenance_journal(client: Any, gear: dict[str, Any]) -> dict[str, Any]:
    created: dict[str, Any] = await call_mcp_tool(
        client,
        "create_journal_entry",
        {
            "request": {
                "title": "Season check",
                "content": "",
                "event_date_range": {"start": "2025-04-09", "end": "2025-04-09"},
                "types": ["GEAR_MAINTENANCE"],
                "type_data": {
                    "GEAR_MAINTENANCE": {
                        "maintenance_type": "routine inspection",
                        **gear,
                    }
                },
            }
        },
    )
    assert "error" not in created, created
    return created


def _update(journal_id: int, attrs: dict[str, Any]) -> dict[str, Any]:
    return {
        "journal_id": journal_id,
        "request": {"type_data": {"GEAR_MAINTENANCE": attrs}},
    }


async def _listed(client: Any, journal_id: int) -> list[str]:
    journal = await call_mcp_tool(client, "get_journal", {"journal_id": journal_id})
    listed: list[str] = journal["type_data"]["gear_maintenance"]["gear_item_ids"]
    return listed


@pytest.mark.asyncio
async def test_items_are_created_added_and_removed(
    authenticated_lifespan_client: Callable[[], Any],
) -> None:
    async with authenticated_lifespan_client() as client:
        rope, harness, helmet = await _gear_items(client, "Rope", "Harness", "Helmet")
        created = await _maintenance_journal(client, {"gear_item_ids": [rope, harness]})
        assert await _listed(client, created["id"]) == [rope, harness]

        await call_mcp_tool(
            client,
            "update_journal_entry",
            _update(
                created["id"],
                {"add_gear_item_ids": [helmet], "remove_gear_item_ids": [rope]},
            ),
        )

        assert await _listed(client, created["id"]) == [harness, helmet]


@pytest.mark.asyncio
async def test_what_was_read_can_be_written_back(
    authenticated_lifespan_client: Callable[[], Any],
) -> None:
    async with authenticated_lifespan_client() as client:
        gear = await _gear_items(client, "Rope", "Harness")
        created = await _maintenance_journal(client, {"gear_item_ids": gear})
        read = await call_mcp_tool(client, "get_journal", {"journal_id": created["id"]})

        updated = await call_mcp_tool(
            client,
            "update_journal_entry",
            _update(created["id"], read["type_data"]["gear_maintenance"]),
        )

        assert updated["type_data"]["gear_maintenance"]["gear_item_ids"] == gear


@pytest.mark.asyncio
async def test_the_last_item_cannot_be_removed(
    authenticated_lifespan_client: Callable[[], Any],
) -> None:
    async with authenticated_lifespan_client() as client:
        [rope] = await _gear_items(client, "Rope")
        created = await _maintenance_journal(client, {"gear_item_id": rope})

        error = await call_mcp_tool_error(
            client,
            "update_journal_entry",
            _update(created["id"], {"remove_gear_item_ids": [rope]}),
        )

        assert "gear_item_ids" in str(error)
        assert await _listed(client, created["id"]) == [rope]
