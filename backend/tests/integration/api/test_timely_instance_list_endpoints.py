"""Integration tests: the task list routes, met with an instance list.

The rule is proved in
``tests/integration/tasks/test_timely_instance_lists_integration.py``; this file
is about what reaches the client, by the real clock.
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from tests.integration.tasks.task_seeding import SeededCopies, seed_copies

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def copies(
    async_connection: AsyncConnection, journal_repository: SqlJournalRepository
) -> SeededCopies:
    return await seed_copies(async_connection, journal_repository)


async def _listed_ids(client: AsyncClient, **params: str) -> list[int]:
    response = await client.get("/api/task-lists", params=params)
    assert response.status_code == 200
    return [int(resource["id"]) for resource in response.json()["data"]]


async def test_the_default_listing_returns_the_timely_one_only(
    authenticated_client: AsyncClient, copies: SeededCopies
) -> None:
    assert await _listed_ids(authenticated_client) == [copies.timely_id]


async def test_all_returns_the_hidden_one_too(
    authenticated_client: AsyncClient, copies: SeededCopies
) -> None:
    listed = await _listed_ids(authenticated_client, archived="all")

    assert listed == [copies.hidden_id, copies.timely_id]


async def test_next_copies_are_returned_when_asked_for(
    authenticated_client: AsyncClient, copies: SeededCopies
) -> None:
    listed = await _listed_ids(authenticated_client, include_next_copies="true")

    assert listed == [copies.hidden_id, copies.timely_id]


async def test_a_pages_links_keep_asking_for_next_copies(
    authenticated_client: AsyncClient, copies: SeededCopies
) -> None:
    response = await authenticated_client.get(
        "/api/task-lists", params={"include_next_copies": "true", "limit": "1"}
    )

    body = response.json()
    assert body["meta"]["total_count"] == 2
    assert "include_next_copies=true" in body["links"]["next"]


async def test_a_move_answers_the_listing(
    authenticated_client: AsyncClient, copies: SeededCopies
) -> None:
    response = await authenticated_client.post(
        f"/api/task-lists/{copies.timely_id}/move",
        json={"data": {"type": "task-list-moves", "attributes": {"index": 0}}},
    )

    assert response.status_code == 200
    moved = [int(resource["id"]) for resource in response.json()["data"]]
    assert moved == [copies.timely_id]


async def test_a_hidden_one_is_read_by_id_and_on_its_journals_page(
    authenticated_client: AsyncClient, copies: SeededCopies
) -> None:
    by_id = await authenticated_client.get(f"/api/task-lists/{copies.hidden_id}")
    on_journal = await authenticated_client.get(
        f"/api/journals/{copies.hidden_journal_id}/task-lists"
    )

    assert by_id.status_code == 200
    (resource,) = on_journal.json()["data"]
    assert int(resource["id"]) == copies.hidden_id
