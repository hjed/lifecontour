"""A weekly series and a list task that recurs in it, for the recurrence tests."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from uuid import UUID

from core_shared.models.history import Provenance
from core_shared.models.journals import EventState
from core_shared.models.tasks import SeriesRecurrence, Task, TaskStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from tests.integration.series_merge_seeding import seed_member
from tests.integration.tasks.task_seeding import (
    USER_ID,
    cancellation_service_on,
    committed_task_list,
    create_list_task,
    mark_journal_as_event,
    seed_series,
    seed_task_list_id,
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


async def seed_waiting_weekly(conn: AsyncConnection) -> Weekly:
    """One cancelled event whose task waits, and a journal not yet in the series."""
    weekly = await seed_weekly(conn, await seed_task_list_id(conn), weeks=[FIRST_WEEK])
    service = cancellation_service_on(conn)
    watch = await service.watch(
        weekly.journals,
        user_id=USER_ID,
        transaction=conn,
        source=Provenance.GOOGLE_CALENDAR,
        changed_by="google",
    )
    await set_event_state(conn, weekly.journals[0], EventState.CANCELLED)
    await watch.settle()
    elsewhere = await seed_series(conn, name="Elsewhere")
    weekly.journals.append(
        await seed_member(conn, elsewhere, title="Weekly review", start=WEEKS[1])
    )
    return weekly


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


_SET_EVENT_STATE = text(
    "UPDATE journal_calendar_info SET event_state = :state WHERE journal_id = :id"
)

_ROUTINE = text(
    """
    SELECT status, due_journal_id, recurrence_mode IS NOT NULL AS recurs
    FROM tasks
    WHERE task_list_id = :list_id
    ORDER BY id
    """
)


async def set_event_state(
    conn: AsyncConnection, journal_id: int, state: EventState, *, user_id: str = USER_ID
) -> None:
    updated = await conn.execute(_SET_EVENT_STATE, {"state": state, "id": journal_id})
    if updated.rowcount == 0:
        await mark_journal_as_event(
            conn, journal_id, event_state=state, user_id=user_id
        )


class Row(NamedTuple):
    """One task of a routine: its status, the week it is due in, if it recurs."""

    status: TaskStatus
    week: int | None
    recurs: bool


async def routine(conn: AsyncConnection, weekly: Weekly) -> list[Row]:
    """Every task on the weekly series' list, oldest first."""
    rows = await conn.execute(_ROUTINE, {"list_id": weekly.list_id})
    return [
        Row(
            TaskStatus(row.status),
            None
            if row.due_journal_id is None
            else weekly.journals.index(row.due_journal_id),
            row.recurs,
        )
        for row in rows
    ]
