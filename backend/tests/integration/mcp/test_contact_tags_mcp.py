"""Setting a contact's tags over MCP: names, nested paths and refusals (#2295)."""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.contact_seeding import seed_contact
from tests.integration.mcp.http_helpers import (
    call_mcp_tool,
    call_mcp_tool_error,
    post_mcp_tool,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest.fixture
async def contact_id(clean_database: AsyncConnection) -> int:
    return await seed_contact(clean_database, first_name="Ada", last_name="Lovelace")


def _tagging(contact_id: int, *tags: str) -> dict[str, Any]:
    return {"request": {"contact_id": contact_id, "tags": list(tags)}}


async def _tag_parents(client: Any) -> dict[str, str | None]:
    """Every tag's name, with its parent's name."""
    tags = (await call_mcp_tool(client, "list_contact_tags", {}))["tags"]
    names = {tag["id"]: tag["name"] for tag in tags}
    return {tag["name"]: names.get(tag["parent_id"]) for tag in tags}


async def test_a_path_assigns_the_nested_tag_and_reuses_it(
    authenticated_lifespan_client: Any, contact_id: int
) -> None:
    async with authenticated_lifespan_client() as client:
        first = await call_mcp_tool(
            client, "update_contact", _tagging(contact_id, "Family/Cousins")
        )
        second = await call_mcp_tool(
            client,
            "create_contact",
            {"request": {"first_name": "Mary", "tags": ["family/cousins"]}},
        )
        parents = await _tag_parents(client)

    assert first["tags"] == second["tags"] == ["Cousins"]
    assert parents == {"Family": None, "Cousins": "Family"}


@pytest.mark.parametrize(
    ("tags", "expected_parents"),
    [
        (["Cousins", "Family/Cousins"], {"Family": None, "Cousins": "Family"}),
        (
            ["Family/Cousins", "People/Family"],
            {"People": None, "Family": "People", "Cousins": "Family"},
        ),
    ],
)
async def test_paths_that_fit_one_hierarchy_are_accepted_in_any_order(
    authenticated_lifespan_client: Any,
    contact_id: int,
    tags: list[str],
    expected_parents: dict[str, str | None],
) -> None:
    async with authenticated_lifespan_client() as client:
        await call_mcp_tool(client, "update_contact", _tagging(contact_id, *tags))
        parents = await _tag_parents(client)

    assert parents == expected_parents


async def test_a_path_to_a_tag_that_lives_elsewhere_is_refused_and_writes_nothing(
    authenticated_lifespan_client: Any, contact_id: int
) -> None:
    async with authenticated_lifespan_client() as client:
        await call_mcp_tool(client, "update_contact", _tagging(contact_id, "Cousins"))
        refusal = await call_mcp_tool_error(
            client, "update_contact", _tagging(contact_id, "Family/Cousins")
        )
        contact = await call_mcp_tool(client, "get_contact", {"contact_id": contact_id})
        parents = await _tag_parents(client)

    assert refusal["field"] == "tags"
    assert "'Cousins' already exists at the top level" in refusal["message"]
    assert contact["tags"] == ["Cousins"]
    assert parents == {"Cousins": None}


@pytest.mark.parametrize("name", ["Book Club", "Café", "Family/Second Cousins", "A//B"])
async def test_an_invalid_name_is_refused_against_tags(
    authenticated_lifespan_client: Any,
    clean_database: AsyncConnection,
    contact_id: int,
    name: str,
) -> None:
    async with authenticated_lifespan_client() as client:
        refusal = await call_mcp_tool_error(
            client, "update_contact", _tagging(contact_id, name)
        )

    assert refusal["field"] == "tags"
    stored = await clean_database.execute(text("SELECT COUNT(*) FROM tags"))
    assert stored.scalar_one() == 0


async def test_too_many_tags_are_refused_with_the_limit(
    authenticated_lifespan_client: Any, contact_id: int
) -> None:
    async with authenticated_lifespan_client() as client:
        response = await post_mcp_tool(
            client,
            "update_contact",
            _tagging(contact_id, *(f"tag{number}" for number in range(26))),
        )

    [content] = response.json()["result"]["content"]
    assert "request.tags" in content["text"]
    assert "at most 25 items" in content["text"]
