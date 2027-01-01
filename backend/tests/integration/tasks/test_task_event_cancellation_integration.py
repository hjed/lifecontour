"""What cancelling or restoring an event does to the recurring task due in it.

The task is cancelled with its event and keeps its recurrence, which is what
marks it as *waiting*; its copy carries the routine on in the next live journal.
"""

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple

import pytest
import pytest_asyncio
from core_shared.models.history import Provenance
from core_shared.models.journals import EventState
from core_shared.models.tasks import (
    IntervalRecurrence,
    RecurrenceInterval,
    RecurrenceIntervalUnit,
    Task,
    TaskStatus,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.journal.models.series_merge import SeriesMergePolicies
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.services.task_service import TaskService
from app.infrastructure.unit_of_work import unit_of_work
from tests.integration.concurrency_helpers import overlap
from tests.integration.series_merge_seeding import seed_member
from tests.integration.tasks.task_seeding import (
    FIXED_PAST_INSTANT,
    OTHER_USER_ID,
    USER_ID,
    cancellation_service_on,
    create_contact,
    create_list_task,
    delete_journal,
    link_contact,
    link_intermediate_journal,
    linked_contact_ids,
    seed_series,
    seed_task_list,
    seed_task_list_id,
    service_on,
    task_events,
)
from tests.integration.tasks.weekly_series_seeding import (
    FIRST_WEEK,
    WEEKS,
    Row,
    Weekly,
    committed_weekly,
    open_tasks,
    routine,
    seed_weekly,
    set_event_state,
)
from tests.journal_service_factory import (
    build_journal_series_merge_service,
    build_journal_series_service,
)
from tests.task_list_service_factory import build_task_list_service

OPEN = TaskStatus.NOT_DONE
DONE = TaskStatus.DONE
CANCELLED = TaskStatus.CANCELLED

NOW = FIRST_WEEK - timedelta(days=1)


class Moved(NamedTuple):
    """A copy, and the list it was moved to."""

    copy_id: int
    list_id: int


@dataclass(frozen=True)
class Routine:
    """A weekly routine, with what a user or a calendar can do to it."""

    conn: AsyncConnection
    service: TaskService
    weekly: Weekly
    user_id: str = USER_ID

    async def rows(self) -> list[Row]:
        return await routine(self.conn, self.weekly)

    async def cancel(self, *weeks: int) -> None:
        await self._change(EventState.CANCELLED, weeks)

    async def restore(self, *weeks: int) -> None:
        await self._change(EventState.CONFIRMED, weeks)

    async def settle(self) -> None:
        await self._change(EventState.CONFIRMED, ())

    async def _change(self, state: EventState, weeks: tuple[int, ...]) -> None:
        journals = [self.weekly.journals[week] for week in weeks]
        cancellation = cancellation_service_on(self.conn)
        series_ids = await cancellation.hold_series(
            journals or self.weekly.journals, self.user_id
        )
        for journal_id in journals:
            await self.conn.execute(
                text("SELECT 1 FROM journals WHERE id = :id FOR UPDATE"),
                {"id": journal_id},
            )
            await set_event_state(self.conn, journal_id, state, user_id=self.user_id)
        await cancellation.settle(
            series_ids,
            user_id=self.user_id,
            cancelled_journal_ids=journals if state is EventState.CANCELLED else (),
            transaction=self.conn,
            source=Provenance.GOOGLE_CALENDAR,
            changed_by="google",
            now=NOW,
        )

    async def join(self, start: datetime) -> None:
        self.weekly.journals.append(
            await seed_member(
                self.conn,
                self.weekly.series_id,
                title="Weekly review",
                start=start,
                user_id=self.user_id,
            )
        )
        await self.settle()

    async def lose_journal(self, week: int) -> None:
        """Delete the week's journal, undating its tasks as the service does."""
        journal_id = self.weekly.journals[week]
        await self.conn.execute(
            text("UPDATE tasks SET due_journal_id = NULL WHERE due_journal_id = :id"),
            {"id": journal_id},
        )
        await delete_journal(self.conn, journal_id)

    async def move_copy(self, *, archived_at: datetime | None = None) -> Moved:
        """Move the copy to a list of its own."""
        copy = await self.task(1)
        elsewhere = await seed_task_list(
            self.conn, "Elsewhere", archived_at=archived_at, user_id=self.user_id
        )
        assert copy.id is not None and elsewhere.id is not None
        await self.conn.execute(
            text("UPDATE tasks SET task_list_id = :list WHERE id = :id"),
            {"list": elsewhere.id, "id": copy.id},
        )
        return Moved(copy.id, elsewhere.id)

    async def archive(self, *, archived: bool) -> None:
        """Archive the routine's list, or take it out of the archive."""
        await self.conn.execute(
            text("UPDATE task_lists SET archived_at = :at WHERE id = :id"),
            {
                "at": FIXED_PAST_INSTANT if archived else None,
                "id": self.weekly.list_id,
            },
        )

    async def recurs(self, task_id: int) -> bool:
        mode = await self.conn.scalar(
            text("SELECT recurrence_mode FROM tasks WHERE id = :id"), {"id": task_id}
        )
        return mode is not None

    async def task(self, index: int) -> Task:
        ids = await self.conn.scalars(
            text("SELECT id FROM tasks WHERE task_list_id = :id ORDER BY id"),
            {"id": self.weekly.list_id},
        )
        task = await SqlTaskRepository(self.conn).find_by_id(
            ids.all()[index], self.user_id
        )
        assert task is not None
        return task

    async def set_status(self, index: int, status: TaskStatus) -> Task:
        task = await self.task(index)
        assert task.id is not None
        return await self.service.update_task(
            user_id=self.user_id,
            task_id=task.id,
            status=status,
            transaction=self.conn,
            now=NOW,
        )


@pytest_asyncio.fixture
async def list_id(async_connection: AsyncConnection) -> int:
    return await seed_task_list_id(async_connection)


@pytest_asyncio.fixture
async def weekly(
    async_connection: AsyncConnection, service: TaskService, list_id: int
) -> Routine:
    """Four weeks, the open task due in the first."""
    return Routine(
        async_connection, service, await seed_weekly(async_connection, list_id)
    )


@pytest_asyncio.fixture
async def last_week(
    async_connection: AsyncConnection, service: TaskService, list_id: int
) -> Routine:
    """Four weeks, the open task due in the last."""
    return Routine(
        async_connection,
        service,
        await seed_weekly(async_connection, list_id, due_week=3),
    )


class TestTheEventIsCancelled:
    async def test_its_task_is_cancelled_and_copied_to_the_next_live_week(
        self, weekly: Routine
    ) -> None:
        contact_id = await create_contact(weekly.conn)
        await link_contact(
            weekly.conn, task_id=weekly.weekly.task_id, contact_id=contact_id
        )

        await weekly.cancel(0)

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 1, True)]
        copy = await weekly.task(1)
        assert copy.id is not None
        assert copy.recurrence_of_task_id == weekly.weekly.task_id
        assert await linked_contact_ids(weekly.conn, copy.id) == [contact_id]

    async def test_both_changes_are_announced_as_the_callers(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)

        cancelled, created = await task_events(weekly.conn)
        assert cancelled.payload["changed_fields"] == {
            "status": ["not_done", "cancelled"]
        }
        assert created.event_type == "TaskCreated"
        for event in (cancelled, created):
            assert event.payload["source"] == Provenance.GOOGLE_CALENDAR.value
            assert event.payload["changed_by"] == "google"

    @pytest.mark.parametrize("calls", [[(0, 1)], [(0,), (1,)], [(1,), (0,)]])
    async def test_several_in_a_row_leave_one_copy_after_them(
        self, weekly: Routine, calls: list[tuple[int, ...]]
    ) -> None:
        for weeks in calls:
            await weekly.cancel(*weeks)

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 2, True)]

    async def test_with_no_live_week_left_it_waits_for_one(
        self, last_week: Routine
    ) -> None:
        await last_week.cancel(3)
        assert await last_week.rows() == [Row(CANCELLED, 3, True)]

        await last_week.join(WEEKS[3] + timedelta(weeks=1))

        assert await last_week.rows() == [Row(CANCELLED, 3, True), Row(OPEN, 4, True)]

    @pytest.mark.parametrize("order", [(0, 1, 2, 3), (3, 2, 1, 0), (1, 3, 0, 2)])
    async def test_cancelling_every_week_leaves_nothing_open(
        self, weekly: Routine, order: tuple[int, ...]
    ) -> None:
        for week in order:
            await weekly.cancel(week)

        rows = await weekly.rows()
        assert rows[0] == Row(CANCELLED, 0, True)
        assert set(rows) == {rows[0]}

    async def test_tasks_that_do_not_recur_in_a_series_keep_their_status(
        self, weekly: Routine
    ) -> None:
        for recurrence in (
            None,
            IntervalRecurrence(
                interval=RecurrenceInterval(count=1, unit=RecurrenceIntervalUnit.WEEK)
            ),
        ):
            await create_list_task(
                weekly.conn,
                task_list_id=weekly.weekly.list_id,
                due_journal_id=weekly.weekly.journals[2],
                recurrence=recurrence,
            )

        await weekly.cancel(2)

        assert await weekly.rows() == [
            Row(OPEN, 0, True),
            Row(OPEN, 2, False),
            Row(OPEN, 2, True),
        ]

    async def test_a_copy_from_an_earlier_completion_does_not_stand_in(
        self, weekly: Routine
    ) -> None:
        older = await create_list_task(
            weekly.conn,
            task_list_id=weekly.weekly.list_id,
            due_journal_id=weekly.weekly.journals[3],
            status=DONE,
            recurrence_of_task_id=weekly.weekly.task_id,
        )
        await weekly.conn.execute(
            text(
                "UPDATE tasks SET created_at = now() - interval '1 day' WHERE id = :id"
            ),
            {"id": older},
        )

        await weekly.cancel(0)

        assert await weekly.rows() == [
            Row(CANCELLED, 0, True),
            Row(DONE, 3, False),
            Row(OPEN, 1, True),
        ]

    async def test_a_waiting_copy_gives_the_routine_up_from_an_archived_list(
        self, weekly: Routine
    ) -> None:
        """Otherwise both would recur once that list was restored."""
        await weekly.cancel(0)
        await weekly.cancel(1, 2, 3)
        copy = await weekly.move_copy(archived_at=FIXED_PAST_INSTANT)

        await weekly.restore(0)

        assert await weekly.rows() == [Row(OPEN, 0, True)]
        assert not await weekly.recurs(copy.copy_id)

    async def test_an_archived_lists_task_is_left_alone(self, weekly: Routine) -> None:
        await weekly.archive(archived=True)

        await weekly.cancel(0)

        assert await weekly.rows() == [Row(OPEN, 0, True)]

    async def test_a_task_due_outside_its_series_keeps_its_status(
        self, async_connection: AsyncConnection, service: TaskService, list_id: int
    ) -> None:
        elsewhere = await seed_weekly(async_connection, list_id)
        weekly = Routine(
            async_connection,
            service,
            await seed_weekly(async_connection, list_id, due_week=None),
        )
        await async_connection.execute(
            text("UPDATE tasks SET due_journal_id = :journal WHERE id = :id"),
            {"journal": elsewhere.journals[0], "id": weekly.weekly.task_id},
        )

        await Routine(async_connection, service, elsewhere).cancel(0)

        task = await SqlTaskRepository(async_connection).find_by_id(
            weekly.weekly.task_id, USER_ID
        )
        assert task is not None
        assert (task.status, task.recurrence) == (OPEN, weekly.weekly.recurrence)

    async def test_another_users_series_is_not_reached(
        self, async_connection: AsyncConnection, service: TaskService, weekly: Routine
    ) -> None:
        """Named outright: :meth:`hold_series` would not find it for them."""
        await set_event_state(
            async_connection, weekly.weekly.journals[0], EventState.CANCELLED
        )

        await cancellation_service_on(async_connection).settle(
            [weekly.weekly.series_id],
            user_id=OTHER_USER_ID,
            cancelled_journal_ids=[weekly.weekly.journals[0]],
            transaction=async_connection,
            source=Provenance.GOOGLE_CALENDAR,
            changed_by="google",
            now=NOW,
        )

        assert await weekly.rows() == [Row(OPEN, 0, True)]


