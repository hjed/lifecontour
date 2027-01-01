"""Integration tests for ``SqlTaskRepository`` and the recurrence columns of 0150.

Nothing in the application sets a recurrence yet, so this file holds the
repository to the promises later phases build on:

- **reads are lossless** — each mode, and each interval unit, reads back as its
  value object, through both the plain and the locking read;
- **``save`` drops nothing it writes** — an insert stores the setting and the
  task a copy came from, and an update changes or clears the setting and leaves
  it alone on any other edit;
- **the "recurrence of" link is written once** — an update never rewrites it,
  as the copy's past does not change;
- **leaving a list clears the setting** — a removal and a list's release both,
  whatever the mode, as the table allows a recurrence only on a list;
- **a completed task's copy takes its place** — the original's list and
  position, whatever the entity says, and only for the original's owner;
- **a completion's copy is told from an older one's** — which is what reopening
  a recurring task asks;
- **owner scoping** holds for a recurring task as for any other.

The CHECKs themselves are proven in ``test_task_recurrence_constraints.py``.
"""

from dataclasses import replace
from datetime import date

import pytest
import pytest_asyncio
from core_shared.models.tasks import (
    IntervalRecurrence,
    NoDateRecurrence,
    RecurrenceInterval,
    RecurrenceIntervalUnit,
    SeriesRecurrence,
    Task,
    TaskNotFoundError,
    TaskRecurrence,
    TaskStatus,
    next_recurring_copy,
)
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    USER_ID,
    committed_task_list,
    create_journal,
    create_list_task,
    seed_series,
    seed_task_list_id,
    stored_closed_at,
    stored_positions,
)

pytestmark = pytest.mark.integration

_EVERY_TWO_WEEKS = IntervalRecurrence(
    interval=RecurrenceInterval(count=2, unit=RecurrenceIntervalUnit.WEEK)
)


@pytest_asyncio.fixture
async def task_repository(async_connection: AsyncConnection) -> SqlTaskRepository:
    return SqlTaskRepository(async_connection)


@pytest_asyncio.fixture
async def list_id(async_connection: AsyncConnection) -> int:
    return await seed_task_list_id(async_connection)


@pytest_asyncio.fixture
async def series_recurrence(async_connection: AsyncConnection) -> SeriesRecurrence:
    return SeriesRecurrence(series_id=await seed_series(async_connection))


async def _read(task_repository: SqlTaskRepository, task_id: int) -> Task:
    found = await task_repository.find_by_id(task_id, USER_ID)
    assert found is not None
    return found


async def _recurrences(series_recurrence: SeriesRecurrence) -> list[TaskRecurrence]:
    """Every mode, and every interval unit."""
    return [
        NoDateRecurrence(),
        *(
            IntervalRecurrence(interval=RecurrenceInterval(count=3, unit=unit))
            for unit in RecurrenceIntervalUnit
        ),
        series_recurrence,
    ]


