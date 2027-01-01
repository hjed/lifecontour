"""Integration tests: completing a recurring task makes its next copy.

Driven through ``TaskService`` against real PostgreSQL. What the copy keeps and
how it is dated is the domain rule's (``test_recurring_copy.py``); these prove
that a completion stores it, links its people and announces it, that nothing
else makes one, that undoing the completion leaves it to carry the routine on,
and that a failure leaves the task open.

Nothing in the product can set a recurrence yet, so every test seeds it.
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from core_shared.models.history import Provenance
from core_shared.models.tasks import (
    IntervalRecurrence,
    NoDateRecurrence,
    RecurrenceInterval,
    RecurrenceIntervalUnit,
    Task,
    TaskIcon,
    TaskListArchivedError,
    TaskRecurrence,
    TaskStatus,
)
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.contacts.adapters.sql.contact_repository import SqlContactRepository
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.services.daily_summary_invalidation_service import (
    DailySummaryInvalidationService,
)
from app.core.journal.services.daily_summary_repository import (
    JournalDailySummaryRepository,
)
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.settings.models import UserSettings
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.services.task_service import TaskService
from app.infrastructure.unit_of_work import unit_of_work
from tests.integration.concurrency_helpers import (
    backend_pid,
    bounded,
    overlap,
    settle,
    wait_until_blocked_on_a_lock,
)
from tests.integration.tasks.task_seeding import (
    USER_ID,
    committed_task_list,
    create_contact,
    create_journal,
    create_list_task,
    intermediate_journal_ids,
    link_contact,
    link_intermediate_journal,
    linked_contact_ids,
    seed_task_list_id,
    service_on,
    stored_status,
    task_events,
    task_state,
)

pytestmark = pytest.mark.integration


def _every(count: int, unit: RecurrenceIntervalUnit) -> IntervalRecurrence:
    return IntervalRecurrence(interval=RecurrenceInterval(count=count, unit=unit))


EVERY_DAY = _every(1, RecurrenceIntervalUnit.DAY)


async def _seed_recurring(
    conn: AsyncConnection,
    recurrence: TaskRecurrence | None = EVERY_DAY,
    *,
    status: TaskStatus = TaskStatus.NOT_DONE,
) -> tuple[int, int]:
    """A task on a list of its own; ``(task_list_id, task_id)``."""
    list_id = await seed_task_list_id(conn)
    task_id = await create_list_task(
        conn, task_list_id=list_id, recurrence=recurrence, status=status
    )
    return list_id, task_id


async def _set_status(
    service: TaskService, conn: AsyncConnection, task_id: int, status: TaskStatus
) -> Task:
    return await service.set_status(
        user_id=USER_ID, task_id=task_id, status=status, transaction=conn
    )


async def _open_tasks(conn: AsyncConnection, list_id: int) -> list[Task]:
    return await SqlTaskRepository(conn).find_open_tasks_on_list(list_id, USER_ID)


class TestCompletingMakesTheNextCopy:
    async def test_the_copy_inherits_the_edited_task_and_its_people(
        self,
        service: TaskService,
        async_connection: AsyncConnection,
        journal_repository: SqlJournalRepository,
    ) -> None:
        """A reword in the same call is what the copy says; journals stay behind."""
        list_id = await seed_task_list_id(async_connection)
        creating_id = await create_journal(journal_repository, days_offset=-3)
        mentioned_id = await create_journal(journal_repository, days_offset=-2)
        above = await create_list_task(async_connection, task_list_id=list_id)
        task_id = await create_list_task(
            async_connection,
            task_list_id=list_id,
            position=1,
            creating_journal_id=creating_id,
            flagged=True,
            icon=TaskIcon.STAR,
            recurrence=NoDateRecurrence(),
        )
        below = await create_list_task(
            async_connection, task_list_id=list_id, position=2
        )
        await link_intermediate_journal(
            async_connection, task_id=task_id, journal_id=mentioned_id
        )
        people = [await create_contact(async_connection) for _ in range(2)]
        for contact_id in reversed(people):
            await link_contact(async_connection, task_id=task_id, contact_id=contact_id)

        completed = await service.update_task(
            user_id=USER_ID,
            task_id=task_id,
            text="water the ferns",
            status=TaskStatus.DONE,
            transaction=async_connection,
        )

        assert completed.id == task_id
        assert completed.status is TaskStatus.DONE
        assert completed.recurrence == NoDateRecurrence()
        first, copy, last = await _open_tasks(async_connection, list_id)
        assert (first.id, last.id) == (above, below)
        assert copy.id is not None
        assert copy == Task(
            id=copy.id,
            user_id=USER_ID,
            text="water the ferns",
            task_list_id=list_id,
            position=1,
            flagged=True,
            icon=TaskIcon.STAR,
            recurrence=NoDateRecurrence(),
            recurrence_of_task_id=task_id,
            created_at=copy.created_at,
            updated_at=copy.updated_at,
        )
        assert sorted(await linked_contact_ids(async_connection, copy.id)) == people
        assert await intermediate_journal_ids(async_connection, copy.id) == []

    async def test_an_interval_counts_from_the_users_own_completion_day(
        self,
        service: TaskService,
        async_connection: AsyncConnection,
        user_settings_repository: SqlUserSettingsRepository,
    ) -> None:
        """14:00 UTC on the 20th is already the 21st in Sydney."""
        await user_settings_repository.save(
            UserSettings(user_id=USER_ID, timezone="Australia/Sydney")
        )
        list_id, task_id = await _seed_recurring(
            async_connection, _every(2, RecurrenceIntervalUnit.WEEK)
        )

        await service.update_task(
            user_id=USER_ID,
            task_id=task_id,
            status=TaskStatus.DONE,
            transaction=async_connection,
            now=datetime(2026, 11, 20, 14, 0, tzinfo=UTC),
        )

        (copy,) = await _open_tasks(async_connection, list_id)
        assert copy.due_date == date(2026, 12, 5)

    async def test_the_completion_then_the_copy_are_announced_as_the_callers(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        """Its people are linked lowest id first, whichever was named first: the
        order a contact merge locks them in."""
        list_id, task_id = await _seed_recurring(async_connection)
        people = [await create_contact(async_connection) for _ in range(2)]
        for day, contact_id in enumerate(reversed(people), start=1):
            await link_contact(
                async_connection,
                task_id=task_id,
                contact_id=contact_id,
                linked_at=datetime(2026, 11, day, tzinfo=UTC),
            )

        await service.set_status(
            user_id=USER_ID,
            task_id=task_id,
            status=TaskStatus.DONE,
            transaction=async_connection,
            source=Provenance.MCP,
            changed_by="mcp",
        )

        (copy,) = await _open_tasks(async_connection, list_id)
        updated, created = await task_events(async_connection)
        assert (updated.event_type, updated.aggregate_id) == ("TaskUpdated", task_id)
        assert updated.payload["changed_fields"] == {"status": ["not_done", "done"]}
        assert (created.event_type, created.aggregate_id) == ("TaskCreated", copy.id)
        assert created.payload["recurrence"] == "interval:1:day"
        assert created.payload["recurrence_of_task_id"] == task_id
        assert created.payload["contact_ids"] == people
        assert created.payload["source"] == Provenance.MCP.value
        assert created.payload["changed_by"] == "mcp"

    async def test_the_copys_created_event_refreshes_todays_summary(
        self,
        service: TaskService,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        journal_repository: SqlJournalRepository,
    ) -> None:
        """Due tomorrow, so it joins the week today's briefing covers."""
        list_id, task_id = await _seed_recurring(async_connection)
        await _set_status(service, async_connection, task_id, TaskStatus.DONE)
        (copy,) = await _open_tasks(async_connection, list_id)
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

        assert copy.due_date is not None
        today = copy.due_date - timedelta(days=1)
        summaries.invalidate_for_range.assert_awaited_once_with(USER_ID, today, today)