class TestTheEventIsRestored:
    async def test_with_its_copy_open_the_task_returns_as_a_one_off(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await weekly.restore(0)

        assert await weekly.rows() == [Row(OPEN, 0, False), Row(OPEN, 1, True)]

    async def test_with_its_copy_done_the_task_returns_as_a_one_off(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await weekly.set_status(1, DONE)
        await weekly.restore(0)

        assert await weekly.rows() == [
            Row(OPEN, 0, False),
            Row(DONE, 1, True),
            Row(OPEN, 2, True),
        ]

    async def test_with_its_copy_cancelled_by_hand_neither_recurs(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await weekly.set_status(1, CANCELLED)
        await weekly.restore(0)

        assert await weekly.rows() == [Row(OPEN, 0, False), Row(CANCELLED, 1, False)]

    async def test_with_its_copy_waiting_too_the_task_takes_the_routine_back(
        self, weekly: Routine
    ) -> None:
        for week in range(4):
            await weekly.cancel(week)
        await weekly.restore(0)

        assert await weekly.rows() == [Row(OPEN, 0, True), Row(CANCELLED, 0, False)]

    async def test_with_no_copy_the_task_recurs_as_before(
        self, last_week: Routine
    ) -> None:
        await last_week.cancel(3)
        await last_week.restore(3)

        assert await last_week.rows() == [Row(OPEN, 3, True)]

    async def test_restoring_only_a_later_week_brings_the_copy_back_to_it(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0, 1)
        await weekly.restore(1)

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 1, True)]

    async def test_a_waiting_copy_reopens_in_the_week_restored(
        self, weekly: Routine
    ) -> None:
        for week in range(4):
            await weekly.cancel(week)
        await weekly.restore(2)

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 2, True)]

    async def test_restored_in_the_archive_it_takes_the_routine_from_a_copy_cancelled_later(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await weekly.archive(archived=True)
        await weekly.restore(0)
        await weekly.archive(archived=False)

        await weekly.cancel(1)

        assert await weekly.rows() == [Row(OPEN, 0, True), Row(CANCELLED, 1, False)]

    async def test_a_waiting_copy_that_recurs_in_another_series_keeps_doing_so(
        self, async_connection: AsyncConnection, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        copy = await weekly.task(1)
        assert copy.id is not None
        other = await seed_series(async_connection, "Other")
        await async_connection.execute(
            text("""
                INSERT INTO journal_series_members (series_id, journal_id)
                VALUES (:series_id, :journal_id)
            """),
            {"series_id": other, "journal_id": weekly.weekly.journals[1]},
        )
        await async_connection.execute(
            text("UPDATE tasks SET recurrence_series_id = :series_id WHERE id = :id"),
            {"series_id": other, "id": copy.id},
        )
        await weekly.cancel(1)

        await weekly.restore(0)

        assert await weekly.rows() == [Row(OPEN, 0, False), Row(CANCELLED, 1, True)]

    async def test_a_task_cancelled_by_hand_stays_cancelled(
        self, weekly: Routine
    ) -> None:
        await weekly.set_status(0, CANCELLED)
        await weekly.cancel(0)
        await weekly.restore(0)

        assert await weekly.rows() == [Row(CANCELLED, 0, False)]


class TestTheUserChangesTheCopy:
    @staticmethod
    async def _redate(weekly: Routine, index: int, week: int) -> None:
        task = await weekly.task(index)
        assert task.id is not None
        await weekly.service.retarget_due_journal(
            user_id=USER_ID,
            task_id=task.id,
            due_journal_id=weekly.weekly.journals[week],
            transaction=weekly.conn,
            now=NOW,
        )

    async def test_an_edited_copy_still_moves_with_the_events(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        copy = await weekly.task(1)
        assert copy.id is not None
        await weekly.service.update_task(
            user_id=USER_ID, task_id=copy.id, text="reworded", transaction=weekly.conn
        )

        await weekly.cancel(1)

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 2, True)]
        assert (await weekly.task(1)).text == "reworded"

    async def test_moving_it_leaves_no_link_to_the_week_it_left(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await weekly.cancel(1)

        copy = await weekly.task(1)
        assert copy.id is not None
        assert (
            await SqlTaskRepository(weekly.conn).list_intermediate_journal_ids(
                copy.id, USER_ID
            )
            == []
        )

    async def test_a_redated_copy_stays_where_it_was_put(self, weekly: Routine) -> None:
        await weekly.cancel(0)
        await self._redate(weekly, 1, 3)

        await weekly.settle()
        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 3, True)]

        await weekly.restore(0)
        assert await weekly.rows() == [Row(OPEN, 0, False), Row(OPEN, 3, True)]

    async def test_a_copy_moved_onto_the_cancelled_event_stays_beside_its_task(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await self._redate(weekly, 1, 0)

        await weekly.restore(0)

        assert await weekly.rows() == [Row(OPEN, 0, False), Row(OPEN, 0, True)]

    async def test_a_redated_copy_stays_once_its_link_to_the_old_week_is_removed(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await self._redate(weekly, 1, 3)
        copy = await weekly.task(1)
        assert copy.id is not None
        assert await weekly.service.detach_intermediate_journal(
            user_id=USER_ID,
            task_id=copy.id,
            journal_id=weekly.weekly.journals[1],
            transaction=weekly.conn,
        )

        await weekly.settle()

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 3, True)]

    async def test_a_redated_copy_stays_once_the_old_week_is_deleted(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await self._redate(weekly, 1, 3)
        await weekly.lose_journal(1)

        await weekly.settle()

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 3, True)]

    async def test_a_copy_dated_after_losing_its_journal_stays_there(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await weekly.lose_journal(1)
        await self._redate(weekly, 1, 3)

        await weekly.settle()

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 3, True)]

    async def test_a_copy_only_linked_to_a_journal_still_moves_with_the_events(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        copy = await weekly.task(1)
        assert copy.id is not None
        await link_intermediate_journal(
            weekly.conn, task_id=copy.id, journal_id=weekly.weekly.journals[3]
        )

        await weekly.cancel(1)

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 2, True)]

    async def test_a_redated_copy_is_cancelled_with_its_new_event(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await self._redate(weekly, 1, 2)
        await weekly.cancel(2)
        expected = [Row(CANCELLED, 2, True), Row(OPEN, 3, True)]
        assert await weekly.rows() == [Row(CANCELLED, 0, True), *expected]

        await weekly.restore(0)

        assert await weekly.rows() == [Row(OPEN, 0, False), *expected]

    async def test_deleting_it_ends_the_routine(self, weekly: Routine) -> None:
        await weekly.cancel(0)
        copy = await weekly.task(1)
        assert copy.id is not None

        await weekly.service.delete_task(
            user_id=USER_ID, task_id=copy.id, transaction=weekly.conn
        )
        await weekly.settle()

        assert await weekly.rows() == [Row(CANCELLED, 0, False)]
        ended = (await task_events(weekly.conn, task_id=weekly.weekly.task_id))[-1]
        assert ended.payload["changed_fields"] == {
            "recurrence": [f"series:{weekly.weekly.series_id}", None]
        }

    async def test_deleting_it_ends_the_routine_of_a_task_on_an_archived_list(
        self, weekly: Routine
    ) -> None:
        """Otherwise the copy would come back once that list was restored."""
        await weekly.cancel(0)
        copy = await weekly.move_copy()
        await weekly.archive(archived=True)

        await weekly.service.delete_task(
            user_id=USER_ID, task_id=copy.copy_id, transaction=weekly.conn
        )

        assert await weekly.rows() == [Row(CANCELLED, 0, False)]

    async def test_deleting_the_list_it_was_moved_to_ends_the_routine(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        copy = await weekly.move_copy()

        await build_task_list_service(weekly.conn).delete_task_list(
            user_id=USER_ID,
            task_list_id=copy.list_id,
            transaction=weekly.conn,
            source=Provenance.UI,
            changed_by="ui",
        )
        await weekly.settle()

        assert await weekly.rows() == [Row(CANCELLED, 0, False)]
        ended = (await task_events(weekly.conn, task_id=weekly.weekly.task_id))[-1]
        assert ended.payload["changed_fields"] == {
            "recurrence": [f"series:{weekly.weekly.series_id}", None]
        }
        assert ended.payload["source"] == Provenance.UI.value

    async def test_deleting_the_list_of_an_earlier_completions_copy_leaves_the_wait(
        self, weekly: Routine
    ) -> None:
        await weekly.set_status(0, DONE)
        earlier = await weekly.move_copy()
        await weekly.conn.execute(
            text(
                "UPDATE tasks SET created_at = created_at - interval '1 day' "
                "WHERE id = :id"
            ),
            {"id": earlier.copy_id},
        )
        await weekly.set_status(0, OPEN)
        await weekly.conn.execute(
            text(
                "UPDATE tasks SET recurrence_mode = 'series', "
                "recurrence_series_id = :series WHERE id = :id"
            ),
            {"series": weekly.weekly.series_id, "id": weekly.weekly.task_id},
        )
        await weekly.cancel(0)

        await build_task_list_service(weekly.conn).delete_task_list(
            user_id=USER_ID, task_list_id=earlier.list_id, transaction=weekly.conn
        )

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 1, True)]

    async def test_losing_its_journal_leaves_it_undated(self, weekly: Routine) -> None:
        await weekly.cancel(0)
        await weekly.lose_journal(1)

        await weekly.settle()

        assert await weekly.rows() == [Row(CANCELLED, 0, True), Row(OPEN, None, True)]