class TestRecurrenceReads:
    """A seeded setting reads back as its value object."""

    async def test_every_mode_reads_back_through_both_reads(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
        series_recurrence: SeriesRecurrence,
    ) -> None:
        for recurrence in await _recurrences(series_recurrence):
            task_id = await create_list_task(
                async_connection, task_list_id=list_id, recurrence=recurrence
            )

            locked = await task_repository.find_by_id_for_update(task_id, USER_ID)

            assert (await _read(task_repository, task_id)).recurrence == recurrence
            assert locked is not None
            assert locked.recurrence == recurrence

    async def test_a_copy_reads_back_its_original(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        original_id = await create_list_task(async_connection, task_list_id=list_id)
        copy_id = await create_list_task(
            async_connection, task_list_id=list_id, recurrence_of_task_id=original_id
        )

        assert (
            await _read(task_repository, copy_id)
        ).recurrence_of_task_id == original_id


class TestRecurrenceInsert:
    """An insert stores the setting and the task a copy came from."""

    async def test_every_mode_is_stored_on_insert(
        self,
        task_repository: SqlTaskRepository,
        list_id: int,
        series_recurrence: SeriesRecurrence,
    ) -> None:
        for recurrence in await _recurrences(series_recurrence):
            saved = await task_repository.save(
                Task(
                    user_id=USER_ID,
                    text="water the plants",
                    task_list_id=list_id,
                    recurrence=recurrence,
                )
            )
            assert saved.id is not None

            assert (await _read(task_repository, saved.id)).recurrence == recurrence

    async def test_a_list_copy_stores_its_original(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        original_id = await create_list_task(
            async_connection, task_list_id=list_id, recurrence=_EVERY_TWO_WEEKS
        )

        saved = await task_repository.save(
            Task(
                user_id=USER_ID,
                text="water the plants",
                task_list_id=list_id,
                recurrence=_EVERY_TWO_WEEKS,
                recurrence_of_task_id=original_id,
            )
        )

        assert saved.recurrence_of_task_id == original_id

    async def test_a_journal_only_task_stores_its_original(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        journal_repository: SqlJournalRepository,
        list_id: int,
    ) -> None:
        """The link is a past, not a setting, so the journal insert keeps it too."""
        journal_id = await create_journal(journal_repository, days_offset=7)
        original_id = await create_list_task(async_connection, task_list_id=list_id)

        saved = await task_repository.save(
            Task(
                user_id=USER_ID,
                text="return the book",
                creating_journal_id=journal_id,
                due_journal_id=journal_id,
                recurrence_of_task_id=original_id,
            )
        )
        assert saved.id is not None

        assert (
            await _read(task_repository, saved.id)
        ).recurrence_of_task_id == original_id


class TestInsertRecurringCopy:
    """The copy joins its original's list in its original's place."""

    async def test_the_copy_takes_the_originals_place(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        """Not the bottom, where any other insert lands, and nothing else moves."""
        above = await create_list_task(async_connection, task_list_id=list_id)
        original_id = await create_list_task(
            async_connection,
            task_list_id=list_id,
            position=1,
            recurrence=_EVERY_TWO_WEEKS,
            status=TaskStatus.DONE,
        )
        below = await create_list_task(
            async_connection, task_list_id=list_id, position=2
        )
        copy = next_recurring_copy(
            await _read(task_repository, original_id),
            date(2026, 11, 20),
            next_journal_id=None,
        )
        assert copy is not None

        saved = await task_repository.insert_recurring_copy(copy)

        assert saved.id is not None
        assert await _read(task_repository, saved.id) == saved
        assert saved == replace(
            copy,
            id=saved.id,
            created_at=saved.created_at,
            updated_at=saved.updated_at,
        )
        assert await stored_closed_at(async_connection, saved.id) is None
        open_tasks = await task_repository.find_open_tasks_on_list(list_id, USER_ID)
        assert [task.id for task in open_tasks] == [above, saved.id, below]
        assert await stored_positions(async_connection, [above, below]) == [0, 2]

    async def test_another_users_original_is_not_found(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
    ) -> None:
        their_list = await seed_task_list_id(async_connection, user_id=OTHER_USER_ID)
        theirs = await create_list_task(
            async_connection, task_list_id=their_list, user_id=OTHER_USER_ID
        )

        with pytest.raises(TaskNotFoundError):
            await task_repository.insert_recurring_copy(
                Task(
                    user_id=USER_ID,
                    text="water the plants",
                    task_list_id=their_list,
                    recurrence=NoDateRecurrence(),
                    recurrence_of_task_id=theirs,
                )
            )

        on_their_list = await task_repository.find_open_tasks_on_list(
            their_list, OTHER_USER_ID
        )
        assert [task.id for task in on_their_list] == [theirs]


async def _complete_leaving_a_copy(
    task_repository: SqlTaskRepository, task_id: int, user_id: str = USER_ID
) -> None:
    task = await task_repository.find_by_id(task_id, user_id)
    assert task is not None
    done = await task_repository.save(task.with_status(TaskStatus.DONE))
    copy = next_recurring_copy(done, date(2026, 11, 20), next_journal_id=None)
    assert copy is not None
    await task_repository.insert_recurring_copy(copy)


class TestHasCopyFromCompletion:
    """Whether the completion a task is in left a copy that still exists."""

    async def test_the_completions_copy_is_found_for_its_owner_alone(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        task_id = await create_list_task(
            async_connection, task_list_id=list_id, recurrence=_EVERY_TWO_WEEKS
        )

        await _complete_leaving_a_copy(task_repository, task_id)

        assert await task_repository.has_copy_from_completion(task_id, USER_ID)
        assert not await task_repository.has_copy_from_completion(
            task_id, OTHER_USER_ID
        )

    async def test_a_completion_that_left_no_copy_has_none(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        task_id = await create_list_task(
            async_connection,
            task_list_id=list_id,
            recurrence=_EVERY_TWO_WEEKS,
            status=TaskStatus.DONE,
        )

        assert not await task_repository.has_copy_from_completion(task_id, USER_ID)

    async def test_an_earlier_completions_copy_does_not_count(
        self, async_engine: AsyncEngine
    ) -> None:
        """Each completion commits on its own, so each has its own time."""
        async with committed_task_list(async_engine) as (owner, list_id):
            async with async_engine.begin() as setup:
                task_id = await create_list_task(
                    setup,
                    task_list_id=list_id,
                    recurrence=_EVERY_TWO_WEEKS,
                    user_id=owner,
                )
            async with async_engine.begin() as first:
                await _complete_leaving_a_copy(SqlTaskRepository(first), task_id, owner)
            for status in (TaskStatus.NOT_DONE, TaskStatus.DONE):
                async with async_engine.begin() as later:
                    repository = SqlTaskRepository(later)
                    task = await repository.find_by_id(task_id, owner)
                    assert task is not None
                    await repository.save(task.with_status(status))

            async with async_engine.connect() as check:
                assert not await SqlTaskRepository(check).has_copy_from_completion(
                    task_id, owner
                )


class TestRecurrenceUpdate:
    """An update changes, clears or keeps the setting; never the link."""

    async def test_an_update_changes_the_mode(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
        series_recurrence: SeriesRecurrence,
    ) -> None:
        task_id = await create_list_task(
            async_connection, task_list_id=list_id, recurrence=_EVERY_TWO_WEEKS
        )
        task = await _read(task_repository, task_id)

        await task_repository.save(replace(task, recurrence=series_recurrence))

        assert (await _read(task_repository, task_id)).recurrence == series_recurrence

    async def test_an_update_clears_the_setting(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
        series_recurrence: SeriesRecurrence,
    ) -> None:
        task_id = await create_list_task(
            async_connection, task_list_id=list_id, recurrence=series_recurrence
        )
        task = await _read(task_repository, task_id)

        await task_repository.save(replace(task, recurrence=None))

        assert (await _read(task_repository, task_id)).recurrence is None

    async def test_a_status_edit_keeps_the_setting(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        """A completed task keeps its setting, which undoing a completion needs."""
        task_id = await create_list_task(
            async_connection, task_list_id=list_id, recurrence=_EVERY_TWO_WEEKS
        )
        task = await _read(task_repository, task_id)

        await task_repository.save(replace(task, status=TaskStatus.DONE))

        assert (await _read(task_repository, task_id)).recurrence == _EVERY_TWO_WEEKS

    async def test_an_update_never_rewrites_the_original(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        original_id = await create_list_task(async_connection, task_list_id=list_id)
        other_id = await create_list_task(async_connection, task_list_id=list_id)
        copy_id = await create_list_task(
            async_connection, task_list_id=list_id, recurrence_of_task_id=original_id
        )
        copy = await _read(task_repository, copy_id)

        await task_repository.save(
            replace(copy, recurrence_of_task_id=other_id, text="renamed")
        )

        found = await _read(task_repository, copy_id)
        assert found.text == "renamed"
        assert found.recurrence_of_task_id == original_id


class TestLeavingAList:
    """A task off every list cannot recur, so leaving one clears the setting."""

    async def test_a_removal_clears_every_mode(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
        series_recurrence: SeriesRecurrence,
        task_anchors: tuple[int, int],
    ) -> None:
        creating_id, due_id = task_anchors
        for recurrence in await _recurrences(series_recurrence):
            task_id = await create_list_task(
                async_connection,
                task_list_id=list_id,
                creating_journal_id=creating_id,
                due_journal_id=due_id,
                recurrence=recurrence,
            )

            removed = await task_repository.remove_from_list(task_id, USER_ID)

            assert (removed.task_list_id, removed.recurrence) == (None, None)
            assert await _read(task_repository, task_id) == removed

    async def test_a_release_clears_every_mode_and_names_what_it_cleared(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
        series_recurrence: SeriesRecurrence,
        task_anchors: tuple[int, int],
    ) -> None:
        creating_id, due_id = task_anchors
        recurring = {
            await create_list_task(
                async_connection,
                task_list_id=list_id,
                creating_journal_id=creating_id,
                due_journal_id=due_id,
                recurrence=recurrence,
            ): recurrence
            for recurrence in await _recurrences(series_recurrence)
        }
        one_off = await create_list_task(
            async_connection,
            task_list_id=list_id,
            creating_journal_id=creating_id,
            due_journal_id=due_id,
        )
        deleted = await create_list_task(
            async_connection, task_list_id=list_id, recurrence=NoDateRecurrence()
        )

        released = await task_repository.release_list_tasks(list_id, USER_ID)

        assert released.deleted_task_ids == (deleted,)
        assert released.kept_task_ids == (*recurring, one_off)
        assert released.cleared_recurrences == recurring
        for task_id in recurring:
            kept = await _read(task_repository, task_id)
            assert (kept.task_list_id, kept.recurrence) == (None, None)


class TestStoppedSeriesUpdate:
    """An update stores, keeps and clears the series a task stopped in."""

    async def test_a_stopped_series_is_stored_kept_and_cleared(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        task_id = await create_list_task(async_connection, task_list_id=list_id)
        task = await _read(task_repository, task_id)

        stopped = await task_repository.save(
            replace(task, status=TaskStatus.DONE, stopped_series_name="Weekly review")
        )
        renamed = await task_repository.save(replace(stopped, text="renamed"))
        reopened = await task_repository.save(renamed.with_status(TaskStatus.NOT_DONE))

        assert stopped.stopped_series_name == "Weekly review"
        assert renamed.stopped_series_name == "Weekly review"
        assert reopened.stopped_series_name is None
        assert await _read(task_repository, task_id) == reopened


class TestRecurrenceOwnerScoping:
    """Another user cannot write a recurrence onto someone else's task."""

    async def test_another_users_update_writes_no_recurrence(
        self,
        async_connection: AsyncConnection,
        task_repository: SqlTaskRepository,
        list_id: int,
    ) -> None:
        task_id = await create_list_task(async_connection, task_list_id=list_id)
        task = await _read(task_repository, task_id)

        with pytest.raises(TaskNotFoundError):
            await task_repository.save(
                replace(task, user_id=OTHER_USER_ID, recurrence=_EVERY_TWO_WEEKS)
            )

        assert (await _read(task_repository, task_id)).recurrence is None
