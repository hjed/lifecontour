"""Merging journals or series when the event on one side is cancelled.

Each merge leaves one task carrying the routine on.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

import pytest
import pytest_asyncio
from core_shared.models.history import Provenance
from core_shared.models.journals import EventState
from core_shared.models.tasks import SeriesRecurrence, TaskStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.models.series_merge import SeriesMergePair, SeriesMergePolicies
from app.core.journal.services.journal_merge_service import journal_merge_service_on
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.services.task_event_cancellation_service import EventWatch
from app.core.tasks.services.task_service import TaskService
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from tests.integration.concurrency_helpers import overlap
from tests.integration.series_merge_seeding import add_to_series, seed_member
from tests.integration.tasks.task_seeding import (
    USER_ID,
    cancellation_service_on,
    create_list_task,
    seed_series,
    seed_task_list_id,
    task_events,
)
from tests.integration.tasks.weekly_series_seeding import (
    FIRST_WEEK,
    WEEKS,
    Row,
    Weekly,
    committed_weekly,
    routine,
    seed_weekly,
    set_event_state,
)
from tests.journal_service_factory import (
    build_journal_series_merge_service,
    build_journal_series_service,
)

pytestmark = pytest.mark.integration

OPEN = TaskStatus.NOT_DONE
CANCELLED = TaskStatus.CANCELLED


async def _cancel(
    conn: AsyncConnection, weekly: Weekly, *weeks: int, user_id: str = USER_ID
) -> None:
    """Cancel the weeks' events and settle, as a calendar sync would."""
    service = cancellation_service_on(conn)
    journals = [weekly.journals[week] for week in weeks]
    watch = await service.watch(
        journals,
        user_id=user_id,
        transaction=conn,
        source=Provenance.GOOGLE_CALENDAR,
        changed_by="google",
    )
    for journal_id in journals:
        await set_event_state(conn, journal_id, EventState.CANCELLED, user_id=user_id)
    await watch.settle()


async def _merge_journals(
    conn: AsyncConnection, *, target_id: int, source_id: int
) -> None:
    await journal_merge_service_on(conn, OutboxEventPublisher(conn)).merge_journals(
        target_id=target_id,
        source_id=source_id,
        transaction=conn,
        source=Provenance.UI,
        changed_by="ui",
    )


@pytest_asyncio.fixture
async def weekly(async_connection: AsyncConnection) -> Weekly:
    """Four weekly events, the task due in the first."""
    weekly = await seed_weekly(
        async_connection, await seed_task_list_id(async_connection)
    )
    for journal_id in weekly.journals:
        await set_event_state(async_connection, journal_id, EventState.CONFIRMED)
    return weekly