class TestTheUserChangesTheWaitingTask:
    async def test_with_its_journal_deleted_the_copy_follows_its_own_event(
        self, weekly: Routine
    ) -> None:
        await weekly.cancel(0)
        await weekly.lose_journal(0)

        await weekly.cancel(1)

        assert await weekly.rows() == [
            Row(CANCELLED, None, True),
            Row(CANCELLED, 1, True),
            Row(OPEN, 2, True),
        ]

    @pytest.mark.parametrize("status", [OPEN, DONE])
    async def test_acting_on_it_leaves_the_routine_with_its_open_copy(
        self, weekly: Routine, status: TaskStatus
    ) -> None:
        await weekly.cancel(0)

        await weekly.set_status(0, status)

        expected = [Row(status, 0, False), Row(OPEN, 1, True)]
        assert await weekly.rows() == expected
        await weekly.settle()
        assert await weekly.rows() == expected

    async def test_reopening_it_takes_the_routine_from_a_waiting_copy(
        self, weekly: Routine
    ) -> None:
        for week in range(4):
            await weekly.cancel(week)

        await weekly.set_status(0, OPEN)
        await weekly.settle()

        assert await weekly.rows() == [Row(OPEN, 0, True), Row(CANCELLED, 0, False)]

    async def test_reopened_it_stays_open_when_another_journal_joins(
        self, last_week: Routine
    ) -> None:
        await last_week.cancel(3)
        await last_week.set_status(0, OPEN)

        await last_week.join(WEEKS[3] + timedelta(weeks=1))

        assert await last_week.rows() == [Row(OPEN, 3, True)]

    async def test_redating_it_ends_the_routine(self, last_week: Routine) -> None:
        await last_week.cancel(3)

        await last_week.service.update_task(
            user_id=USER_ID,
            task_id=last_week.weekly.task_id,
            due_date=date(2026, 9, 30),
            transaction=last_week.conn,
            now=NOW,
        )
        await last_week.join(WEEKS[3] + timedelta(weeks=1))

        assert await last_week.rows() == [Row(CANCELLED, None, False)]

    @pytest.mark.parametrize("status", [OPEN, DONE])
    async def test_redating_it_while_changing_its_status_ends_the_routine(
        self, weekly: Routine, status: TaskStatus
    ) -> None:
        await weekly.cancel(0)
        await weekly.cancel(1, 2, 3)

        await weekly.service.update_task(
            user_id=USER_ID,
            task_id=weekly.weekly.task_id,
            status=status,
            due_date=date(2026, 9, 30),
            transaction=weekly.conn,
            now=NOW,
        )

        assert await weekly.rows() == [
            Row(status, None, False),
            Row(CANCELLED, 0, True),
        ]


