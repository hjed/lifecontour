"""Where a recurring task's next copy goes, and the making of it."""

from __future__ import annotations

import datetime
from dataclasses import replace
from typing import TYPE_CHECKING

from core_shared.models.tasks import SeriesRecurrence, next_recurring_copy

from app.core.journal.services.journal_date_resolver import local_day_window, today_in
from app.core.tasks.models.events import TaskUpdated, recurrence_event_value
from app.core.tasks.services.task_creation_recorder import TaskCreationRecorder

if TYPE_CHECKING:
    from collections.abc import Iterable
    from uuid import UUID

    from core_shared.models.history import Provenance
    from core_shared.models.tasks import Task
    from sqlalchemy.ext.asyncio import AsyncConnection

    from app.core.contacts.models.repositories import ContactRepository
    from app.core.journal.models.repositories import (
        JournalRepository,
        JournalSeriesRepository,
    )
    from app.core.journal.services.journal_date_resolver import JournalDateResolver
    from app.core.tasks.models.repositories import TaskRepository, WaitingTaskRepository
    from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher


class RecurringTaskCopier:
    """Finds the journal a recurring task's next copy is due in, and makes the copy.

    Opens no unit of work: the caller owns it, and takes its locks in the order
    series, journals, task, list.
    """

    def __init__(
        self,
        task_repo: TaskRepository,
        journal_repo: JournalRepository,
        series_repo: JournalSeriesRepository,
        waiting_repo: WaitingTaskRepository,
        contact_repo: ContactRepository,
        date_resolver: JournalDateResolver,
        event_publisher: OutboxEventPublisher,
    ) -> None:
        self.task_repo = task_repo
        self.journal_repo = journal_repo
        self.series_repo = series_repo
        self.waiting_repo = waiting_repo
        self.date_resolver = date_resolver
        self.event_publisher = event_publisher
        self.creation_recorder = TaskCreationRecorder(
            task_repo, contact_repo, event_publisher
        )

    async def hold_next_journal(
        self,
        series_id: UUID,
        user_id: str,
        *,
        due_journal_id: int | None,
        now: datetime.datetime | None,
    ) -> int | None:
        """Hold the series, then find the journal the caller should lock next."""
        await self.series_repo.find_and_hold(series_id, user_id)
        return await self.find_next_journal(
            series_id, user_id, due_journal_id=due_journal_id, now=now
        )

    async def find_next_journal(
        self,
        series_id: UUID,
        user_id: str,
        *,
        due_journal_id: int | None,
        now: datetime.datetime | None,
    ) -> int | None:
        """Where a copy goes after ``due_journal_id``, or after the user's today.

        A plain read: the journal answered is not locked.
        """
        tz = await self.date_resolver.timezone_for(user_id)
        tomorrow = today_in(tz, now) + datetime.timedelta(days=1)
        return await self.series_repo.find_next_journal_id(
            series_id,
            user_id,
            due_journal_id=due_journal_id,
            tomorrow=local_day_window(tomorrow, tz).start,
        )

    async def settle_next_journal(
        self,
        completed: Task,
        series_id: UUID,
        *,
        locked: Iterable[int],
        now: datetime.datetime | None,
    ) -> int | None:
        """The journal the copy of a task held under lock is due in, locked too.

        Looked up again from the locked task: the journal found before the locks
        may since have been deleted, merged away, cancelled or moved. It is the
        answer only once it is among ``locked``; a different one is locked and
        the lookup repeated, so ``None`` always comes from a read that found
        none.
        """
        held = set(locked)
        while True:
            next_id = await self.find_next_journal(
                series_id,
                completed.user_id,
                due_journal_id=completed.due_journal_id,
                now=now,
            )
            if next_id is None or next_id in held:
                return next_id
            locked_now = await self.journal_repo.find_and_lock_by_ids_for_user(
                completed.user_id, [next_id]
            )
            held |= {journal.id for journal in locked_now if journal.id is not None}

    async def recur(
        self,
        completed: Task,
        *,
        locked_journals: Iterable[int],
        now: datetime.datetime | None,
    ) -> tuple[Task, Task | None]:
        """A recurring task being completed, and its unsaved next copy if it leaves one.

        The task comes back naming its series when that has no next journal.
        """
        next_journal_id = None
        if isinstance(completed.recurrence, SeriesRecurrence):
            series_id = completed.recurrence.series_id
            series = await self.series_repo.find_and_hold(series_id, completed.user_id)
            if series is None:
                raise RuntimeError(
                    f"task {completed.id} recurs in series {series_id}, "
                    "which its owner does not have"
                )
            next_journal_id = await self.settle_next_journal(
                completed, series_id, locked=locked_journals, now=now
            )
            if next_journal_id is None:
                completed = replace(completed, stopped_series_name=series.name)
        return completed, next_recurring_copy(
            completed,
            await self.date_resolver.today(completed.user_id, now),
            next_journal_id=next_journal_id,
        )

    async def copy_into(
        self,
        original: Task,
        journal_id: int,
        *,
        now: datetime.datetime | None,
        source: Provenance,
        changed_by: str,
        transaction: AsyncConnection,
    ) -> None:
        """Give a waiting task its copy, due in a journal the caller holds."""
        copy = next_recurring_copy(
            original,
            await self.date_resolver.today(original.user_id, now),
            next_journal_id=journal_id,
        )
        assert copy is not None and original.id is not None
        await self.create_next_copy(
            copy,
            original_id=original.id,
            source=source,
            changed_by=changed_by,
            transaction=transaction,
        )

    async def take_back_routine(
        self,
        waiting: Task,
        *,
        source: Provenance,
        changed_by: str,
        transaction: AsyncConnection,
    ) -> bool:
        """Whether a waiting task leaving *cancelled* still carries its routine.

        It does when it has no copy, or when its copy is waiting too, which then
        gives the routine up. Any other copy has taken the routine on.
        """
        assert waiting.id is not None  # read from its row
        found = await self.waiting_repo.find_copy(waiting.id, waiting.user_id)
        if found is None:
            return True
        copy = await self.task_repo.find_by_id_for_update(
            found.task_id, waiting.user_id
        )
        if copy is None:
            return True
        if (
            not copy.is_waiting
            or found.has_copy
            or not isinstance(copy.recurrence, SeriesRecurrence)
            or copy.recurrence != waiting.recurrence
        ):
            return False
        await self.task_repo.save(replace(copy, recurrence=None))
        await self._announce_end(
            found.task_id,
            copy.user_id,
            copy.recurrence.series_id,
            source=source,
            changed_by=changed_by,
            transaction=transaction,
        )
        return True

    async def forget_copy(
        self,
        copy_id: int,
        user_id: str,
        *,
        source: Provenance,
        changed_by: str,
        transaction: AsyncConnection,
    ) -> None:
        """End the wait of the task this is the copy of, before the copy goes.

        Otherwise the next change to the series would make the copy again.
        """
        ended = await self.waiting_repo.end_wait_of_original(copy_id, user_id)
        if ended is not None:
            await self._announce_end(
                ended.task_id,
                user_id,
                ended.series_id,
                source=source,
                changed_by=changed_by,
                transaction=transaction,
            )

    async def _announce_end(
        self,
        task_id: int,
        user_id: str,
        series_id: UUID,
        *,
        source: Provenance,
        changed_by: str,
        transaction: AsyncConnection,
    ) -> None:
        recurrence = SeriesRecurrence(series_id=series_id)
        await self.event_publisher.publish(
            TaskUpdated(
                task_id=task_id,
                user_id=user_id,
                changed_fields={
                    "recurrence": (recurrence_event_value(recurrence), None)
                },
                source=source,
                changed_by=changed_by,
                transaction=transaction,
            )
        )

    async def create_next_copy(
        self,
        copy: Task,
        *,
        original_id: int,
        source: Provenance,
        changed_by: str,
        transaction: AsyncConnection,
    ) -> None:
        """Store a completed task's next copy, with its people, and announce it.

        The caller holds the task's row and its list ``FOR SHARE``. Contacts are
        linked in ascending id, the order a contact merge locks them in.
        """
        contacts = await self.task_repo.list_contact_ids(original_id, copy.user_id)
        await self.creation_recorder.link_and_announce(
            await self.task_repo.insert_recurring_copy(copy),
            sorted(contacts),
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )
