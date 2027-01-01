"""Integration tests: what a journal series' ending does to the tasks recurring in it.

A series that runs out leaves its last task alone, and a deleted one leaves every
task on its journal without a recurrence. One merged away hands its tasks to the
survivor. Only deleting the journal itself takes
a task off it.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from unittest.mock import patch
from uuid import UUID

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
    TaskIcon,
    TaskStatus,
)
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.models.series_merge import SeriesMergePair, SeriesMergePolicies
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
    seed_member,
    series_exists,
)
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    USER_ID,
    create_contact,
    create_list_task,
    link_contact,
    link_intermediate_journal,
    seed_series,
    seed_task_list_id,
    service_on,
    task_events,
    task_exists,
)
from tests.integration.tasks.weekly_series_seeding import (
    WEEKS,
    Weekly,
    committed_weekly,
    open_tasks,
    seed_weekly,
)
from tests.journal_service_factory import (
    build_journal_series_merge_service,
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


async def _merge_into(
    conn: AsyncConnection,
    weekly: Weekly,
    destination_id: UUID,
    *,
    user_id: str = USER_ID,
    pairs: list[SeriesMergePair] | None = None,
) -> None:
    await build_journal_series_merge_service(conn).merge_series(
        destination_series_id=destination_id,
        source_series_id=weekly.series_id,
        user_id=user_id,
        policies=SeriesMergePolicies(),
        pairs=pairs or [],
        transaction=conn,
        source=Provenance.UI,
        changed_by="ui",
    )


class TestTheSeriesIsMergedAway:
    async def test_its_task_recurs_in_the_survivors_next_journal(
        self, service: TaskService, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        survivor = await seed_series(async_connection, "Survivor")
        between = await seed_member(
            async_connection,
            survivor,
            title="Midweek",
            start=WEEKS[0] + timedelta(days=3),
        )

        await _merge_into(async_connection, weekly, survivor)
        await _complete(service, async_connection, weekly.task_id)

        (copy,) = await open_tasks(async_connection, weekly.list_id)
        assert copy.due_journal_id == between
        assert copy.recurrence == SeriesRecurrence(series_id=survivor)

    async def test_it_keeps_its_status_and_journal_and_says_so_once(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        survivor = await seed_series(async_connection, "Survivor")
        closed_id = await create_list_task(
            async_connection,
            task_list_id=weekly.list_id,
            due_journal_id=weekly.journals[1],
            status=TaskStatus.DONE,
            recurrence=weekly.recurrence,
        )

        await _merge_into(async_connection, weekly, survivor)

        for task_id, status, journal_id in (
            (weekly.task_id, TaskStatus.NOT_DONE, weekly.journals[0]),
            (closed_id, TaskStatus.DONE, weekly.journals[1]),
        ):
            task = await _task(async_connection, task_id)
            assert task.recurrence == SeriesRecurrence(series_id=survivor)
            assert (task.status, task.due_journal_id) == (status, journal_id)
            (event,) = await task_events(async_connection, task_id=task_id)
            assert event.payload["changed_fields"] == {
                "recurrence": [f"series:{weekly.series_id}", f"series:{survivor}"]
            }
            assert event.payload["source"] == Provenance.UI.value
            assert event.payload["changed_by"] == "ui"

    async def test_a_merged_pair_carries_its_task_to_the_surviving_journal(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        survivor = await seed_series(async_connection, "Survivor")
        same_day = await seed_member(
            async_connection, survivor, title="Weekly review", start=WEEKS[0]
        )

        await _merge_into(
            async_connection,
            weekly,
            survivor,
            pairs=[SeriesMergePair(weekly.journals[0], same_day)],
        )

        task = await _task(async_connection, weekly.task_id)
        assert task.due_journal_id == same_day
        assert task.recurrence == SeriesRecurrence(series_id=survivor)

    async def test_the_survivors_own_tasks_are_untouched(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        own = await seed_weekly(async_connection, weekly.list_id)

        await _merge_into(async_connection, weekly, own.series_id)

        assert (await _task(async_connection, own.task_id)).recurrence == own.recurrence
        assert await task_events(async_connection, task_id=own.task_id) == []


@dataclass(frozen=True)
class Twins:
    """A task in the series merged away, and its twin in the survivor."""

    absorbed: UUID
    survivor: UUID
    duplicate_id: int
    kept_id: int


class TestIdenticalTasksInMergedSeries:
    @staticmethod
    async def _seed(
        conn: AsyncConnection, *, shared: dict[str, Any], kept: dict[str, Any]
    ) -> Twins:
        fields = {"task_list_id": await seed_task_list_id(conn), **shared}
        absorbed = await seed_series(conn, "Absorbed")
        survivor = await seed_series(conn, "Survivor")
        duplicate_id = await create_list_task(
            conn, recurrence=SeriesRecurrence(series_id=absorbed), **fields
        )
        kept_id = await create_list_task(
            conn, recurrence=SeriesRecurrence(series_id=survivor), **{**fields, **kept}
        )
        return Twins(absorbed, survivor, duplicate_id, kept_id)

    @staticmethod
    async def _merge(conn: AsyncConnection, twins: Twins) -> None:
        await build_journal_series_merge_service(conn).merge_series(
            destination_series_id=twins.survivor,
            source_series_id=twins.absorbed,
            user_id=USER_ID,
            policies=SeriesMergePolicies(),
            pairs=[],
            transaction=conn,
            source=Provenance.MCP,
            changed_by="mcp",
        )

    async def _assert_both_kept(self, conn: AsyncConnection, twins: Twins) -> None:
        for task_id in (twins.duplicate_id, twins.kept_id):
            task = await _task(conn, task_id)
            assert task.recurrence == SeriesRecurrence(series_id=twins.survivor)

    async def test_tasks_on_a_merged_pair_of_journals_become_one(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        """Their due journals differ until the pair merges."""
        own = await seed_weekly(async_connection, weekly.list_id)

        await _merge_into(
            async_connection,
            weekly,
            own.series_id,
            pairs=[SeriesMergePair(weekly.journals[0], own.journals[0])],
        )

        (task,) = await open_tasks(async_connection, weekly.list_id)
        assert task.id == own.task_id
        assert task.due_journal_id == own.journals[0]

    async def test_tasks_on_days_left_unmerged_both_stay(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        own = await seed_weekly(async_connection, weekly.list_id)

        await _merge_into(async_connection, weekly, own.series_id)

        kept = await open_tasks(async_connection, weekly.list_id)
        assert {task.id for task in kept} == {weekly.task_id, own.task_id}

    async def test_the_duplicate_is_deleted_by_name_and_the_twin_untouched(
        self, async_connection: AsyncConnection
    ) -> None:
        twins = await self._seed(
            async_connection, shared={"due_date": date(2026, 8, 1)}, kept={}
        )
        journal_id = await seed_member(
            async_connection, twins.survivor, title="Notes", start=WEEKS[0]
        )
        contact_id = await create_contact(async_connection, first_name="Sarah")
        for task_id in (twins.duplicate_id, twins.kept_id):
            await link_intermediate_journal(
                async_connection, task_id=task_id, journal_id=journal_id
            )
            await link_contact(async_connection, task_id=task_id, contact_id=contact_id)

        await self._merge(async_connection, twins)

        assert not await task_exists(async_connection, twins.duplicate_id)
        assert await task_exists(async_connection, twins.kept_id)
        moved, event = await task_events(async_connection)
        assert (moved.event_type, moved.aggregate_id) == (
            "TaskUpdated",
            twins.duplicate_id,
        )
        assert (event.event_type, event.aggregate_id) == (
            "TaskDeleted",
            twins.duplicate_id,
        )
        assert event.payload["user_id"] == USER_ID
        assert event.payload["source"] == Provenance.MCP.value
        assert event.payload["changed_by"] == "mcp"

    @pytest.mark.parametrize(
        "differing",
        [
            {"text": "pack the spare torch"},
            {"flagged": True},
            {"icon": TaskIcon.STAR},
            {"due_date": date(2026, 8, 2)},
            {"due_date": None},
            {"status": TaskStatus.DONE},
        ],
        ids=lambda differing: "-".join(map(str, differing.items())),
    )
    async def test_tasks_differing_in_one_field_both_stay(
        self, async_connection: AsyncConnection, differing: dict[str, Any]
    ) -> None:
        twins = await self._seed(
            async_connection, shared={"due_date": date(2026, 8, 1)}, kept=differing
        )

        await self._merge(async_connection, twins)

        await self._assert_both_kept(async_connection, twins)

    async def test_tasks_on_different_lists_both_stay(
        self, async_connection: AsyncConnection
    ) -> None:
        other_list = await seed_task_list_id(async_connection)
        twins = await self._seed(
            async_connection, shared={}, kept={"task_list_id": other_list}
        )

        await self._merge(async_connection, twins)

        await self._assert_both_kept(async_connection, twins)

    @pytest.mark.parametrize("anchor", ["creating_journal_id", "due_journal_id"])
    async def test_tasks_anchored_to_different_journals_both_stay(
        self, async_connection: AsyncConnection, weekly: Weekly, anchor: str
    ) -> None:
        twins = await self._seed(
            async_connection,
            shared={anchor: weekly.journals[0]},
            kept={anchor: weekly.journals[1]},
        )

        await self._merge(async_connection, twins)

        await self._assert_both_kept(async_connection, twins)

    @pytest.mark.parametrize("linked", ["duplicate_id", "kept_id"])
    async def test_a_contact_on_only_one_keeps_both(
        self, async_connection: AsyncConnection, linked: str
    ) -> None:
        twins = await self._seed(async_connection, shared={}, kept={})
        await link_contact(
            async_connection,
            task_id=getattr(twins, linked),
            contact_id=await create_contact(async_connection, first_name="Sarah"),
        )

        await self._merge(async_connection, twins)

        await self._assert_both_kept(async_connection, twins)

    @pytest.mark.parametrize("linked", ["duplicate_id", "kept_id"])
    async def test_a_linked_journal_on_only_one_keeps_both(
        self, async_connection: AsyncConnection, weekly: Weekly, linked: str
    ) -> None:
        twins = await self._seed(async_connection, shared={}, kept={})
        await link_intermediate_journal(
            async_connection,
            task_id=getattr(twins, linked),
            journal_id=weekly.journals[0],
        )

        await self._merge(async_connection, twins)

        await self._assert_both_kept(async_connection, twins)


@pytest.mark.slow
class TestTheSeriesIsMergedAwayDuringACompletion:
    """Whichever is first, the one open copy recurs in the survivor."""

    @pytest.mark.parametrize("merge_first", [True, False])
    async def test_the_routine_carries_on(
        self, async_engine: AsyncEngine, merge_first: bool
    ) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                survivor = await seed_series(setup, "Survivor", user_id=owner)

            async def merge(conn: AsyncConnection) -> None:
                await _merge_into(conn, weekly, survivor, user_id=owner)

            async def complete(conn: AsyncConnection) -> None:
                await _complete_on(conn, owner, weekly)

            first, second = (merge, complete) if merge_first else (complete, merge)
            await overlap(async_engine, first, second)

            async with async_engine.connect() as check:
                (copy,) = await open_tasks(check, weekly.list_id, owner)
            assert copy.recurrence == SeriesRecurrence(series_id=survivor)
            assert copy.due_journal_id == weekly.journals[1]


async def _complete_on(conn: AsyncConnection, owner: str, weekly: Weekly) -> None:
    await _complete(
        service_on(conn, SqlUserSettingsRepository(conn)), conn, weekly.task_id, owner
    )


@pytest.mark.slow
class TestTheSeriesIsDeletedDuringACompletion:
    """Whichever is first, nothing is left recurring in the deleted series."""

    async def test_the_delete_is_first(self, async_engine: AsyncEngine) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            await overlap(
                async_engine,
                lambda conn: self._delete_on(conn, owner, weekly),
                lambda conn: _complete_on(conn, owner, weekly),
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
                lambda conn: _complete_on(conn, owner, weekly),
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