class TestAJournalJoinsTheSeries:
    async def test_out_of_order_joins_leave_one_copy_in_the_first(
        self, last_week: Routine
    ) -> None:
        await last_week.cancel(3)
        await last_week.join(WEEKS[3] + timedelta(weeks=3))
        await last_week.join(WEEKS[3] + timedelta(weeks=2))
        assert await last_week.rows() == [Row(CANCELLED, 3, True), Row(OPEN, 5, True)]

        await last_week.restore(3)

        assert await last_week.rows() == [Row(OPEN, 3, False), Row(OPEN, 5, True)]


class TestTheSeriesGoes:
    async def test_deleting_it_ends_the_wait(self, weekly: Routine) -> None:
        await weekly.cancel(0)
        await build_journal_series_service(weekly.conn).delete_series(
            weekly.weekly.series_id, USER_ID, weekly.conn
        )
        await weekly.restore(0)

        assert await weekly.rows() == [Row(CANCELLED, 0, False), Row(OPEN, 1, False)]


Write = Callable[[AsyncConnection], Coroutine[Any, Any, None]]


@pytest.mark.slow
class TestACancellationOverlapsAnotherWrite:
    @staticmethod
    def _routine(conn: AsyncConnection, owner: str, weekly: Weekly) -> Routine:
        return Routine(
            conn, service_on(conn, SqlUserSettingsRepository(conn)), weekly, owner
        )

    @pytest.mark.parametrize("cancel_first", [True, False])
    async def test_a_completion_never_copies_into_the_cancelled_week(
        self, async_engine: AsyncEngine, cancel_first: bool
    ) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):

            async def cancel(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).cancel(1)

            async def complete(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).set_status(0, DONE)

            await _overlap(async_engine, cancel, complete, cancel_first)

            async with async_engine.connect() as check:
                (copy,) = await open_tasks(check, weekly.list_id, owner)
            assert copy.due_journal_id == weekly.journals[2]

    @pytest.mark.parametrize("cancel_first", [True, False])
    async def test_a_series_merge_leaves_one_open_copy_in_the_survivor(
        self, async_engine: AsyncEngine, cancel_first: bool
    ) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                survivor = await seed_series(setup, "Survivor", user_id=owner)

            async def cancel(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).cancel(0)

            async def merge(conn: AsyncConnection) -> None:
                await build_journal_series_merge_service(conn).merge_series(
                    destination_series_id=survivor,
                    source_series_id=weekly.series_id,
                    user_id=owner,
                    policies=SeriesMergePolicies(),
                    pairs=[],
                    transaction=conn,
                )

            await _overlap(async_engine, cancel, merge, cancel_first)

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [
                    Row(CANCELLED, 0, True),
                    Row(OPEN, 1, True),
                ]
                (copy,) = await open_tasks(check, weekly.list_id, owner)
            assert copy.recurrence is not None
            assert copy.recurrence != weekly.recurrence

    @pytest.mark.parametrize("cancel_first", [True, False])
    async def test_a_journal_joining_gives_the_waiting_task_its_copy(
        self, async_engine: AsyncEngine, cancel_first: bool
    ) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                await self._routine(setup, owner, weekly).cancel(1, 2, 3)

            async def cancel(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).cancel(0)

            async def join(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).join(
                    WEEKS[3] + timedelta(weeks=1)
                )

            await _overlap(async_engine, cancel, join, cancel_first)

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [
                    Row(CANCELLED, 0, True),
                    Row(OPEN, 4, True),
                ]

    async def test_a_sync_begun_before_the_cancellation_makes_only_one_copy(
        self, async_engine: AsyncEngine
    ) -> None:
        """Its clock reads earlier than the moment the task was cancelled."""
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.connect() as sync, unit_of_work(sync):
                await sync.execute(text("SELECT now()"))
                async with async_engine.begin() as cancelling:
                    await self._routine(cancelling, owner, weekly).cancel(0, 1, 2, 3)
                syncing = self._routine(sync, owner, weekly)
                await syncing.join(WEEKS[3] + timedelta(weeks=1))
                await syncing.settle()

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [
                    Row(CANCELLED, 0, True),
                    Row(OPEN, 4, True),
                ]

    async def test_cancelling_the_copys_week_and_the_next_moves_it_past_both(
        self, async_engine: AsyncEngine
    ) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                await self._routine(setup, owner, weekly).cancel(0)

            async def cancel_copy(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).cancel(1)

            async def cancel_next(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).cancel(2)

            await overlap(async_engine, cancel_next, cancel_copy)

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [
                    Row(CANCELLED, 0, True),
                    Row(OPEN, 3, True),
                ]

    async def test_a_copy_being_redated_by_hand_is_not_moved(
        self, async_engine: AsyncEngine
    ) -> None:
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                await self._routine(setup, owner, weekly).cancel(0, 1)
            async with async_engine.connect() as read:
                copy = await self._routine(read, owner, weekly).task(1)

            async def redate(conn: AsyncConnection) -> None:
                assert copy.id is not None
                await self._routine(conn, owner, weekly).service.retarget_due_journal(
                    user_id=owner,
                    task_id=copy.id,
                    due_journal_id=weekly.journals[3],
                    transaction=conn,
                    now=NOW,
                )

            async def restore_earlier(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).restore(1)

            await overlap(async_engine, redate, restore_earlier)

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [
                    Row(CANCELLED, 0, True),
                    Row(OPEN, 3, True),
                ]

    async def test_it_waits_for_a_copy_holding_no_later_task(
        self, async_engine: AsyncEngine
    ) -> None:
        """A reorder of the list locks its open tasks in id order."""
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                await self._routine(setup, owner, weekly).cancel(0)
            async with async_engine.begin() as setup:
                copy = await self._routine(setup, owner, weekly).task(1)
                later_id = await create_list_task(
                    setup,
                    task_list_id=weekly.list_id,
                    due_journal_id=weekly.journals[1],
                    recurrence=weekly.recurrence,
                    user_id=owner,
                )
            assert copy.id is not None and copy.id < later_id

            def locking(task_id: int) -> Write:
                async def lock(conn: AsyncConnection) -> None:
                    await SqlTaskRepository(conn).find_by_id_for_update(task_id, owner)

                return lock

            async def cancel(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).cancel(1)

            await overlap(
                async_engine, locking(copy.id), cancel, then=locking(later_id)
            )

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [
                    Row(CANCELLED, 0, True),
                    Row(OPEN, 2, True),
                    Row(CANCELLED, 1, True),
                    Row(OPEN, 2, True),
                ]

    async def test_deleting_the_copy_waits_for_its_list_before_the_waiting_task(
        self, async_engine: AsyncEngine
    ) -> None:
        """A move of the waiting task onto that list locks the list first."""
        async with committed_weekly(async_engine) as (owner, weekly):
            async with async_engine.begin() as setup:
                await self._routine(setup, owner, weekly).cancel(0)
            async with async_engine.begin() as setup:
                copy = await self._routine(setup, owner, weekly).move_copy()

            async def lock_list(conn: AsyncConnection) -> None:
                await SqlTaskListRepository(conn).find_by_id_for_update(
                    copy.list_id, owner
                )

            async def lock_waiting(conn: AsyncConnection) -> None:
                await SqlTaskRepository(conn).find_by_id_for_update(
                    weekly.task_id, owner
                )

            async def delete(conn: AsyncConnection) -> None:
                await self._routine(conn, owner, weekly).service.delete_task(
                    user_id=owner, task_id=copy.copy_id, transaction=conn
                )

            await overlap(async_engine, lock_list, delete, then=lock_waiting)

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [Row(CANCELLED, 0, False)]


async def _overlap(
    engine: AsyncEngine, cancel: Write, other: Write, cancel_first: bool
) -> None:
    first, second = (cancel, other) if cancel_first else (other, cancel)
    await overlap(engine, first, second)
