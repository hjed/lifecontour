"""The tasks domain's half of a journal series' delete or merge.

The series domain decides that a series goes; what that does to the tasks
recurring in it, and what each of them announces, belongs here — the same seam
as :class:`TaskJournalDeletionService` is for a journal delete.
"""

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
from app.core.tasks.models.repositories import TaskRecurrenceRepository
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import transactional

logger = structlog.get_logger(__name__)


class TaskSeriesRecurrenceService:
    """Changes the tasks that recur in a series, and says so."""

    def __init__(
        self,
        task_recurrence_repo: TaskRecurrenceRepository,
        event_publisher: OutboxEventPublisher,
    ) -> None:
        self.task_recurrence_repo = task_recurrence_repo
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
        transaction: AsyncConnection,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> None:
        """Make every task of a series about to be absorbed recur in the survivor.

        An open task the survivor already has is deleted instead, so a routine
        kept in both series is not done twice. The caller holds both series and
        has merged and moved the journals, which is what makes two tasks due on
        one day share a due journal.
        """
        duplicates = await self.task_recurrence_repo.delete_tasks_identical_in(
            absorbed_series_id=absorbed_series_id,
            survivor_series_id=survivor_series_id,
        )
        for duplicate in duplicates:
            await self.event_publisher.publish(
                TaskDeleted(
                    task_id=duplicate.task_id,
                    user_id=duplicate.user_id,
                    source=source,
                    changed_by=changed_by,
                    transaction=transaction,
                )
            )
        await self._replace(
            absorbed_series_id,
            SeriesRecurrence(series_id=survivor_series_id),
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
    ) -> None:
        changed = await self.task_recurrence_repo.replace_series_recurrence(
            series_id=series_id, replacement=replacement
        )
        change = (
            recurrence_event_value(SeriesRecurrence(series_id=series_id)),
            recurrence_event_value(replacement),
        )
        for task in changed:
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
        if changed:
            logger.info(
                "Series tasks' recurrence replaced",
                series_id=str(series_id),
                replacement=change[1],
                task_count=len(changed),
            )
