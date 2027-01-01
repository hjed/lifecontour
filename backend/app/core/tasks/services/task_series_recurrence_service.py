"""The tasks domain's half of a journal series' delete or merge.

The series domain decides that a series goes; what that does to the tasks
recurring in it, and what each of them announces, belongs here — the same seam
as :class:`TaskJournalDeletionService` is for a journal delete.
"""

from collections.abc import Collection
from uuid import UUID

import structlog
from core_shared.models.history import Provenance
from core_shared.models.tasks import SeriesRecurrence
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.models.events import (
    TaskDeleted,
    TaskUpdated,
    recurrence_event_value,
)
from app.core.tasks.models.repositories import OwnedTask, TaskRecurrenceRepository
from app.core.tasks.services.task_event_cancellation_service import (
    TaskEventCancellationService,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import transactional

logger = structlog.get_logger(__name__)


class TaskSeriesRecurrenceService:
    """Changes the tasks that recur in a series, and says so."""

    def __init__(
        self,
        task_recurrence_repo: TaskRecurrenceRepository,
        task_event_cancellation: TaskEventCancellationService,
        event_publisher: OutboxEventPublisher,
    ) -> None:
        self.task_recurrence_repo = task_recurrence_repo
        self.task_event_cancellation = task_event_cancellation
        self.event_publisher = event_publisher

    @transactional
    async def stop_recurring(
        self,
        *,
        series_id: UUID,
        transaction: AsyncConnection,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> None:
        """End the recurrence of every task in a series about to be deleted.

        Open or closed, each keeps its journal, date and status. The caller
        holds the series, so no completion can add a copy after this has run.
        """
        await self._replace(series_id, None, transaction, source, changed_by)

    @transactional
    async def follow_survivor(
        self,
        *,
        absorbed_series_id: UUID,
        survivor_series_id: UUID,
        user_id: str,
        settle_waiting: bool = True,
        transaction: AsyncConnection,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> list[int]:
        """Make every task of a series about to be absorbed recur in the survivor.

        The survivor's waiting tasks are then settled, because the journals it
        gained may hold their next live event. Only after that are routines kept
        in both series made one: settling can itself bring two tasks together.
        The caller holds both series and has merged and moved the journals,
        which is what makes two tasks due on one day share a due journal. One
        about to restore an event in the survivor passes ``settle_waiting=False``,
        settles afterwards, and then calls :meth:`remove_duplicate_routines`.

        Returns:
            The ids of the tasks that moved.
        """
        survivor = SeriesRecurrence(series_id=survivor_series_id)
        moved = await self._replace(
            absorbed_series_id, survivor, transaction, source, changed_by
        )
        moved_task_ids = [task.task_id for task in moved]
        if settle_waiting:
            await self.task_event_cancellation.settle(
                [survivor_series_id],
                user_id=user_id,
                transaction=transaction,
                source=source,
                changed_by=changed_by,
            )
            await self.remove_duplicate_routines(
                moved_task_ids=moved_task_ids,
                survivor_series_id=survivor_series_id,
                transaction=transaction,
                source=source,
                changed_by=changed_by,
            )
        return moved_task_ids

    @transactional
    async def remove_duplicate_routines(
        self,
        *,
        moved_task_ids: Collection[int],
        survivor_series_id: UUID,
        transaction: AsyncConnection,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> None:
        """Make one of each routine that the moved tasks and the survivor both hold."""
        if not moved_task_ids:
            return
        duplicates = await self.task_recurrence_repo.remove_duplicate_routines(
            moved_task_ids=moved_task_ids,
            survivor_series_id=survivor_series_id,
        )
        for duplicate in duplicates.deleted:
            await self.event_publisher.publish(
                TaskDeleted(
                    task_id=duplicate.task_id,
                    user_id=duplicate.user_id,
                    source=source,
                    changed_by=changed_by,
                    transaction=transaction,
                )
            )
        await self._announce(
            duplicates.no_longer_recurring,
            SeriesRecurrence(series_id=survivor_series_id),
            None,
            transaction,
            source,
            changed_by,
        )

    async def _replace(
        self,
        series_id: UUID,
        replacement: SeriesRecurrence | None,
        transaction: AsyncConnection,
        source: Provenance,
        changed_by: str,
    ) -> list[OwnedTask]:
        changed = await self.task_recurrence_repo.replace_series_recurrence(
            series_id=series_id, replacement=replacement
        )
        await self._announce(
            changed,
            SeriesRecurrence(series_id=series_id),
            replacement,
            transaction,
            source,
            changed_by,
        )
        if changed:
            logger.info(
                "Series tasks' recurrence replaced",
                series_id=str(series_id),
                replacement=recurrence_event_value(replacement),
                task_count=len(changed),
            )
        return changed

    async def _announce(
        self,
        tasks: list[OwnedTask],
        before: SeriesRecurrence,
        after: SeriesRecurrence | None,
        transaction: AsyncConnection,
        source: Provenance,
        changed_by: str,
    ) -> None:
        change = (recurrence_event_value(before), recurrence_event_value(after))
        for task in tasks:
            await self.event_publisher.publish(
                TaskUpdated(
                    task_id=task.task_id,
                    user_id=task.user_id,
                    changed_fields={"recurrence": change},
                    source=source,
                    changed_by=changed_by,
                    transaction=transaction,
                )
            )
