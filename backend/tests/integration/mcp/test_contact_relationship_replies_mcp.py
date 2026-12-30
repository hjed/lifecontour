"""Every MCP reply about a contact shows its relationships as the database has them.

``update_contact`` used to answer with an empty relationship list whatever the
contact had, and the search tools repeated the search index, which is updated
after the write (#2295).
"""

from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.contact_seeding import seed_contact
from tests.integration.mcp.http_helpers import call_mcp_tool

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ADA_SEES_MARY = "Parent: Mary Shelley"
MARY_SEES_ADA = "Child: Ada Lovelace"


@pytest.fixture
async def ada(clean_database: AsyncConnection) -> int:
    return await seed_contact(clean_database, first_name="Ada", last_name="Lovelace")


@pytest.fixture
async def mary(clean_database: AsyncConnection) -> int:
    return await seed_contact(clean_database, first_name="Mary", last_name="Shelley")


async def _relate(client: Any, contact_id: int, target_id: int) -> int:
    """Record that the target is the contact's parent; return the relationship id."""
    created = await call_mcp_tool(
        client,
        "add_contact_relationship",
        {
            "request": {
                "contact_id": contact_id,
                "target_contact_id": target_id,
                "relationship_type": "parent",
            }
        },
    )
    return int(created["id"])


async def _update_reply(client: Any, contact_id: int) -> dict[str, Any]:
    return await call_mcp_tool(
        client,
        "update_contact",
        {"request": {"contact_id": contact_id, "company": "Analytical Engines"}},
    )


async def _only_hit(client: Any, tool: str, arguments: dict[str, Any]) -> Any:
    found = await call_mcp_tool(client, tool, arguments)
    [hit] = found["results"]
    return hit


class TestUpdateContactReply:
    async def test_shows_an_added_relationship_from_both_sides(
        self, authenticated_lifespan_client: Any, ada: int, mary: int
    ) -> None:
        async with authenticated_lifespan_client() as client:
            await _relate(client, ada, mary)

            ada_reply = await _update_reply(client, ada)
            mary_reply = await _update_reply(client, mary)

        assert ada_reply["relationships"] == [ADA_SEES_MARY]
        assert mary_reply["relationships"] == [MARY_SEES_ADA]
        assert ADA_SEES_MARY in ada_reply["summary"]

    async def test_shows_a_changed_relationship(
        self, authenticated_lifespan_client: Any, ada: int, mary: int
    ) -> None:
        async with authenticated_lifespan_client() as client:
            relationship_id = await _relate(client, ada, mary)
            await call_mcp_tool(
                client,
                "update_contact_relationship",
                {
                    "request": {
                        "contact_id": ada,
                        "relationship_id": relationship_id,
                        "relationship_type": "sibling",
                    }
                },
            )

            reply = await _update_reply(client, mary)

        assert reply["relationships"] == ["Sibling: Ada Lovelace"]

    async def test_drops_only_the_removed_relationship(
        self,
        authenticated_lifespan_client: Any,
        clean_database: AsyncConnection,
        ada: int,
        mary: int,
    ) -> None:
        byron = await seed_contact(
            clean_database, first_name="George", last_name="Byron"
        )
        async with authenticated_lifespan_client() as client:
            relationship_id = await _relate(client, ada, mary)
            await _relate(client, ada, byron)
            await call_mcp_tool(
                client,
                "remove_contact_relationship",
                {"contact_id": ada, "relationship_id": relationship_id},
            )

            reply = await _update_reply(client, ada)

        assert reply["relationships"] == ["Parent: George Byron"]

    async def test_keeps_the_interaction_summary(
        self,
        authenticated_lifespan_client: Any,
        clean_database: AsyncConnection,
        ada: int,
    ) -> None:
        await clean_database.execute(
            text(
                "INSERT INTO contact_summaries (contact_id, status, summary_text) "
                "VALUES (:id, 'generated', 'Met over tea.')"
            ),
            {"id": ada},
        )

        async with authenticated_lifespan_client() as client:
            reply = await _update_reply(client, ada)

        assert reply["interaction_summary"] == "Met over tea."


class TestSearchReplies:
    """The hit is indexed first, so it is stale once the relationship changes."""

    @pytest.mark.parametrize("tool", ["search_contacts", "global_search"])
    async def test_shows_a_relationship_added_since_indexing(
        self,
        index_contact: Callable[[int], Awaitable[None]],
        authenticated_lifespan_client: Any,
        ada: int,
        mary: int,
        tool: str,
    ) -> None:
        await index_contact(ada)
        arguments: dict[str, Any] = {"query": "Lovelace"}
        if tool == "global_search":
            arguments["entity_types"] = ["contact"]

        async with authenticated_lifespan_client() as client:
            await _relate(client, ada, mary)
            hit = await _only_hit(client, tool, arguments)

        assert hit["relationships"] == [ADA_SEES_MARY]
        assert ADA_SEES_MARY in hit["summary"]

    async def test_drops_a_relationship_removed_since_indexing(
        self,
        index_contact: Callable[[int], Awaitable[None]],
        authenticated_lifespan_client: Any,
        ada: int,
        mary: int,
    ) -> None:
        async with authenticated_lifespan_client() as client:
            relationship_id = await _relate(client, ada, mary)
            await index_contact(ada)
            await call_mcp_tool(
                client,
                "remove_contact_relationship",
                {"contact_id": ada, "relationship_id": relationship_id},
            )
            hit = await _only_hit(client, "search_contacts", {"query": "Lovelace"})

        assert hit["relationships"] == []
        assert "Shelley" not in str(hit)

    async def test_a_journal_does_not_borrow_the_contact_with_its_id(
        self,
        index_contact: Callable[[int], Awaitable[None]],
        index_journal: Callable[[int], Awaitable[None]],
        authenticated_lifespan_client: Any,
        clean_database: AsyncConnection,
        ada: int,
        mary: int,
    ) -> None:
        await clean_database.execute(
            text(
                "INSERT INTO journals (id, user_id, title, content, "
                "event_date_range_start, event_date_range_end) "
                "SELECT id, user_id, 'Lovelace lecture', '', NOW(), NOW() "
                "FROM contacts WHERE id = :id"
            ),
            {"id": ada},
        )
        await index_contact(ada)
        await index_journal(ada)

        async with authenticated_lifespan_client() as client:
            await _relate(client, ada, mary)
            journal_hit = await _only_hit(
                client,
                "global_search",
                {"query": "Lovelace", "entity_types": ["journal"]},
            )

        assert journal_hit["id"] == str(ada)
        assert journal_hit["relationships"] == []
