"""SQL implementation of :class:`TaskRecurrenceRepository`."""

from uuid import UUID

from core_shared.models.tasks import SeriesRecurrence, TaskStatus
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

_LOCK_TASKS_TO_COMPARE = text(
    """
    SELECT id
    FROM tasks
    WHERE recurrence_series_id = :absorbed_id
       OR (recurrence_series_id = :survivor_id AND status = :open)
    ORDER BY id
    FOR UPDATE
    """
).bindparams(open=TaskStatus.NOT_DONE.value)

_DELETE_IDENTICAL = text(
    """
    DELETE FROM tasks AS duplicate
    USING tasks AS kept
    WHERE duplicate.recurrence_series_id = :absorbed_id
      AND kept.recurrence_series_id = :survivor_id
      AND duplicate.status = :open
      AND kept.status = :open
      AND (kept.user_id, kept.task_list_id, kept.text, kept.flagged, kept.icon,
           kept.due_date, kept.due_journal_id, kept.creating_journal_id)
          IS NOT DISTINCT FROM
          (duplicate.user_id, duplicate.task_list_id, duplicate.text,
           duplicate.flagged, duplicate.icon, duplicate.due_date,
           duplicate.due_journal_id, duplicate.creating_journal_id)
      AND ARRAY(SELECT contact_id FROM task_contacts
                WHERE task_id = kept.id ORDER BY contact_id)
        = ARRAY(SELECT contact_id FROM task_contacts
                WHERE task_id = duplicate.id ORDER BY contact_id)
      AND ARRAY(SELECT journal_id FROM task_intermediate_journals
                WHERE task_id = kept.id ORDER BY journal_id)
        = ARRAY(SELECT journal_id FROM task_intermediate_journals
                WHERE task_id = duplicate.id ORDER BY journal_id)
    RETURNING duplicate.id, duplicate.user_id
    """
).bindparams(open=TaskStatus.NOT_DONE.value)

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

    async def delete_tasks_identical_in(
        self, *, absorbed_series_id: UUID, survivor_series_id: UUID
    ) -> list[OwnedTask]:
        series = {"absorbed_id": absorbed_series_id, "survivor_id": survivor_series_id}
        await self.conn.execute(_LOCK_TASKS_TO_COMPARE, series)
        rows = await self.conn.execute(_DELETE_IDENTICAL, series)
        return sorted(
            (OwnedTask(task_id=row.id, user_id=row.user_id) for row in rows),
            key=lambda task: task.task_id,
        )