class TestNothingElseMakesACopy:
    @pytest.mark.parametrize("text", [None, "reworded after the fact"])
    async def test_a_task_already_done_does_not_recur_again(
        self, service: TaskService, async_connection: AsyncConnection, text: str | None
    ) -> None:
        """Resending the status writes nothing alone, and an edit beside a text."""
        list_id, task_id = await _seed_recurring(
            async_connection, status=TaskStatus.DONE
        )

        await service.update_task(
            user_id=USER_ID,
            task_id=task_id,
            text=text,
            status=TaskStatus.DONE,
            transaction=async_connection,
        )

        assert await _open_tasks(async_connection, list_id) == []

    async def test_a_task_that_does_not_recur_leaves_no_copy(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        list_id, task_id = await _seed_recurring(async_connection, None)

        await _set_status(service, async_connection, task_id, TaskStatus.DONE)

        assert await _open_tasks(async_connection, list_id) == []

    @pytest.mark.parametrize("current", [TaskStatus.NOT_DONE, TaskStatus.DONE])
    async def test_cancelling_ends_the_recurrence(
        self,
        service: TaskService,
        async_connection: AsyncConnection,
        current: TaskStatus,
    ) -> None:
        """One event says both, and a task completed afterwards stays the last."""
        list_id, task_id = await _seed_recurring(async_connection, status=current)

        cancelled = await _set_status(
            service, async_connection, task_id, TaskStatus.CANCELLED
        )

        assert cancelled.recurrence is None
        (event,) = await task_events(async_connection)
        assert event.payload["changed_fields"] == {
            "status": [current.value, "cancelled"],
            "recurrence": ["interval:1:day", None],
        }

        await _set_status(service, async_connection, task_id, TaskStatus.DONE)
        assert await _open_tasks(async_connection, list_id) == []

    async def test_an_archived_lists_task_is_refused(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        list_id = await seed_task_list_id(async_connection, archived=True)
        task_id = await create_list_task(
            async_connection, task_list_id=list_id, recurrence=EVERY_DAY
        )

        with pytest.raises(TaskListArchivedError):
            await _set_status(service, async_connection, task_id, TaskStatus.DONE)

        (still_open,) = await _open_tasks(async_connection, list_id)
        assert still_open.id == task_id


class TestUndoingACompletion:
    """The routine carries on from the next copy, and the original is one-off."""

    async def test_the_copy_stays_as_it_was_and_the_original_stops_recurring(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        list_id, task_id = await _seed_recurring(async_connection)
        await _set_status(service, async_connection, task_id, TaskStatus.DONE)
        (copy,) = await _open_tasks(async_connection, list_id)
        assert copy.id is not None
        copy_before = await task_state(async_connection, copy.id)

        reopened = await _set_status(
            service, async_connection, task_id, TaskStatus.NOT_DONE
        )

        assert reopened.id == task_id
        assert reopened.recurrence is None
        assert await _open_tasks(async_connection, list_id) == [reopened, copy]
        assert copy.recurrence == EVERY_DAY
        assert await task_state(async_connection, copy.id) == copy_before

    async def test_only_the_copy_makes_the_one_after(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        list_id, task_id = await _seed_recurring(async_connection)
        await _set_status(service, async_connection, task_id, TaskStatus.DONE)
        await _set_status(service, async_connection, task_id, TaskStatus.NOT_DONE)

        await _set_status(service, async_connection, task_id, TaskStatus.DONE)

        (copy,) = await _open_tasks(async_connection, list_id)
        assert copy.id is not None
        assert copy.recurrence_of_task_id == task_id

        await _set_status(service, async_connection, copy.id, TaskStatus.DONE)

        (after,) = await _open_tasks(async_connection, list_id)
        assert after.recurrence_of_task_id == copy.id

    async def test_the_original_keeps_recurring_when_its_copy_was_deleted(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        list_id, task_id = await _seed_recurring(async_connection)
        await _set_status(service, async_connection, task_id, TaskStatus.DONE)
        (copy,) = await _open_tasks(async_connection, list_id)
        assert copy.id is not None
        await service.delete_task(
            user_id=USER_ID, task_id=copy.id, transaction=async_connection
        )

        reopened = await _set_status(
            service, async_connection, task_id, TaskStatus.NOT_DONE
        )

        assert reopened.recurrence == EVERY_DAY
        assert await _open_tasks(async_connection, list_id) == [reopened]

    async def test_a_cancelled_copy_has_ended_the_routine(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        list_id, task_id = await _seed_recurring(async_connection)
        await _set_status(service, async_connection, task_id, TaskStatus.DONE)
        (copy,) = await _open_tasks(async_connection, list_id)
        assert copy.id is not None
        cancelled = await _set_status(
            service, async_connection, copy.id, TaskStatus.CANCELLED
        )

        reopened = await _set_status(
            service, async_connection, task_id, TaskStatus.NOT_DONE
        )

        assert cancelled.recurrence is None
        assert reopened.recurrence is None
        assert await _open_tasks(async_connection, list_id) == [reopened]

    async def test_one_event_names_both_changes_as_the_callers(
        self, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        _, task_id = await _seed_recurring(async_connection)
        await _set_status(service, async_connection, task_id, TaskStatus.DONE)
        before = await task_events(async_connection)

        await service.set_status(
            user_id=USER_ID,
            task_id=task_id,
            status=TaskStatus.NOT_DONE,
            transaction=async_connection,
            source=Provenance.MCP,
            changed_by="mcp",
        )

        (event,) = (await task_events(async_connection))[len(before) :]
        assert (event.event_type, event.aggregate_id) == ("TaskUpdated", task_id)
        assert event.payload["changed_fields"] == {
            "status": ["done", "not_done"],
            "recurrence": ["interval:1:day", None],
        }
        assert event.payload["source"] == Provenance.MCP.value
        assert event.payload["changed_by"] == "mcp"


class _ContactsCannotBeLinked(SqlTaskRepository):
    """Fails after the copy's row is written."""

    async def add_contacts(
        self, task_id: int, contact_ids: list[int], user_id: str
    ) -> list[int]:
        raise RuntimeError("the link write failed")


class TestTheCompletionAndItsCopyAreOneWrite:
    async def test_a_failed_copy_leaves_the_task_open(
        self,
        async_connection: AsyncConnection,
        user_settings_repository: SqlUserSettingsRepository,
    ) -> None:
        list_id, task_id = await _seed_recurring(async_connection)
        await link_contact(
            async_connection,
            task_id=task_id,
            contact_id=await create_contact(async_connection),
        )
        service = service_on(
            async_connection, user_settings_repository, repo=_ContactsCannotBeLinked
        )

        with pytest.raises(RuntimeError, match="link write failed"):
            await _set_status(service, async_connection, task_id, TaskStatus.DONE)

        assert await stored_status(async_connection, task_id) == "not_done"
        (only,) = await _open_tasks(async_connection, list_id)
        assert only.id == task_id
        assert await task_events(async_connection) == []

    @pytest.mark.slow
    async def test_two_completions_on_one_list_do_not_wait_for_each_other(
        self, async_engine: AsyncEngine
    ) -> None:
        """Each holds the list shared, so a copy that locked it would deadlock."""
        async with committed_task_list(async_engine) as (owner, list_id):
            async with async_engine.begin() as setup:
                first, second = [
                    await create_list_task(
                        setup,
                        task_list_id=list_id,
                        position=position,
                        recurrence=EVERY_DAY,
                        user_id=owner,
                    )
                    for position in range(2)
                ]

            async def complete(connection: AsyncConnection, task_id: int) -> None:
                await service_on(
                    connection, SqlUserSettingsRepository(connection)
                ).set_status(
                    user_id=owner,
                    task_id=task_id,
                    status=TaskStatus.DONE,
                    transaction=connection,
                )

            async with async_engine.connect() as one, async_engine.connect() as two:
                async with unit_of_work(one):
                    await bounded(complete(one, first))
                    await bounded(complete(two, second))

            async with async_engine.connect() as check:
                copies = await SqlTaskRepository(check).find_open_tasks_on_list(
                    list_id, owner
                )
            assert [copy.recurrence_of_task_id for copy in copies] == [first, second]

    @pytest.mark.slow
    async def test_a_reorder_waiting_for_a_completion_orders_the_copy_too(
        self, async_engine: AsyncEngine
    ) -> None:
        """The copy is made after the reorder began, and still counts as open."""
        async with committed_task_list(async_engine) as (owner, list_id):
            async with async_engine.begin() as setup:
                top, recurring, bottom = [
                    await create_list_task(
                        setup,
                        task_list_id=list_id,
                        position=position,
                        recurrence=EVERY_DAY if position == 1 else None,
                        user_id=owner,
                    )
                    for position in range(3)
                ]

            async def complete(connection: AsyncConnection) -> None:
                await service_on(
                    connection, SqlUserSettingsRepository(connection)
                ).set_status(
                    user_id=owner,
                    task_id=recurring,
                    status=TaskStatus.DONE,
                    transaction=connection,
                )

            async def move_bottom_to_top(connection: AsyncConnection) -> None:
                await service_on(
                    connection, SqlUserSettingsRepository(connection)
                ).reorder_task(
                    user_id=owner,
                    task_id=bottom,
                    after_task_id=None,
                    transaction=connection,
                )

            await overlap(async_engine, complete, move_bottom_to_top)

            async with async_engine.connect() as check:
                order = await SqlTaskRepository(check).find_open_tasks_on_list(
                    list_id, owner
                )
            assert [task.recurrence_of_task_id or task.id for task in order] == [
                bottom,
                top,
                recurring,
            ]

    @pytest.mark.slow
    async def test_reorders_around_a_completion_and_a_reopen_do_not_deadlock(
        self, async_engine: AsyncEngine
    ) -> None:
        """The first reorder waits for the completion while holding ``held``.
        A task with a lower id reopens, and a second reorder takes it and waits
        for ``held``. The first must let go before it reads the list again."""
        async with committed_task_list(async_engine) as (owner, list_id):
            async with async_engine.begin() as setup:
                reopened, held, recurring = [
                    await create_list_task(
                        setup,
                        task_list_id=list_id,
                        position=position,
                        status=TaskStatus.DONE
                        if position == 0
                        else TaskStatus.NOT_DONE,
                        recurrence=EVERY_DAY if position == 2 else None,
                        user_id=owner,
                    )
                    for position in range(3)
                ]

            async def set_status(
                connection: AsyncConnection, task_id: int, status: TaskStatus
            ) -> None:
                await service_on(
                    connection, SqlUserSettingsRepository(connection)
                ).set_status(
                    user_id=owner,
                    task_id=task_id,
                    status=status,
                    transaction=connection,
                )

            async def move_to_top(connection: AsyncConnection, task_id: int) -> None:
                await service_on(
                    connection, SqlUserSettingsRepository(connection)
                ).reorder_task(
                    user_id=owner,
                    task_id=task_id,
                    after_task_id=None,
                    transaction=connection,
                )

            async with (
                async_engine.connect() as completing,
                async_engine.connect() as reopening,
                async_engine.connect() as one,
                async_engine.connect() as two,
            ):
                first: asyncio.Task[None] | None = None
                second: asyncio.Task[None] | None = None
                try:
                    one_pid, two_pid = await backend_pid(one), await backend_pid(two)
                    async with unit_of_work(completing):
                        await set_status(completing, recurring, TaskStatus.DONE)
                        first = asyncio.create_task(move_to_top(one, held))
                        await wait_until_blocked_on_a_lock(async_engine, one_pid)
                        await bounded(
                            set_status(reopening, reopened, TaskStatus.NOT_DONE)
                        )
                        second = asyncio.create_task(move_to_top(two, reopened))
                        await wait_until_blocked_on_a_lock(async_engine, two_pid)
                    await bounded(first)
                    await bounded(second)
                finally:
                    await settle(first, second)

            async with async_engine.connect() as check:
                order = await SqlTaskRepository(check).find_open_tasks_on_list(
                    list_id, owner
                )
            assert {task.recurrence_of_task_id or task.id for task in order} == {
                reopened,
                held,
                recurring,
            }
            assert order[-1].recurrence_of_task_id == recurring
