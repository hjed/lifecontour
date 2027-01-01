"""Cancelling or restoring an event over REST, and the recurring task due in it."""

from typing import Any

import pytest
import pytest_asyncio
from core_shared.models.history import Provenance
from core_shared.models.journals import EventState
from core_shared.models.tasks import TaskStatus
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncConnection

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
    seed_waiting_weekly,
    seed_weekly,
    set_event_state,
)

pytestmark = pytest.mark.integration

UNTOUCHED = [Row(TaskStatus.NOT_DONE, 0, True)]
CARRIED_ON = [
    Row(TaskStatus.CANCELLED, 0, True),
    Row(TaskStatus.NOT_DONE, 1, True),
]
RESTORED = [
    Row(TaskStatus.NOT_DONE, 0, False),
    Row(TaskStatus.NOT_DONE, 1, True),
]


async def _seed_event_series(conn: AsyncConnection, user_id: str = USER_ID) -> Weekly:
    weekly = await seed_weekly(
        conn, await seed_task_list_id(conn, user_id=user_id), user_id=user_id
    )
    await set_event_state(
        conn, weekly.journals[0], EventState.CONFIRMED, user_id=user_id
    )
    return weekly


async def _edit_event(
    client: AsyncClient, journal_id: int, **attributes: Any
) -> Response:
    return await client.put(
        f"/api/journals/{journal_id}/types/EVENT/data",
        json={"data": {"type": "journal-type-data", "attributes": attributes}},
    )


@pytest_asyncio.fixture
async def weekly(clean_database: AsyncConnection) -> Weekly:
    return await _seed_event_series(clean_database)


async def test_cancelling_and_restoring_the_event_takes_its_task_along(
    integration_api_client: AsyncClient,
    clean_database: AsyncConnection,
    weekly: Weekly,
) -> None:
    event_id = weekly.journals[0]

    cancelled = await _edit_event(
        integration_api_client, event_id, event_state="cancelled"
    )
    assert cancelled.status_code == 200
    assert await routine(clean_database, weekly) == CARRIED_ON
    for event in await task_events(clean_database):
        assert event.payload["source"] == Provenance.UI.value
        assert event.payload["changed_by"] == "ui"

    restored = await _edit_event(
        integration_api_client, event_id, event_state="confirmed"
    )
    assert restored.status_code == 200
    assert await routine(clean_database, weekly) == RESTORED


async def test_an_edit_that_keeps_the_events_state_touches_no_task(
    integration_api_client: AsyncClient,
    clean_database: AsyncConnection,
    weekly: Weekly,
) -> None:
    response = await _edit_event(
        integration_api_client,
        weekly.journals[0],
        location="Room 2",
        event_state="tentative",
    )

    assert response.status_code == 200
    assert await routine(clean_database, weekly) == UNTOUCHED
    assert await task_events(clean_database) == []


async def test_removing_a_cancelled_events_type_restores_its_task(
    integration_api_client: AsyncClient,
    clean_database: AsyncConnection,
    weekly: Weekly,
) -> None:
    await _edit_event(
        integration_api_client, weekly.journals[0], event_state="cancelled"
    )

    response = await integration_api_client.delete(
        f"/api/journals/{weekly.journals[0]}/types/EVENT"
    )

    assert response.is_success
    assert await routine(clean_database, weekly) == RESTORED


async def test_a_journal_added_to_the_series_gets_the_waiting_tasks_copy(
    integration_api_client: AsyncClient, clean_database: AsyncConnection
) -> None:
    weekly = await seed_waiting_weekly(clean_database)

    response = await integration_api_client.post(
        f"/api/journals/{weekly.journals[-1]}/relationships/series",
        json={"data": {"type": "journal-series", "id": str(weekly.series_id)}},
    )

    assert response.status_code == 204
    assert await routine(clean_database, weekly) == CARRIED_ON
    created = (await task_events(clean_database))[-1]
    assert created.payload["source"] == Provenance.UI.value
    assert created.payload["changed_by"] == "ui"


async def test_another_users_event_cannot_be_cancelled(
    integration_api_client: AsyncClient, clean_database: AsyncConnection
) -> None:
    theirs = await _seed_event_series(clean_database, OTHER_USER_ID)

    response = await _edit_event(
        integration_api_client, theirs.journals[0], event_state="cancelled"
    )

    assert response.status_code == 404
    assert await routine(clean_database, theirs) == UNTOUCHED
