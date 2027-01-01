"""SQL implementation of :class:`TaskRecurrenceRepository`."""

from collections.abc import Collection, Iterable
from typing import Any
from uuid import UUID

from core_shared.models.tasks import SeriesRecurrence, TaskStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.adapters.sql.task_repository import recurrence_columns
from app.core.tasks.models.repositories import (
    DuplicateRoutines,
    OwnedTask,
    TaskRecurrenceRepository,
)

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
    WHERE recurrence_series_id = :survivor_id
       OR id = ANY(:moved_ids)
       OR id IN (SELECT recurrence_of_task_id FROM tasks WHERE id = ANY(:moved_ids))
    ORDER BY id
    FOR UPDATE
    """
)

_COPY_IS_UNEDITED = """
    (copy.task_list_id, copy.text, copy.flagged, copy.icon, copy.due_date,
     copy.contact_ids)
    IS NOT DISTINCT FROM
    (original.task_list_id, original.text, original.flagged, original.icon,
     original.due_date, original.contact_ids)
"""

# An event restored by the merge leaves its task a one-off beside the copy that
# carries the routine on, so a routine is its recurring task and, open, the task
# that one is the copy of. A copy that is done carries nothing on, and an edited
# one carries on other work: its original then replaces no task that recurs.
_ROUTINES = f"""
    routines AS (
        SELECT t.*,
               (t.id = ANY(:moved_ids)
                OR COALESCE(t.recurrence_of_task_id = ANY(:moved_ids), false)
                OR EXISTS (SELECT 1 FROM tasks copy
                           WHERE copy.recurrence_of_task_id = t.id
                             AND copy.id = ANY(:moved_ids))) AS moved,
               ARRAY(SELECT contact_id FROM task_contacts
                     WHERE task_id = t.id ORDER BY contact_id) AS contact_ids,
               ARRAY(SELECT journal_id FROM task_intermediate_journals
                     WHERE task_id = t.id ORDER BY journal_id) AS linked_journal_ids
        FROM tasks t
        WHERE (t.recurrence_series_id = :survivor_id
               AND t.status IN (:open, :cancelled))
           OR (t.status = :open
               AND EXISTS (SELECT 1 FROM tasks copy
                           WHERE copy.recurrence_of_task_id = t.id
                             AND copy.recurrence_series_id = :survivor_id
                             AND copy.status IN (:open, :cancelled)))
    ),
    twins AS (
        SELECT duplicate.id, duplicate.status, duplicate.redated_by_hand,
               kept.id AS kept_id,
               kept.recurrence_series_id IS NOT NULL AS kept_recurs
        FROM routines duplicate
        JOIN routines kept
          ON (kept.status, kept.user_id, kept.task_list_id, kept.text, kept.flagged,
              kept.icon, kept.due_date, kept.due_journal_id,
              kept.creating_journal_id, kept.contact_ids, kept.linked_journal_ids)
             IS NOT DISTINCT FROM
             (duplicate.status, duplicate.user_id, duplicate.task_list_id,
              duplicate.text, duplicate.flagged, duplicate.icon,
              duplicate.due_date, duplicate.due_journal_id,
              duplicate.creating_journal_id, duplicate.contact_ids,
              duplicate.linked_journal_ids)
        WHERE duplicate.moved AND NOT kept.moved
          AND (kept.recurrence_series_id IS NOT NULL
               OR duplicate.recurrence_series_id IS NULL
               OR EXISTS (SELECT 1
                          FROM routines original
                          JOIN routines copy
                            ON copy.recurrence_of_task_id = original.id
                          WHERE original.id = kept.id AND {_COPY_IS_UNEDITED}))
    )
"""

_STATUSES = {
    "open": TaskStatus.NOT_DONE.value,
    "cancelled": TaskStatus.CANCELLED.value,
}

# With its one-off original a duplicate of a task that recurs, an untouched copy
# would be that task's routine a second time.
_FIND_IDENTICAL = text(
    f"""
    WITH {_ROUTINES}
    SELECT id FROM twins WHERE status = :open
    UNION
    SELECT copy.id
    FROM twins
    JOIN routines original ON original.id = twins.id
    JOIN routines copy ON copy.recurrence_of_task_id = original.id
    WHERE twins.status = :open
      AND twins.kept_recurs
      AND original.recurrence_series_id IS NULL
      AND copy.status = :open
      AND NOT copy.redated_by_hand
      AND copy.linked_journal_ids = '{{}}'
      AND {_COPY_IS_UNEDITED}
    """
).bindparams(**_STATUSES)

# A task whose copy is deleted here gave its routine to that copy, so it must not
# take it back once it is reopened: the survivor's own task carries it on.
_END_DUPLICATE_ROUTINES = text(
    f"""
    WITH {_ROUTINES}
    UPDATE tasks AS closed
    SET recurrence_mode = NULL,
        recurrence_interval_count = NULL,
        recurrence_interval_unit = NULL,
        recurrence_series_id = NULL,
        updated_at = now()
    WHERE closed.status <> :open
      AND closed.recurrence_series_id = :survivor_id
      AND (closed.id IN (SELECT id FROM twins WHERE status = :cancelled)
           OR EXISTS (SELECT 1 FROM tasks copy
                      WHERE copy.id = ANY(:duplicate_ids)
                        AND copy.recurrence_of_task_id = closed.id
                        AND copy.created_at >= closed.closed_at))
    RETURNING closed.id, closed.user_id
    """
).bindparams(**_STATUSES)

_KEEP_REDATED_BY_HAND = text(
    f"""
    WITH {_ROUTINES}
    UPDATE tasks
    SET redated_by_hand = true
    WHERE NOT redated_by_hand
      AND id IN (SELECT kept_id FROM twins
                 WHERE status = :open AND redated_by_hand)
    """
).bindparams(**_STATUSES)

_DELETE_TASKS = text(
    "DELETE FROM tasks WHERE id = ANY(:duplicate_ids) RETURNING id, user_id"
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

    async def remove_duplicate_routines(
        self, *, moved_task_ids: Collection[int], survivor_series_id: UUID
    ) -> DuplicateRoutines:
        compared = {
            "moved_ids": list(moved_task_ids),
            "survivor_id": survivor_series_id,
        }
        await self.conn.execute(_LOCK_TASKS_TO_COMPARE, compared)
        duplicate_ids = list(await self.conn.scalars(_FIND_IDENTICAL, compared))
        ended = await self.conn.execute(
            _END_DUPLICATE_ROUTINES, {**compared, "duplicate_ids": duplicate_ids}
        )
        await self.conn.execute(_KEEP_REDATED_BY_HAND, compared)
        deleted = await self.conn.execute(
            _DELETE_TASKS, {"duplicate_ids": duplicate_ids}
        )
        return DuplicateRoutines(
            deleted=_owned_in_order(deleted), no_longer_recurring=_owned_in_order(ended)
        )


def _owned_in_order(rows: Iterable[Any]) -> list[OwnedTask]:
    return sorted(
        (OwnedTask(task_id=row.id, user_id=row.user_id) for row in rows),
        key=lambda task: task.task_id,
    )
