"""Integration tests: completing a task that recurs in a journal series.

Its next copy is due in the non-cancelled journal right after the task's own due
journal in the series, however late or early it is completed; a task with no
place in the series gets the first journal after today. Which journal that is
is proven query by query in ``test_next_series_journal_integration.py``; these
prove the completion asks for it, stores and announces the copy, and stays right
while a delete or a merge changes the series underneath it.

Nothing in the product can set series mode yet, so every test seeds it.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
import pytest_asyncio
from core_shared.models.journals.event_state import EventState
from core_shared.models.tasks import SeriesRecurrence, Task, TaskStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.contacts.adapters.sql.contact_repository import SqlContactRepository
from app.core.journal.adapters.sql.calendar_info_repository import (
    SqlCalendarInfoRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.models.series_merge import SeriesMergePolicies
from app.core.journal.services.daily_summary_invalidation_service import (
    DailySummaryInvalidationService,
)
from app.core.journal.services.daily_summary_repository import (
    JournalDailySummaryRepository,
)
from app.core.journal.services.journal_merge_service import JournalMergeService
from app.core.journal.services.journal_series_merge_service import (
    JournalSeriesMergeService,
)
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.settings.models import UserSettings
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.services.task_service import TaskService
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import unit_of_work
from tests.integration.concurrency_helpers import (
    backend_pid,
    bounded,
    overlap,
    settle,
    wait_until_blocked_on_a_lock,
)
from tests.integration.series_merge_seeding import seed_member
from tests.integration.tasks.task_seeding import (
    USER_ID,
    committed_task_list,
    create_list_task,
    delete_journal,
    mark_journal_as_event,
    seed_series,
    seed_task_list_id,
    service_on,
    task_events,
)
from tests.journal_service_factory import build_task_journal_merge_service

pytestmark = pytest.mark.integration

FIRST_WEEK = datetime(2026, 8, 1, 9, 0, tzinfo=UTC)
WEEKS = [FIRST_WEEK + timedelta(weeks=number) for number in range(4)]

_LOCK_JOURNALS_AS_A_MERGE_DOES = text(
    "SELECT id FROM journals WHERE id = ANY(:ids) ORDER BY id FOR UPDATE"
)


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


async def _seed_weekly(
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


@pytest_asyncio.fixture
async def weekly(async_connection: AsyncConnection) -> Weekly:
    return await _seed_weekly(
        async_connection, await seed_task_list_id(async_connection)
    )


async def _complete(
    service: TaskService,
    conn: AsyncConnection,
    task_id: int,
    *,
    now: datetime = WEEKS[0],
    user_id: str = USER_ID,
    **edit: Any,
) -> Task:
    return await service.update_task(
        user_id=user_id,
        task_id=task_id,
        status=TaskStatus.DONE,
        transaction=conn,
        now=now,
        **edit,
    )


async def _open_tasks(
    conn: AsyncConnection, list_id: int, user_id: str = USER_ID
) -> list[Task]:
    return await SqlTaskRepository(conn).find_open_tasks_on_list(list_id, user_id)


async def _copy_due_in(conn: AsyncConnection, weekly: Weekly) -> int | None:
    """The journal the one open copy is due in."""
    (copy,) = await _open_tasks(conn, weekly.list_id)
    assert copy.recurrence_of_task_id == weekly.task_id
    return copy.due_journal_id


class TestTheCopyIsDueInTheNextJournal:
    @pytest.mark.parametrize(
        "completed_at",
        [
            WEEKS[0] - timedelta(days=3),
            WEEKS[0],
            WEEKS[1] - timedelta(hours=1),
            WEEKS[2] + timedelta(days=1),
        ],
        ids=["early", "on-the-day", "next-is-today", "next-is-past"],
    )
    async def test_whenever_the_task_is_completed(
        self,
        service: TaskService,
        async_connection: AsyncConnection,
        weekly: Weekly,
        completed_at: datetime,
    ) -> None:
        await _complete(service, async_connection, weekly.task_id, now=completed_at)

        assert await _copy_due_in(async_connection, weekly) == weekly.journals[1]

    async def test_the_copy_recurs_and_is_announced(
        self, service: TaskService, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        completed = await _complete(service, async_connection, weekly.task_id)

        assert completed.recurrence == weekly.recurrence
        (copy,) = await _open_tasks(async_connection, weekly.list_id)
        assert copy.recurrence == weekly.recurrence
        assert copy.due_date is None
        updated, created = await task_events(async_connection)
        assert updated.payload["changed_fields"] == {"status": ["not_done", "done"]}
        assert (created.event_type, created.aggregate_id) == ("TaskCreated", copy.id)
        assert created.payload["due_journal_id"] == weekly.journals[1]

    async def test_a_cancelled_journal_is_passed_over(
        self, service: TaskService, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        await mark_journal_as_event(
            async_connection, weekly.journals[1], event_state=EventState.CANCELLED
        )

        await _complete(service, async_connection, weekly.task_id)

        assert await _copy_due_in(async_connection, weekly) == weekly.journals[2]

    async def test_it_follows_a_due_journal_moved_in_the_same_call(
        self, service: TaskService, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        await _complete(
            service,
            async_connection,
            weekly.task_id,
            due_journal_id=weekly.journals[2],
        )

        assert await _copy_due_in(async_connection, weekly) == weekly.journals[3]

    async def test_a_due_date_set_in_the_same_call_loses_the_place(
        self, service: TaskService, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        """So the copy counts from the day it was completed."""
        await _complete(
            service,
            async_connection,
            weekly.task_id,
            now=WEEKS[1],
            due_date=date(2026, 8, 30),
        )

        assert await _copy_due_in(async_connection, weekly) == weekly.journals[2]

    async def test_after_today_is_the_users_own_day(
        self,
        service: TaskService,
        async_connection: AsyncConnection,
        user_settings_repository: SqlUserSettingsRepository,
    ) -> None:
        """23:00 UTC on the 7th is already the 8th in Sydney, where the journal
        at 09:00 UTC on the 8th is therefore today's and not after it."""
        await user_settings_repository.save(
            UserSettings(user_id=USER_ID, timezone="Australia/Sydney")
        )
        weekly = await _seed_weekly(
            async_connection, await seed_task_list_id(async_connection), due_week=None
        )

        await _complete(
            service,
            async_connection,
            weekly.task_id,
            now=datetime(2026, 8, 7, 23, 0, tzinfo=UTC),
        )

        assert await _copy_due_in(async_connection, weekly) == weekly.journals[2]

    async def test_the_copys_created_event_refreshes_todays_summary(
        self,
        service: TaskService,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        journal_repository: SqlJournalRepository,
    ) -> None:
        now = datetime.now(UTC)
        weekly = await _seed_weekly(
            async_connection,
            await seed_task_list_id(async_connection),
            weeks=[now - timedelta(days=1), now + timedelta(days=1)],
        )
        await _complete(service, async_connection, weekly.task_id, now=now)
        (copy,) = await _open_tasks(async_connection, weekly.list_id)
        assert copy.id is not None
        (created,) = await task_events(async_connection, task_id=copy.id)
        summaries = AsyncMock(spec=JournalDailySummaryRepository)

        await DailySummaryInvalidationService(
            journal_repo=journal_repository,
            date_resolver=service.date_resolver,
            summary_repo=summaries,
            task_repo=task_repository,
            task_list_repo=SqlTaskListRepository(async_connection),
            contact_repo=SqlContactRepository(async_connection),
        ).invalidate_for_event(created.event_type, created.payload)

        summaries.invalidate_for_range.assert_awaited_once_with(
            USER_ID, now.date(), now.date()
        )


