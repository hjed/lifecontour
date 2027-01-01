"""Integration tests for finding which series still have an event to come."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from core_shared.models.journals.event_state import EventState
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    USER_ID,
    create_journal,
    mark_journal_as_event,
    seed_series,
)

pytestmark = pytest.mark.integration

_TODAY_START = datetime(2026, 8, 17, 14, 0, tzinfo=UTC)


async def _seed_member(
    conn: AsyncConnection,
    series_id: UUID,
    *,
    start: datetime,
    end: datetime | None = None,
    event_state: EventState | None = None,
    user_id: str = USER_ID,
) -> None:
    journal_id = await create_journal(
        SqlJournalRepository(conn), start=start, end=end, user_id=user_id
    )
    if event_state is not None:
        await mark_journal_as_event(
            conn, journal_id, event_state=event_state, user_id=user_id
        )
    await SqlJournalSeriesRepository(conn).add_member(series_id, journal_id)


async def _active_ids(conn: AsyncConnection) -> set[UUID]:
    return await SqlJournalSeriesRepository(conn).find_active_ids(
        USER_ID, today_start=_TODAY_START
    )


@pytest.mark.parametrize(
    ("start", "end"),
    [
        pytest.param(
            _TODAY_START + timedelta(days=7),
            _TODAY_START + timedelta(days=7, hours=1),
            id="a future journal",
        ),
        pytest.param(_TODAY_START, _TODAY_START, id="an all-day journal today"),
        pytest.param(
            _TODAY_START - timedelta(days=2),
            _TODAY_START + timedelta(days=2),
            id="a trip in progress",
        ),
    ],
)
async def test_a_journal_ending_today_or_later_makes_its_series_active(
    async_connection: AsyncConnection, start: datetime, end: datetime
) -> None:
    series_id = await seed_series(async_connection)
    await _seed_member(async_connection, series_id, start=start, end=end)

    assert await _active_ids(async_connection) == {series_id}


async def test_a_series_whose_last_journal_ended_yesterday_is_inactive(
    async_connection: AsyncConnection,
) -> None:
    series_id = await seed_series(async_connection)
    await _seed_member(
        async_connection,
        series_id,
        start=_TODAY_START - timedelta(hours=2),
        end=_TODAY_START - timedelta(microseconds=1),
    )

    assert await _active_ids(async_connection) == set()


async def test_a_series_with_no_journals_is_inactive(
    async_connection: AsyncConnection,
) -> None:
    await seed_series(async_connection)

    assert await _active_ids(async_connection) == set()


async def test_a_cancelled_event_does_not_keep_its_series_active(
    async_connection: AsyncConnection,
) -> None:
    called_off = await seed_series(async_connection, "Called off")
    partly_cancelled = await seed_series(async_connection, "Partly cancelled")
    for series_id in (called_off, partly_cancelled):
        await _seed_member(
            async_connection,
            series_id,
            start=_TODAY_START + timedelta(days=7),
            event_state=EventState.CANCELLED,
        )
    await _seed_member(
        async_connection,
        partly_cancelled,
        start=_TODAY_START + timedelta(days=14),
        event_state=EventState.CONFIRMED,
    )

    assert await _active_ids(async_connection) == {partly_cancelled}


async def test_another_users_series_is_not_reported(
    async_connection: AsyncConnection,
) -> None:
    theirs = await seed_series(async_connection, user_id=OTHER_USER_ID)
    await _seed_member(
        async_connection,
        theirs,
        start=_TODAY_START + timedelta(days=7),
        user_id=OTHER_USER_ID,
    )

    assert await _active_ids(async_connection) == set()


async def test_another_users_journal_does_not_make_a_series_active(
    async_connection: AsyncConnection,
) -> None:
    series_id = await seed_series(async_connection)
    await _seed_member(
        async_connection,
        series_id,
        start=_TODAY_START + timedelta(days=7),
        user_id=OTHER_USER_ID,
    )

    assert await _active_ids(async_connection) == set()
