"""What a cancelled, restored or joining event does to the tasks recurring there.

A task cancelled with its event keeps its recurrence, and that is what marks it
as *waiting*: cancelling one by hand clears the setting. Its copy carries the
routine on in the next live journal. :meth:`TaskEventCancellationService.settle`
is one rule over the state the series is in now, rather than a handler per
event, so the outcome does not depend on the order a calendar reports them in.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from core_shared.models.tasks import SeriesRecurrence, Task, TaskStatus

from app.core.contacts.adapters.sql.contact_repository import SqlContactRepository
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.adapters.sql.waiting_task_repository import (
    SqlWaitingTaskRepository,
)
from app.core.tasks.models.events import TaskUpdated, recurrence_event_value
from app.core.tasks.models.repositories import RoutineCopy, RoutinePlace
from app.core.tasks.services.recurring_task_copier import RecurringTaskCopier
from app.infrastructure.unit_of_work import transactional

if TYPE_CHECKING:
    import datetime
    from collections.abc import Collection
    from uuid import UUID

    from core_shared.models.history import Provenance
    from sqlalchemy.ext.asyncio import AsyncConnection

    from app.core.journal.models.repositories import (
        JournalRepository,
        JournalSeriesRepository,
    )
    from app.core.tasks.models.repositories import (
        TaskListRepository,
        TaskRepository,
        WaitingTaskRepository,
    )
    from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher


@dataclass(frozen=True)
class _Settling:
    """One call's owner, provenance and the journals it already holds."""

    user_id: str
    locked_journals: frozenset[int]
    merged_journal_id: int | None
    now: datetime.datetime | None
    transaction: AsyncConnection
    source: Provenance
    changed_by: str


