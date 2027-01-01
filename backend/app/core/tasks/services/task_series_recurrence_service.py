"""The tasks domain's half of a journal series' delete.

The series domain decides that a series goes; what that does to the tasks
recurring in it, and what each of them announces, belongs here — the same seam
as :class:`TaskJournalDeletionService` is for a journal delete.
"""

from uuid import UUID

import structlog
from core_shared.models.history import Provenance
from core_shared.models.tasks import SeriesRecurrence
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.models.events import TaskUpdated, recurrence_event_value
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
        stopped = await self.task_recurrence_repo.replace_series_recurrence(
            series_id=series_id, replacement=None
        )
        change = (recurrence_event_value(SeriesRecurrence(series_id=series_id)), None)
        for task in stopped:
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
        if stopped:
            logger.info(
                "Tasks stopped recurring in a deleted series",
                series_id=str(series_id),
                task_count=len(stopped),
            )
