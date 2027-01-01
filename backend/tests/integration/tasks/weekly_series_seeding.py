"""A weekly series and a list task that recurs in it, for the recurrence tests."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from core_shared.models.tasks import SeriesRecurrence, Task
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from tests.integration.series_merge_seeding import seed_member
from tests.integration.tasks.task_seeding import (
    USER_ID,
    committed_task_list,
    create_list_task,
    seed_series,
)

FIRST_WEEK = datetime(2026, 8, 1, 9, 0, tzinfo=UTC)
WEEKS = [FIRST_WEEK + timedelta(weeks=number) for number in range(4)]


@dataclass(frozen=True)
class Weekly:
    """A weekly series and an open task that recurs in it."""

    list_id: int
    series_id: UUID
    journals: list[int]
    task_id: int

    @property
    def recurrence(self) -> SeriesRecurrence:
        return SeriesRecurrence(series_id=self.series_id)


async def seed_weekly(
    conn: AsyncConnection,
    list_id: int,
    *,
    weeks: Sequence[datetime] = WEEKS,
    due_week: int | None = 0,
    user_id: str = USER_ID,
) -> Weekly:
    series_id = await seed_series(conn, user_id=user_id)
    journals = [
        await seed_member(
            conn, series_id, title="Weekly review", start=start, user_id=user_id
        )
        for start in weeks
    ]
    task_id = await create_list_task(
        conn,
        task_list_id=list_id,
        due_journal_id=None if due_week is None else journals[due_week],
        recurrence=SeriesRecurrence(series_id=series_id),
        user_id=user_id,
    )
    return Weekly(list_id, series_id, journals, task_id)


@asynccontextmanager
async def committed_weekly(
    async_engine: AsyncEngine,
) -> AsyncIterator[tuple[str, Weekly]]:
    """A committed weekly series under a one-off owner, for overlap tests."""
    async with committed_task_list(async_engine) as (owner, list_id):
        async with async_engine.begin() as setup:
            weekly = await seed_weekly(setup, list_id, user_id=owner)
        yield owner, weekly


async def open_tasks(
    conn: AsyncConnection, list_id: int, user_id: str = USER_ID
) -> list[Task]:
    return await SqlTaskRepository(conn).find_open_tasks_on_list(list_id, user_id)