class TaskEventCancellationService:
    """Cancels, reopens and re-places the tasks that recur in a series.

    **Call order.** :meth:`hold_series`, then the caller's own write to the
    journals — each cancelled one held ``FOR UPDATE`` — then :meth:`settle`. That
    is the order a completion locks in: series, journals, tasks, list.
    :meth:`watch` does it around a write that may or may not change an event.
    """

    def __init__(
        self,
        waiting_repo: WaitingTaskRepository,
        task_repo: TaskRepository,
        task_list_repo: TaskListRepository,
        journal_repo: JournalRepository,
        series_repo: JournalSeriesRepository,
        recurring_copier: RecurringTaskCopier,
        event_publisher: OutboxEventPublisher,
    ) -> None:
        self.waiting_repo = waiting_repo
        self.task_repo = task_repo
        self.task_list_repo = task_list_repo
        self.journal_repo = journal_repo
        self.series_repo = series_repo
        self.recurring_copier = recurring_copier
        self.event_publisher = event_publisher

    async def hold_series(
        self, journal_ids: Collection[int], user_id: str
    ) -> list[UUID]:
        """Hold every series these journals, or the tasks due in them, belong to.

        Read again after each wait, because the series waited for may have been
        merged into another meanwhile.
        """
        held: set[UUID] = set()
        while True:
            found = await self.waiting_repo.find_series_of_journals(
                journal_ids, user_id
            )
            if found <= held:
                return sorted(found)
            await self.series_repo.lock_for_settling(found - held, user_id)
            held |= found

    async def watch(
        self,
        journal_ids: Collection[int],
        *,
        user_id: str,
        transaction: AsyncConnection,
        source: Provenance,
        changed_by: str,
    ) -> EventWatch:
        """Note which of these events are live, before a write that may change that.

        Call it before the write's first lock on the journals, and
        :meth:`EventWatch.settle` after the write.
        """
        series_ids = await self.hold_series(journal_ids, user_id)
        live: set[int] = set()
        if series_ids:
            await self.journal_repo.lock_for_event_change(journal_ids, user_id)
            live = await self.waiting_repo.find_live_journals(journal_ids, user_id)
        return EventWatch(
            cancellation=self,
            series_ids=series_ids,
            journal_ids=journal_ids,
            live_before=live,
            user_id=user_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )

    @transactional
    async def settle(
        self,
        series_ids: Collection[UUID],
        *,
        user_id: str,
        transaction: AsyncConnection,
        source: Provenance,
        changed_by: str,
        cancelled_journal_ids: Collection[int] = (),
        merged_journal_id: int | None = None,
        now: datetime.datetime | None = None,
    ) -> None:
        """Bring the tasks recurring in these series in line with their events.

        Open tasks due in ``cancelled_journal_ids``, the journals that have only
        now become cancelled, are cancelled with them. Every waiting task in the
        series is then settled: reopened if its event is live again, otherwise
        given its one copy in the first live journal after it. One that a journal
        merge has just brought to its copy's side, in ``merged_journal_id``, is
        left cancelled instead, and the copy carries on alone.
        """
        await self.series_repo.lock_for_settling(series_ids, user_id)
        places = await self.waiting_repo.find_places(
            series_ids, user_id, cancelled_journal_ids=cancelled_journal_ids
        )
        if not places:
            return
        settling = _Settling(
            user_id=user_id,
            locked_journals=await self._lock_next_journals(places, user_id, now),
            merged_journal_id=merged_journal_id,
            now=now,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )
        task_ids = await self.waiting_repo.lock_affected(
            series_ids, user_id, cancelled_journal_ids=cancelled_journal_ids
        )
        for task_id in task_ids:
            task = await self._hold_writable(task_id, user_id)
            if task is not None and task.status is TaskStatus.NOT_DONE:
                await self._write(
                    task, task.with_status(TaskStatus.CANCELLED), settling
                )
        for task_id in task_ids:
            task = await self._hold_writable(task_id, user_id)
            if (
                task is not None
                and task.is_waiting
                and not await self.waiting_repo.is_placed_copy(task_id, user_id)
            ):
                await self._settle_waiting(task, settling)

    async def _lock_next_journals(
        self,
        places: Collection[RoutinePlace],
        user_id: str,
        now: datetime.datetime | None,
    ) -> frozenset[int]:
        next_ids = {
            await self.recurring_copier.find_next_journal(
                place.series_id, user_id, due_journal_id=place.due_journal_id, now=now
            )
            for place in places
        }
        locked = await self.journal_repo.find_and_lock_by_ids_for_user(
            user_id, sorted(each for each in next_ids if each is not None)
        )
        return frozenset(journal.id for journal in locked if journal.id is not None)

    async def _hold_writable(self, task_id: int, user_id: str) -> Task | None:
        """The task, held with its list, unless it is gone or its list is archived."""
        task = await self.task_repo.find_by_id_for_update(task_id, user_id)
        if task is None or task.task_list_id is None:
            return None
        task_list = await self.task_list_repo.find_by_id_for_share(
            task.task_list_id, user_id
        )
        return None if task_list is None or task_list.is_archived else task

    async def _settle_waiting(self, waiting: Task, settling: _Settling) -> None:
        due_id = waiting.due_journal_id
        if due_id is not None and await self.waiting_repo.find_live_journals(
            [due_id], settling.user_id
        ):
            if await self._is_replaced_there(waiting, settling):
                await self._write(waiting, replace(waiting, recurrence=None), settling)
            else:
                await self._reopen(waiting, settling)
        else:
            await self._place_copy(waiting, settling)

    async def _is_replaced_there(self, waiting: Task, settling: _Settling) -> bool:
        """Whether a journal merge brought the task to the journal its copy is in."""
        if waiting.due_journal_id != settling.merged_journal_id:
            return False
        assert waiting.id is not None  # read from its row
        found = await self.waiting_repo.find_copy(waiting.id, settling.user_id)
        if found is None:
            return False
        copy = await self.task_repo.find_by_id_for_update(
            found.task_id, settling.user_id
        )
        return (
            copy is not None
            and copy.due_journal_id == waiting.due_journal_id
            and not copy.is_waiting
        )

    async def _reopen(self, waiting: Task, settling: _Settling) -> None:
        keeps_routine = await self.recurring_copier.take_back_routine(
            waiting,
            transaction=settling.transaction,
            source=settling.source,
            changed_by=settling.changed_by,
        )
        reopened = waiting.with_status(TaskStatus.NOT_DONE)
        await self._write(
            waiting,
            reopened if keeps_routine else replace(reopened, recurrence=None),
            settling,
        )

    async def _place_copy(self, waiting: Task, settling: _Settling) -> None:
        """Make the waiting task's copy, move it, or cancel it beside the original."""
        assert waiting.id is not None  # read from its row
        assert isinstance(waiting.recurrence, SeriesRecurrence)
        place = RoutinePlace(waiting.recurrence.series_id, waiting.due_journal_id)
        found = await self.waiting_repo.find_copy(waiting.id, settling.user_id)
        copy = None
        if found is not None:
            copy = await self._movable_copy(waiting, found, place, settling)
            if copy is None:
                return

        next_id = await self.recurring_copier.settle_next_journal(
            waiting, place.series_id, locked=settling.locked_journals, now=settling.now
        )
        if copy is not None:
            placed = (
                replace(
                    copy.with_status(TaskStatus.CANCELLED),
                    due_journal_id=waiting.due_journal_id,
                )
                if next_id is None
                else replace(
                    copy.with_status(TaskStatus.NOT_DONE), due_journal_id=next_id
                )
            )
            await self._write(copy, placed, settling)
        elif next_id is not None:
            await self.recurring_copier.copy_into(
                waiting,
                next_id,
                now=settling.now,
                transaction=settling.transaction,
                source=settling.source,
                changed_by=settling.changed_by,
            )

    async def _movable_copy(
        self,
        waiting: Task,
        found: RoutineCopy,
        place: RoutinePlace,
        settling: _Settling,
    ) -> Task | None:
        """The copy, held, if it is still this rule's to move.

        It is not once it is done, cancelled or re-dated by hand, or undated by
        its journal's deletion. An original with no place left in the series
        says nothing about where its copy belongs, which then waits for its own
        event. Read again once the copy is held: the user may have re-dated it
        while this waited.
        """
        assert waiting.id is not None  # read from its row
        copy = await self._hold_writable(found.task_id, settling.user_id)
        held = await self.waiting_repo.find_copy(waiting.id, settling.user_id)
        if (
            copy is None
            or copy.recurrence != waiting.recurrence
            or held is None
            or held.placed_by_hand
            or held.has_copy
            or not await self.waiting_repo.is_member(place, settling.user_id)
        ):
            return None
        if copy.is_waiting:
            return copy
        is_placed = (
            copy.status is TaskStatus.NOT_DONE and copy.due_journal_id is not None
        )
        return copy if is_placed else None

    async def _write(self, before: Task, after: Task, settling: _Settling) -> None:
        """Save what settling changed about a task and announce it, if anything."""
        assert before.id is not None  # read from its row
        changed_fields: dict[str, Any] = {}
        if after.status is not before.status:
            changed_fields["status"] = (before.status.value, after.status.value)
        if after.due_journal_id != before.due_journal_id:
            changed_fields["due_journal_id"] = (
                before.due_journal_id,
                after.due_journal_id,
            )
        if after.recurrence != before.recurrence:
            changed_fields["recurrence"] = (
                recurrence_event_value(before.recurrence),
                recurrence_event_value(after.recurrence),
            )
        if not changed_fields:
            return
        await self.task_repo.save(after)
        await self.event_publisher.publish(
            TaskUpdated(
                task_id=before.id,
                user_id=before.user_id,
                changed_fields=changed_fields,
                source=settling.source,
                changed_by=settling.changed_by,
                transaction=settling.transaction,
            )
        )


