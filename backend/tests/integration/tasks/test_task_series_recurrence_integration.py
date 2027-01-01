"""Integration tests: what a journal series' ending does to the tasks recurring in it.

A series that runs out leaves its last task alone, and a deleted one leaves every
task on its journal without a recurrence. Only deleting the journal itself takes
a task off it.
"""

from unittest.mock import patch

import pytest
import pytest_asyncio
from core_shared.models.history import Provenance
from core_shared.models.journals import JournalSeriesNotFoundError
from core_shared.models.tasks import (
    IntervalRecurrence,
    NoDateRecurrence,
    RecurrenceInterval,
    RecurrenceIntervalUnit,
    SeriesRecurrence,
    Task,
    TaskStatus,
)
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.services.journal_series_service import JournalSeriesService
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.services.task_service import TaskService
from tests.integration.concurrency_helpers import overlap
from tests.integration.series_merge_seeding import (
    journal_exists,
    member_ids,
    series_exists,
)
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    USER_ID,
    create_list_task,
    seed_series,
    seed_task_list_id,
    service_on,
    task_events,
)
from tests.integration.tasks.weekly_series_seeding import (
    WEEKS,
    Weekly,
    committed_weekly,
    open_tasks,
    seed_weekly,
)
from tests.journal_service_factory import (
    build_journal_series_service,
    build_journal_service,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def series_service(async_connection: AsyncConnection) -> JournalSeriesService:
    return build_journal_series_service(async_connection)


@pytest_asyncio.fixture
async def weekly(async_connection: AsyncConnection) -> Weekly:
    return await seed_weekly(
        async_connection, await seed_task_list_id(async_connection)
    )


async def _task(conn: AsyncConnection, task_id: int, user_id: str = USER_ID) -> Task:
    task = await SqlTaskRepository(conn).find_by_id(task_id, user_id)
    assert task is not None
    return task


async def _complete(
    service: TaskService, conn: AsyncConnection, task_id: int, user_id: str = USER_ID
) -> Task:
    return await service.update_task(
        user_id=user_id,
        task_id=task_id,
        status=TaskStatus.DONE,
        transaction=conn,
        now=WEEKS[0],
    )


class TestTheSeriesFinishes:
    async def test_the_task_on_its_last_journal_stays_and_makes_no_copy(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        list_id = await seed_task_list_id(async_connection)
        weekly = await seed_weekly(async_connection, list_id, due_week=-1)

        completed = await _complete(service, async_connection, weekly.task_id)

        assert completed.due_journal_id == weekly.journals[-1]
        assert await open_tasks(async_connection, list_id) == []


class TestAJournalIsDeleted:
    async def test_its_task_survives_undated_and_still_recurs(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        await build_journal_service(async_connection).delete_journal(
            weekly.journals[0], async_connection
        )

        task = await _task(async_connection, weekly.task_id)
        assert (task.due_journal_id, task.due_date) == (None, None)
        assert task.recurrence == weekly.recurrence


class TestTheSeriesIsDeleted:
    @staticmethod
    async def _delete(
        service: JournalSeriesService, conn: AsyncConnection, weekly: Weekly
    ) -> None:
        await service.delete_series(
            weekly.series_id,
            USER_ID,
            conn,
            source=Provenance.UI,
            changed_by="ui",
        )

    async def test_the_open_task_stays_on_its_journal_and_stops_recurring(
        self,
        service: TaskService,
        series_service: JournalSeriesService,
        async_connection: AsyncConnection,
        weekly: Weekly,
    ) -> None:
        await self._delete(series_service, async_connection, weekly)

        task = await _task(async_connection, weekly.task_id)
        assert task.recurrence is None
        assert task.status is TaskStatus.NOT_DONE
        assert task.due_journal_id == weekly.journals[0]
        assert await journal_exists(async_connection, weekly.journals[0])
        assert not await series_exists(async_connection, weekly.series_id)

        await _complete(service, async_connection, weekly.task_id)
        assert await open_tasks(async_connection, weekly.list_id) == []

    @pytest.mark.parametrize("status", [TaskStatus.DONE, TaskStatus.CANCELLED])
    async def test_a_closed_task_keeps_its_journal_and_status(
        self,
        series_service: JournalSeriesService,
        async_connection: AsyncConnection,
        weekly: Weekly,
        status: TaskStatus,
    ) -> None:
        closed_id = await create_list_task(
            async_connection,
            task_list_id=weekly.list_id,
            due_journal_id=weekly.journals[1],
            status=status,
            recurrence=weekly.recurrence,
        )

        await self._delete(series_service, async_connection, weekly)

        closed = await _task(async_connection, closed_id)
        assert closed.recurrence is None
        assert closed.status is status
        assert closed.due_journal_id == weekly.journals[1]

    async def test_a_task_on_an_archived_list_stops_too(
        self, series_service: JournalSeriesService, async_connection: AsyncConnection
    ) -> None:
        archived = await seed_weekly(
            async_connection, await seed_task_list_id(async_connection, archived=True)
        )

        await self._delete(series_service, async_connection, archived)

        task = await _task(async_connection, archived.task_id)
        assert task.recurrence is None
        assert task.due_journal_id == archived.journals[0]

    async def test_each_task_says_so_once_in_id_order(
        self,
        series_service: JournalSeriesService,
        async_connection: AsyncConnection,
        weekly: Weekly,
    ) -> None:
        later_id = await create_list_task(
            async_connection,
            task_list_id=weekly.list_id,
            recurrence=weekly.recurrence,
        )

        await self._delete(series_service, async_connection, weekly)

        events = await task_events(async_connection)
        assert [event.aggregate_id for event in events] == [weekly.task_id, later_id]
        for event in events:
            assert event.event_type == "TaskUpdated"
            assert event.payload["user_id"] == USER_ID
            assert event.payload["changed_fields"] == {
                "recurrence": [f"series:{weekly.series_id}", None]
            }
            assert event.payload["source"] == Provenance.UI.value
            assert event.payload["changed_by"] == "ui"

    async def test_every_other_recurring_task_is_untouched(
        self,
        series_service: JournalSeriesService,
        async_connection: AsyncConnection,
        weekly: Weekly,
    ) -> None:
        others = {
            await create_list_task(
                async_connection, task_list_id=weekly.list_id, recurrence=recurrence
            ): recurrence
            for recurrence in (
                SeriesRecurrence(series_id=await seed_series(async_connection, "Gym")),
                NoDateRecurrence(),
                IntervalRecurrence(
                    interval=RecurrenceInterval(
                        count=2, unit=RecurrenceIntervalUnit.WEEK
                    )
                ),
            )
        }

        await self._delete(series_service, async_connection, weekly)

        stored = {
            task_id: (await _task(async_connection, task_id)).recurrence
            for task_id in others
        }
        assert stored == others

    async def test_another_users_series_is_not_found_and_untouched(
        self, series_service: JournalSeriesService, async_connection: AsyncConnection
    ) -> None:
        theirs = await seed_weekly(
            async_connection,
            await seed_task_list_id(async_connection, user_id=OTHER_USER_ID),
            user_id=OTHER_USER_ID,
        )

        with pytest.raises(JournalSeriesNotFoundError):
            await self._delete(series_service, async_connection, theirs)

        task = await _task(async_connection, theirs.task_id, OTHER_USER_ID)
        assert task.recurrence == theirs.recurrence
        assert await member_ids(async_connection, theirs.series_id) == set(
            theirs.journals
        )
        assert await task_events(async_connection) == []

    async def test_a_failure_leaves_the_series_and_its_tasks_as_they_were(
        self,
        series_service: JournalSeriesService,
        async_connection: AsyncConnection,
        weekly: Weekly,
    ) -> None:
        with (
            patch.object(
                SqlJournalSeriesRepository, "delete", side_effect=RuntimeError("down")
            ),
            pytest.raises(RuntimeError, match="down"),
        ):
            await self._delete(series_service, async_connection, weekly)

        task = await _task(async_connection, weekly.task_id)
        assert task.recurrence == weekly.recurrence
        assert await task_events(async_connection) == []


@pytest.mark.slow
class TestTheSeriesIsDeletedDuringACompletion:
    """Whichever is first, nothing is left recurring in the deleted series."""

    async def test_the_delete_is_first(self, async_engine: AsyncEngine) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            await overlap(
                async_engine,
                lambda conn: self._delete_on(conn, owner, weekly),
                lambda conn: self._complete_on(conn, owner, weekly),
            )

            async with async_engine.connect() as check:
                original = await _task(check, weekly.task_id, owner)
                copies = await open_tasks(check, weekly.list_id, owner)
            assert (original.status, original.recurrence) == (TaskStatus.DONE, None)
            assert copies == []

    async def test_the_completion_is_first(self, async_engine: AsyncEngine) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            await overlap(
                async_engine,
                lambda conn: self._complete_on(conn, owner, weekly),
                lambda conn: self._delete_on(conn, owner, weekly),
            )

            async with async_engine.connect() as check:
                original = await _task(check, weekly.task_id, owner)
                (copy,) = await open_tasks(check, weekly.list_id, owner)
            assert (original.status, original.recurrence) == (TaskStatus.DONE, None)
            assert (copy.due_journal_id, copy.recurrence) == (weekly.journals[1], None)

    @staticmethod
    async def _delete_on(conn: AsyncConnection, owner: str, weekly: Weekly) -> None:
        await build_journal_series_service(conn).delete_series(
            weekly.series_id, owner, conn
        )

    @staticmethod
    async def _complete_on(conn: AsyncConnection, owner: str, weekly: Weekly) -> None:
        await _complete(
            service_on(conn, SqlUserSettingsRepository(conn)),
            conn,
            weekly.task_id,
            owner,
        )
