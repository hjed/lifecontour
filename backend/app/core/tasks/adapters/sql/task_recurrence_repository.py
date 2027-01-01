"""SQL implementation of :class:`TaskRecurrenceRepository`."""

from uuid import UUID

from core_shared.models.tasks import SeriesRecurrence
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.adapters.sql.task_repository import recurrence_columns
from app.core.tasks.models.repositories import OwnedTask, TaskRecurrenceRepository

_LOCK_SERIES_TASKS = text(
    """
    SELECT id, user_id
    FROM tasks
    WHERE recurrence_series_id = :series_id
    ORDER BY id
    FOR NO KEY UPDATE
    """
)

_WRITE_RECURRENCE = text(
    """
    UPDATE tasks
    SET recurrence_mode = :recurrence_mode,
        recurrence_interval_count = :recurrence_interval_count,
        recurrence_interval_unit = :recurrence_interval_unit,
        recurrence_series_id = :recurrence_series_id,
        updated_at = now()
    WHERE id = ANY(:task_ids)
    """
)


class SqlTaskRecurrenceRepository(TaskRecurrenceRepository):
    """Rewrites a series' tasks' recurrence over a request connection."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.conn = connection

    async def replace_series_recurrence(
        self, *, series_id: UUID, replacement: SeriesRecurrence | None
    ) -> list[OwnedTask]:
        rows = await self.conn.execute(_LOCK_SERIES_TASKS, {"series_id": series_id})
        tasks = [OwnedTask(task_id=row.id, user_id=row.user_id) for row in rows]
        if tasks:
            await self.conn.execute(
                _WRITE_RECURRENCE,
                {
                    "task_ids": [task.task_id for task in tasks],
                    **recurrence_columns(replacement),
                },
            )
        return tasks