@dataclass(frozen=True)
class EventWatch:
    """Events as they were before a write, to settle the tasks there after it."""

    cancellation: TaskEventCancellationService
    series_ids: Collection[UUID]
    journal_ids: Collection[int]
    live_before: set[int]
    user_id: str
    transaction: AsyncConnection
    source: Provenance
    changed_by: str

    async def settle(self, *, journals_joined: bool = False) -> None:
        """Settle the series if the write cancelled or restored any of the events.

        ``journals_joined`` settles it anyway, for journals it gained meanwhile.
        """
        if not self.series_ids:
            return
        live = await self.cancellation.waiting_repo.find_live_journals(
            self.journal_ids, self.user_id
        )
        if journals_joined or live != self.live_before:
            await self._settle(self.live_before - live)

    async def settle_merge(self, survivor_id: int) -> None:
        """Settle after the watched events became one, whatever their states.

        Even with all live or all cancelled, a task or a copy moved to the
        other's day can leave a copy before the task it came from.
        """
        if not self.series_ids:
            return
        live = await self.cancellation.waiting_repo.find_live_journals(
            [survivor_id], self.user_id
        )
        newly_cancelled = [survivor_id] if self.live_before and not live else []
        await self._settle(newly_cancelled, merged_journal_id=survivor_id)

    async def _settle(
        self,
        cancelled_journal_ids: Collection[int],
        *,
        merged_journal_id: int | None = None,
    ) -> None:
        await self.cancellation.settle(
            self.series_ids,
            user_id=self.user_id,
            cancelled_journal_ids=cancelled_journal_ids,
            merged_journal_id=merged_journal_id,
            transaction=self.transaction,
            source=self.source,
            changed_by=self.changed_by,
        )


def task_event_cancellation_on(
    connection: AsyncConnection, event_publisher: OutboxEventPublisher
) -> TaskEventCancellationService:
    """A ``TaskEventCancellationService`` over real adapters, outside Dishka.

    For the inbound sync's processor, which is built by hand.
    """
    task_repo = SqlTaskRepository(connection)
    journal_repo = SqlJournalRepository(connection)
    series_repo = SqlJournalSeriesRepository(connection)
    waiting_repo = SqlWaitingTaskRepository(connection)
    return TaskEventCancellationService(
        waiting_repo=waiting_repo,
        task_repo=task_repo,
        task_list_repo=SqlTaskListRepository(connection),
        journal_repo=journal_repo,
        series_repo=series_repo,
        recurring_copier=RecurringTaskCopier(
            task_repo=task_repo,
            journal_repo=journal_repo,
            series_repo=series_repo,
            waiting_repo=waiting_repo,
            contact_repo=SqlContactRepository(connection),
            date_resolver=JournalDateResolver(SqlUserSettingsRepository(connection)),
            event_publisher=event_publisher,
        ),
        event_publisher=event_publisher,
    )