class TestTheSeriesHasNoNextJournal:
    @pytest_asyncio.fixture
    async def last_week(self, async_connection: AsyncConnection) -> Weekly:
        """A task due in the last journal of its series."""
        return await _seed_weekly(
            async_connection, await seed_task_list_id(async_connection), due_week=3
        )

    @staticmethod
    async def _add_a_week(conn: AsyncConnection, weekly: Weekly) -> int:
        return await seed_member(
            conn,
            weekly.series_id,
            title="Weekly review",
            start=WEEKS[3] + timedelta(weeks=1),
        )

    @staticmethod
    async def _set_status(
        service: TaskService, conn: AsyncConnection, weekly: Weekly, status: TaskStatus
    ) -> Task:
        return await service.set_status(
            user_id=USER_ID, task_id=weekly.task_id, status=status, transaction=conn
        )

    async def test_the_completion_says_it_did_not_recur(
        self, service: TaskService, async_connection: AsyncConnection, last_week: Weekly
    ) -> None:
        completed = await _complete(service, async_connection, last_week.task_id)

        assert completed.stopped_series_name == "Weekly review"
        (event,) = await task_events(async_connection)
        assert event.event_type == "TaskUpdated"
        assert event.payload["changed_fields"] == {
            "status": ["not_done", "done"],
            "stopped_series_name": [None, "Weekly review"],
        }

    async def test_a_completion_that_recurred_says_nothing(
        self, service: TaskService, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        completed = await _complete(service, async_connection, weekly.task_id)

        assert completed.stopped_series_name is None

    async def test_a_later_edit_or_resend_keeps_saying_so(
        self, service: TaskService, async_connection: AsyncConnection, last_week: Weekly
    ) -> None:
        await _complete(service, async_connection, last_week.task_id)

        resent = await _complete(service, async_connection, last_week.task_id)
        edited = await _complete(
            service, async_connection, last_week.task_id, text="review the week"
        )

        assert resent.stopped_series_name == "Weekly review"
        assert edited.stopped_series_name == "Weekly review"
        _completion, edit = await task_events(async_connection)
        assert list(edit.payload["changed_fields"]) == ["text"]

    async def test_reopening_it_takes_that_back(
        self, service: TaskService, async_connection: AsyncConnection, last_week: Weekly
    ) -> None:
        await _complete(service, async_connection, last_week.task_id)

        reopened = await self._set_status(
            service, async_connection, last_week, TaskStatus.NOT_DONE
        )

        assert reopened.stopped_series_name is None
        assert reopened.recurrence == last_week.recurrence
        _completion, event = await task_events(async_connection)
        assert event.payload["changed_fields"] == {
            "status": ["done", "not_done"],
            "stopped_series_name": ["Weekly review", None],
        }

    async def test_cancelling_it_takes_that_back_and_ends_the_recurrence(
        self, service: TaskService, async_connection: AsyncConnection, last_week: Weekly
    ) -> None:
        await _complete(service, async_connection, last_week.task_id)

        cancelled = await self._set_status(
            service, async_connection, last_week, TaskStatus.CANCELLED
        )

        assert cancelled.stopped_series_name is None
        assert cancelled.recurrence is None
        _completion, event = await task_events(async_connection)
        assert event.payload["changed_fields"] == {
            "status": ["done", "cancelled"],
            "recurrence": [f"series:{last_week.series_id}", None],
            "stopped_series_name": ["Weekly review", None],
        }

    async def test_no_copy_is_made_even_if_a_journal_is_added_later(
        self, service: TaskService, async_connection: AsyncConnection, last_week: Weekly
    ) -> None:
        completed = await _complete(service, async_connection, last_week.task_id)
        await self._add_a_week(async_connection, last_week)

        assert completed.recurrence == last_week.recurrence
        assert await _open_tasks(async_connection, last_week.list_id) == []

    async def test_completing_it_again_finds_a_journal_added_since(
        self, service: TaskService, async_connection: AsyncConnection, last_week: Weekly
    ) -> None:
        await _complete(service, async_connection, last_week.task_id)
        added = await self._add_a_week(async_connection, last_week)
        await self._set_status(
            service, async_connection, last_week, TaskStatus.NOT_DONE
        )

        completed = await _complete(service, async_connection, last_week.task_id)

        assert completed.stopped_series_name is None
        (copy,) = await _open_tasks(async_connection, last_week.list_id)
        assert copy.due_journal_id == added


def _journal_merges_on(conn: AsyncConnection) -> JournalMergeService:
    return JournalMergeService(
        journal_repo=SqlJournalRepository(conn),
        event_publisher=OutboxEventPublisher(conn),
        task_merge_service=build_task_journal_merge_service(conn),
    )


@asynccontextmanager
async def _committed_weekly(
    async_engine: AsyncEngine,
) -> AsyncIterator[tuple[str, Weekly]]:
    async with committed_task_list(async_engine) as (owner, list_id):
        async with async_engine.begin() as setup:
            weekly = await _seed_weekly(setup, list_id, user_id=owner)
        yield owner, weekly


@pytest.mark.slow
class TestTheSeriesChangesUnderneathACompletion:
    """Each overlap ends with one copy, in the journal that is next afterwards."""

    @staticmethod
    async def _complete_on(conn: AsyncConnection, owner: str, weekly: Weekly) -> None:
        await _complete(
            service_on(conn, SqlUserSettingsRepository(conn)),
            conn,
            weekly.task_id,
            user_id=owner,
        )

    @staticmethod
    async def _copy_due_in(
        async_engine: AsyncEngine, owner: str, weekly: Weekly
    ) -> int | None:
        async with async_engine.connect() as check:
            (copy,) = await _open_tasks(check, weekly.list_id, owner)
        assert copy.recurrence_of_task_id == weekly.task_id
        return copy.due_journal_id

    async def test_the_next_journal_is_deleted(self, async_engine: AsyncEngine) -> None:
        async with _committed_weekly(async_engine) as (owner, weekly):

            async def delete(conn: AsyncConnection) -> None:
                await delete_journal(conn, weekly.journals[1])

            async def complete(conn: AsyncConnection) -> None:
                await self._complete_on(conn, owner, weekly)

            await overlap(async_engine, delete, complete)

            assert (
                await self._copy_due_in(async_engine, owner, weekly)
                == weekly.journals[2]
            )

    async def test_the_next_journal_is_merged_into_one_outside_the_series(
        self, async_engine: AsyncEngine
    ) -> None:
        """The merge locks both journals, then adds the survivor to the series
        the waiting completion already holds; a stronger hold would deadlock."""
        async with _committed_weekly(async_engine) as (owner, weekly):
            absorbed = weekly.journals[1]
            async with async_engine.begin() as setup:
                elsewhere = await seed_series(setup, "Elsewhere", user_id=owner)
                survivor = await seed_member(
                    setup,
                    elsewhere,
                    title="Weekly review",
                    start=WEEKS[1],
                    user_id=owner,
                )

            async with (
                async_engine.connect() as merging,
                async_engine.connect() as completing,
            ):
                completion: asyncio.Task[None] | None = None
                try:
                    pid = await backend_pid(completing)
                    async with unit_of_work(merging):
                        await merging.execute(
                            _LOCK_JOURNALS_AS_A_MERGE_DOES,
                            {"ids": [absorbed, survivor]},
                        )
                        completion = asyncio.create_task(
                            self._complete_on(completing, owner, weekly)
                        )
                        await wait_until_blocked_on_a_lock(async_engine, pid)
                        await bounded(
                            _journal_merges_on(merging).merge_journals(
                                target_id=survivor,
                                source_id=absorbed,
                                transaction=merging,
                            )
                        )
                    await bounded(completion)
                finally:
                    await settle(completion)

            assert await self._copy_due_in(async_engine, owner, weekly) == survivor

    async def test_another_series_is_merged_into_this_one(
        self, async_engine: AsyncEngine
    ) -> None:
        """The journal it brings between the first two weeks is the next one."""
        async with _committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                source_id = await seed_series(setup, "Midweek", user_id=owner)
                brought = await seed_member(
                    setup,
                    source_id,
                    title="Midweek review",
                    start=WEEKS[0] + timedelta(days=3),
                    user_id=owner,
                )

            async def merge(conn: AsyncConnection) -> None:
                settings = SqlUserSettingsRepository(conn)
                await JournalSeriesMergeService(
                    series_repo=SqlJournalSeriesRepository(conn),
                    journal_repo=SqlJournalRepository(conn),
                    calendar_info_repo=SqlCalendarInfoRepository(conn),
                    date_resolver=service_on(conn, settings).date_resolver,
                    journal_merge_service=_journal_merges_on(conn),
                ).merge_series(
                    destination_series_id=weekly.series_id,
                    source_series_id=source_id,
                    user_id=owner,
                    policies=SeriesMergePolicies(),
                    pairs=[],
                    transaction=conn,
                )

            async def complete(conn: AsyncConnection) -> None:
                await self._complete_on(conn, owner, weekly)

            await overlap(async_engine, merge, complete)

            assert await self._copy_due_in(async_engine, owner, weekly) == brought
