"""
Integration tests for MCP important dates through contact tools.

Tests the MCP contact tools with real database to ensure important dates are correctly
handled via the integration API.
"""

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.contact_seeding import seed_contact
from tests.integration.mcp.http_helpers import call_mcp_tool, post_mcp_tool


@pytest.mark.asyncio
async def test_important_dates_via_mounted_http_session(
    authenticated_lifespan_client,
    clean_database,
):
    """Mounted MCP HTTP calls should resolve and execute important dates operations correctly."""
    import typing

    async with authenticated_lifespan_client() as authenticated_client:

        async def call_mcp(
            name: str, args: dict[str, typing.Any]
        ) -> dict[str, typing.Any]:
            return await call_mcp_tool(authenticated_client, name, args)

        # 1. Create a new contact without important dates

        create_payload = await call_mcp(
            "create_contact",
            {
                "request": {
                    "first_name": "Jane",
                    "last_name": "Doe",
                }
            },
        )
        assert create_payload["name"] == "Jane Doe"
        c1_id = create_payload["id"]

        # 2. Update contact with an important date
        update_payload = await call_mcp(
            "update_contact",
            {
                "request": {
                    "contact_id": int(c1_id),
                    "first_name": "Jane",
                    "important_dates": [
                        {
                            "date_type": "birthday",
                            "precision": "full",
                            "year": 1990,
                            "month": 5,
                            "day": 15,
                        }
                    ],
                }
            },
        )

        assert update_payload["id"] == str(c1_id)
        assert len(update_payload["important_dates"]) == 1
        date = update_payload["important_dates"][0]
        assert date["date_type"] == "birthday"
        assert date["precision"] == "full"
        assert date["year"] == 1990
        assert date["month"] == 5
        assert date["day"] == 15
        assert "Birthday" in update_payload["summary"]

        # 3. Get the contact again to verify
        get_payload = await call_mcp("get_contact", {"contact_id": int(c1_id)})

        assert get_payload["id"] == str(c1_id)
        assert len(get_payload["important_dates"]) == 1
        date = get_payload["important_dates"][0]
        assert date["date_type"] == "birthday"
        assert date["precision"] == "full"
        assert date["year"] == 1990
        assert date["month"] == 5
        assert date["day"] == 15

        # 4. Create a new contact WITH important dates
        create_payload2 = await call_mcp(
            "create_contact",
            {
                "request": {
                    "first_name": "John",
                    "last_name": "Dates",
                    "important_dates": [
                        {
                            "date_type": "work_anniversary",
                            "precision": "year",
                            "year": 2020,
                        }
                    ],
                }
            },
        )

        assert create_payload2["name"] == "John Dates"
        assert len(create_payload2["important_dates"]) == 1
        date = create_payload2["important_dates"][0]
        assert date["date_type"] == "work_anniversary"
        assert date["precision"] == "year"
        assert date["year"] == 2020

        # 5. List contacts to ensure stability with important dates
        list_payload = await call_mcp("list_contacts", {"limit": 10})
        assert "data" not in list_payload  # Should be MCP response not JSON API
        assert list_payload["total_count"] >= 2


@pytest.mark.asyncio
async def test_an_iso_date_is_stored_on_create_and_update(
    authenticated_lifespan_client: Any,
) -> None:
    async with authenticated_lifespan_client() as client:
        created = await call_mcp_tool(
            client,
            "create_contact",
            {
                "request": {
                    "first_name": "Ada",
                    "important_dates": [{"date_type": "birthday", "date": "--12-10"}],
                }
            },
        )
        updated = await call_mcp_tool(
            client,
            "update_contact",
            {
                "request": {
                    "contact_id": int(created["id"]),
                    "important_dates": [
                        {"date_type": "Birthday", "date": "1815-12-10"}
                    ],
                }
            },
        )

    def parts(reply: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [
            (d["date_type"], d["precision"], d["year"], d["month"], d["day"])
            for d in reply["important_dates"]
        ]

    assert parts(created) == [("birthday", "day_month", None, 12, 10)]
    assert parts(updated) == [("birthday", "full", 1815, 12, 10)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "important_date",
    ["1815-12-10", {"date_type": "birthday", "date": "10/12/1815"}],
)
async def test_a_refused_date_shows_the_accepted_shape(
    authenticated_lifespan_client: Any,
    clean_database: AsyncConnection,
    important_date: Any,
) -> None:
    contact_id = await seed_contact(clean_database)
    async with authenticated_lifespan_client() as client:
        response = await post_mcp_tool(
            client,
            "update_contact",
            {
                "request": {
                    "contact_id": contact_id,
                    "important_dates": [important_date],
                }
            },
        )

    result = response.text.replace('\\"', '"')
    assert '"isError":true' in result.replace(" ", "")
    assert '{"date_type": "birthday", "date": "1990-03-05"}' in result