class TestTwoJournalsMerge:
    async def test_a_cancelled_event_into_its_live_replacement_reopens_the_task(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        replacement = await seed_member(
            async_connection,
            await seed_series(async_connection, name="Elsewhere"),
            title="Weekly review",
            start=FIRST_WEEK + timedelta(hours=3),
        )
        await set_event_state(async_connection, replacement, EventState.CONFIRMED)
        await _cancel(async_connection, weekly, 0)

        await _merge_journals(
            async_connection, target_id=replacement, source_id=weekly.journals[0]
        )

        weekly.journals[0] = replacement
        assert await routine(async_connection, weekly) == [
            Row(OPEN, 0, False),
            Row(OPEN, 1, True),
        ]
        reopened = (await task_events(async_connection))[-1]
        assert reopened.payload["source"] == Provenance.UI.value
        assert reopened.payload["changed_by"] == "ui"

    async def test_into_the_journal_its_copy_is_in_only_the_copy_stays_open(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        await _cancel(async_connection, weekly, 0)

        await _merge_journals(
            async_connection,
            target_id=weekly.journals[1],
            source_id=weekly.journals[0],
        )

        assert await routine(async_connection, weekly) == [
            Row(CANCELLED, 1, False),
            Row(OPEN, 1, True),
        ]

    async def test_a_live_event_into_one_that_stays_cancelled_cancels_the_task(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        cancelled = await seed_member(
            async_connection,
            await seed_series(async_connection, name="Elsewhere"),
            title="Weekly review",
            start=FIRST_WEEK,
        )
        await set_event_state(async_connection, cancelled, EventState.CANCELLED)

        await _merge_journals(
            async_connection, target_id=cancelled, source_id=weekly.journals[0]
        )

        state = await async_connection.scalar(
            text("SELECT event_state FROM journal_calendar_info WHERE journal_id = :i"),
            {"i": cancelled},
        )
        assert state == EventState.CANCELLED.value
        weekly.journals[0] = cancelled
        assert await routine(async_connection, weekly) == [
            Row(CANCELLED, 0, True),
            Row(OPEN, 1, True),
        ]

    async def test_between_two_cancelled_events_the_copy_moves_past_the_later(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        await _cancel(async_connection, weekly, 0)
        await _cancel(async_connection, weekly, 2)

        await _merge_journals(
            async_connection,
            target_id=weekly.journals[2],
            source_id=weekly.journals[0],
        )

        assert await routine(async_connection, weekly) == [
            Row(CANCELLED, 2, True),
            Row(OPEN, 3, True),
        ]

    async def test_two_live_events_change_no_task(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        await _merge_journals(
            async_connection,
            target_id=weekly.journals[1],
            source_id=weekly.journals[0],
        )

        assert await routine(async_connection, weekly) == [Row(OPEN, 1, True)]

    async def test_moving_the_copys_live_event_earlier_moves_the_copy_on(
        self, async_connection: AsyncConnection, weekly: Weekly
    ) -> None:
        """Its journal is now before the cancelled event the routine skips."""
        await async_connection.execute(
            text("UPDATE tasks SET due_journal_id = :journal WHERE id = :id"),
            {"journal": weekly.journals[1], "id": weekly.task_id},
        )
        await _cancel(async_connection, weekly, 1)

        await _merge_journals(
            async_connection,
            target_id=weekly.journals[0],
            source_id=weekly.journals[2],
        )

        assert await routine(async_connection, weekly) == [
            Row(CANCELLED, 1, True),
            Row(OPEN, 3, True),
        ]


@dataclass(frozen=True)
class TwoSeries:
    """An old and a new version of one weekly event, on one list of tasks."""

    conn: AsyncConnection
    old: Weekly
    new: Weekly

    async def merge(self, *paired_weeks: int) -> None:
        await build_journal_series_merge_service(self.conn).merge_series(
            destination_series_id=self.new.series_id,
            source_series_id=self.old.series_id,
            user_id=USER_ID,
            policies=SeriesMergePolicies(),
            pairs=[
                SeriesMergePair(
                    source_journal_id=self.old.journals[week],
                    destination_journal_id=self.new.journals[week],
                )
                for week in paired_weeks
            ],
            transaction=self.conn,
            source=Provenance.UI,
            changed_by="ui",
        )
        for week in range(len(self.old.journals)):
            if week not in paired_weeks:
                self.new.journals.append(self.old.journals[week])

    async def rows(self) -> list[Row]:
        return await routine(self.conn, self.new)


async def _two_series(
    conn: AsyncConnection, *, weeks: Sequence[int] = range(4), both_have_task: bool
) -> TwoSeries:
    list_id = await seed_task_list_id(conn)
    starts = [WEEKS[week] for week in weeks]
    old = await seed_weekly(conn, list_id, weeks=starts)
    series_id = await seed_series(conn, name="New version")
    journals = [
        await seed_member(conn, series_id, title="Weekly review", start=start)
        for start in starts
    ]
    task_id = old.task_id
    if both_have_task:
        task_id = await create_list_task(
            conn,
            task_list_id=list_id,
            due_journal_id=journals[0],
            recurrence=SeriesRecurrence(series_id=series_id),
        )
    for journal_id in [*old.journals, *journals]:
        await set_event_state(conn, journal_id, EventState.CONFIRMED)
    return TwoSeries(conn, old, Weekly(list_id, series_id, journals, task_id))


def _recurring_open(rows: Sequence[Row]) -> list[Row]:
    return [row for row in rows if row.status is OPEN and row.recurs]


class TestTwoSeriesMerge:
    async def test_a_cancelled_week_paired_with_a_live_one_reopens_its_task(
        self, async_connection: AsyncConnection
    ) -> None:
        series = await _two_series(async_connection, both_have_task=False)
        await _cancel(async_connection, series.old, 0)

        await series.merge(0, 1, 2, 3)

        assert await series.rows() == [Row(OPEN, 0, False), Row(OPEN, 1, True)]

    @pytest.mark.parametrize(
        ("cancel_old", "kept"),
        [
            (True, [Row(OPEN, 0, True)]),
            (
                False,
                [Row(CANCELLED, 0, False), Row(CANCELLED, 0, True), Row(OPEN, 1, True)],
            ),
        ],
    )
    async def test_a_routine_kept_in_both_is_not_doubled_by_one_cancellation(
        self, async_connection: AsyncConnection, cancel_old: bool, kept: list[Row]
    ) -> None:
        """The day follows the surviving event, cancelled or not."""
        series = await _two_series(async_connection, both_have_task=True)
        await _cancel(async_connection, series.old if cancel_old else series.new, 0)

        await series.merge(0, 1, 2, 3)

        assert await series.rows() == kept

    async def test_a_cancelled_week_with_no_pair_carries_on_in_the_survivor(
        self, async_connection: AsyncConnection
    ) -> None:
        series = await _two_series(async_connection, weeks=[0], both_have_task=False)
        await _cancel(async_connection, series.old, 0)
        assert await routine(async_connection, series.old) == [Row(CANCELLED, 0, True)]

        await series.merge()

        assert await series.rows() == [Row(CANCELLED, 1, True), Row(OPEN, 0, True)]

    async def test_both_waiting_on_one_day_become_one_routine(
        self, async_connection: AsyncConnection
    ) -> None:
        series = await _two_series(async_connection, both_have_task=True)
        await _cancel(async_connection, series.old, 0)
        await _cancel(async_connection, series.new, 0)

        await series.merge(0, 1, 2, 3)

        assert await series.rows() == [
            Row(CANCELLED, 0, False),
            Row(CANCELLED, 0, True),
            Row(OPEN, 1, True),
        ]

    async def test_both_waiting_with_no_live_week_left_resume_as_one(
        self, async_connection: AsyncConnection
    ) -> None:
        series = await _two_series(async_connection, weeks=[0], both_have_task=True)
        await _cancel(async_connection, series.old, 0)
        await _cancel(async_connection, series.new, 0)

        await series.merge(0)

        assert await series.rows() == [
            Row(CANCELLED, 0, False),
            Row(CANCELLED, 0, True),
        ]

    async def test_a_reopened_task_whose_routine_has_ended_replaces_nothing(
        self, async_connection: AsyncConnection, service: TaskService
    ) -> None:
        """Its copy is done and made no other, so only the task moving in recurs."""
        series = await _two_series(async_connection, weeks=[0, 1], both_have_task=True)

        async def set_status(task_id: int, status: TaskStatus) -> None:
            await service.update_task(
                user_id=USER_ID,
                task_id=task_id,
                status=status,
                transaction=async_connection,
            )

        await set_status(series.new.task_id, TaskStatus.DONE)
        await set_status(series.new.task_id, OPEN)
        copy_id = await async_connection.scalar(
            text("SELECT max(id) FROM tasks WHERE recurrence_of_task_id = :id"),
            {"id": series.new.task_id},
        )
        await set_status(copy_id, TaskStatus.DONE)

        await series.merge(0, 1)

        assert _recurring_open(await series.rows()) == [Row(OPEN, 0, True)]

    async def test_a_completed_task_whose_copy_was_doubled_reopens_as_a_one_off(
        self, async_connection: AsyncConnection, service: TaskService
    ) -> None:
        series = await _two_series(async_connection, both_have_task=True)

        async def set_status(task_id: int, status: TaskStatus) -> None:
            await service.update_task(
                user_id=USER_ID,
                task_id=task_id,
                status=status,
                transaction=async_connection,
            )

        await set_status(series.old.task_id, TaskStatus.DONE)
        await set_status(series.new.task_id, TaskStatus.DONE)
        await series.merge(0, 1, 2, 3)
        assert _recurring_open(await series.rows()) == [Row(OPEN, 1, True)]

        await set_status(series.old.task_id, OPEN)

        assert _recurring_open(await series.rows()) == [Row(OPEN, 1, True)]

    async def test_a_restored_task_whose_copy_was_reworded_replaces_nothing(
        self, async_connection: AsyncConnection, service: TaskService
    ) -> None:
        """Its routine is other work by now, so the task moving in still recurs."""
        series = await _two_series(async_connection, both_have_task=True)
        await _cancel(async_connection, series.new, 0)
        watch = await cancellation_service_on(async_connection).watch(
            [series.new.journals[0]],
            user_id=USER_ID,
            transaction=async_connection,
            source=Provenance.UI,
            changed_by="ui",
        )
        await set_event_state(
            async_connection, series.new.journals[0], EventState.CONFIRMED
        )
        await watch.settle()
        copy_id = await async_connection.scalar(
            text("SELECT id FROM tasks WHERE recurrence_of_task_id = :id"),
            {"id": series.new.task_id},
        )
        await service.update_task(
            user_id=USER_ID,
            task_id=copy_id,
            text="something else",
            transaction=async_connection,
        )

        await series.merge(0, 1, 2, 3)

        assert _recurring_open(await series.rows()) == [
            Row(OPEN, 0, True),
            Row(OPEN, 1, True),
        ]

    async def test_a_copy_redated_by_hand_is_not_removed_with_its_original(
        self, async_connection: AsyncConnection, service: TaskService
    ) -> None:
        series = await _two_series(async_connection, both_have_task=True)
        await _cancel(async_connection, series.old, 0)
        copy_id = await async_connection.scalar(
            text("SELECT id FROM tasks WHERE recurrence_of_task_id = :id"),
            {"id": series.old.task_id},
        )
        await service.retarget_due_journal(
            user_id=USER_ID,
            task_id=copy_id,
            due_journal_id=series.old.journals[3],
            transaction=async_connection,
            now=FIRST_WEEK - timedelta(days=1),
        )
        await service.detach_intermediate_journal(
            user_id=USER_ID,
            task_id=copy_id,
            journal_id=series.old.journals[1],
            transaction=async_connection,
        )

        await series.merge(0, 1, 2, 3)

        assert await series.rows() == [Row(OPEN, 0, True), Row(OPEN, 3, True)]

    async def test_a_kept_twin_of_a_redated_copy_stays_where_the_user_put_it(
        self, async_connection: AsyncConnection, service: TaskService
    ) -> None:
        series = await _two_series(async_connection, both_have_task=True)
        await _cancel(async_connection, series.old, 0)
        await _cancel(async_connection, series.new, 0, 1)
        copy_id = await async_connection.scalar(
            text("SELECT id FROM tasks WHERE recurrence_of_task_id = :id"),
            {"id": series.old.task_id},
        )
        await service.retarget_due_journal(
            user_id=USER_ID,
            task_id=copy_id,
            due_journal_id=series.old.journals[2],
            transaction=async_connection,
            now=FIRST_WEEK - timedelta(days=1),
        )
        await service.detach_intermediate_journal(
            user_id=USER_ID,
            task_id=copy_id,
            journal_id=series.old.journals[1],
            transaction=async_connection,
        )
        await series.merge(0, 1, 2, 3)
        merged = await series.rows()
        assert _recurring_open(merged) == [Row(OPEN, 2, True)]

        await set_event_state(
            async_connection, series.new.journals[1], EventState.CONFIRMED
        )
        await cancellation_service_on(async_connection).settle(
            [series.new.series_id],
            user_id=USER_ID,
            transaction=async_connection,
            source=Provenance.GOOGLE_CALENDAR,
            changed_by="google",
        )

        assert await series.rows() == merged

    async def test_a_removed_copy_is_not_made_again(
        self, async_connection: AsyncConnection
    ) -> None:
        """The cancelled days are left apart, so only the copies are identical."""
        series = await _two_series(async_connection, both_have_task=True)
        await _cancel(async_connection, series.old, 0)
        await _cancel(async_connection, series.new, 0)
        await series.merge(1, 2, 3)
        merged = await series.rows()
        assert _recurring_open(merged) == [Row(OPEN, 1, True)]

        joined = await seed_member(
            async_connection,
            await seed_series(async_connection, name="Elsewhere"),
            title="Weekly review",
            start=WEEKS[3] + timedelta(weeks=1),
        )
        await add_to_series(async_connection, series.new.series_id, joined)
        await cancellation_service_on(async_connection).settle(
            [series.new.series_id],
            user_id=USER_ID,
            transaction=async_connection,
            source=Provenance.GOOGLE_CALENDAR,
            changed_by="google",
        )

        assert await series.rows() == merged


class TestAJournalMergeOverlapsAnotherWrite:
    """It waits for the series holding nothing the other write still needs."""

    async def test_deleting_the_series(self, async_engine: AsyncEngine) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):

            async def hold(conn: AsyncConnection) -> None:
                await SqlJournalSeriesRepository(conn).lock_series(
                    [weekly.series_id], owner
                )

            async def merge(conn: AsyncConnection) -> None:
                await _merge_journals(
                    conn, target_id=weekly.journals[1], source_id=weekly.journals[0]
                )

            async def delete(conn: AsyncConnection) -> None:
                await build_journal_series_service(conn).delete_series(
                    weekly.series_id, owner, conn
                )

            await overlap(async_engine, hold, merge, then=delete)

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [Row(OPEN, 1, False)]

    async def test_editing_a_waiting_task_on_a_list_of_the_merged_journal(
        self, async_engine: AsyncEngine
    ) -> None:
        """An edit holds its task, then shares the task's list."""
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                for journal_id in weekly.journals:
                    await set_event_state(
                        setup, journal_id, EventState.CONFIRMED, user_id=owner
                    )
                await setup.execute(
                    text(
                        "UPDATE task_lists SET associated_journal_id = :j WHERE id = :l"
                    ),
                    {"j": weekly.journals[2], "l": weekly.list_id},
                )
                await _cancel(setup, weekly, 0, user_id=owner)

            async def hold_task(conn: AsyncConnection) -> None:
                await SqlTaskRepository(conn).find_by_id_for_update(
                    weekly.task_id, owner
                )

            async def share_list(conn: AsyncConnection) -> None:
                await SqlTaskListRepository(conn).find_by_id_for_share(
                    weekly.list_id, owner
                )

            async def merge(conn: AsyncConnection) -> None:
                await _merge_journals(
                    conn, target_id=weekly.journals[3], source_id=weekly.journals[2]
                )

            await overlap(async_engine, hold_task, merge, then=share_list)

            async with async_engine.connect() as check:
                merged = await SqlTaskListRepository(check).find_by_id(
                    weekly.list_id, owner
                )
            assert merged is not None
            assert merged.associated_journal_id == weekly.journals[3]

    async def test_cancelling_an_event_whose_next_week_has_the_lower_id(
        self, async_engine: AsyncEngine
    ) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                earlier = await seed_member(
                    setup,
                    weekly.series_id,
                    title="Weekly review",
                    start=FIRST_WEEK - timedelta(weeks=1),
                    user_id=owner,
                )
                await setup.execute(
                    text("UPDATE tasks SET due_journal_id = :due WHERE id = :id"),
                    {"due": earlier, "id": weekly.task_id},
                )
                await set_event_state(
                    setup, weekly.journals[0], EventState.CONFIRMED, user_id=owner
                )
            weekly.journals.append(earlier)
            watches: list[EventWatch] = []

            async def hold(conn: AsyncConnection) -> None:
                watches.append(
                    await cancellation_service_on(conn).watch(
                        [earlier],
                        user_id=owner,
                        transaction=conn,
                        source=Provenance.UI,
                        changed_by="ui",
                    )
                )

            async def cancel(conn: AsyncConnection) -> None:
                await set_event_state(
                    conn, earlier, EventState.CANCELLED, user_id=owner
                )
                await watches[0].settle()

            async def merge(conn: AsyncConnection) -> None:
                await _merge_journals(
                    conn, target_id=weekly.journals[0], source_id=earlier
                )

            await overlap(async_engine, hold, merge, then=cancel)

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [
                    Row(CANCELLED, 0, False),
                    Row(OPEN, 0, True),
                ]
