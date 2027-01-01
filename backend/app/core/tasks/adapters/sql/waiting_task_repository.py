"""SQL implementation of :class:`WaitingTaskRepository`."""

from collections.abc import Collection
from uuid import UUID

from core_shared.models.journals import EventState
from core_shared.models.tasks import TaskStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.models.repositories import (
    EndedWait,
    RoutineCopy,
    RoutinePlace,
    WaitingTaskRepository,
)

# A copy made before its original last closed came from an earlier completion.
_IS_PLACED_COPY = """(
    EXISTS (
        SELECT 1
        FROM tasks original
        JOIN task_lists original_list ON original_list.id = original.task_list_id
        JOIN journal_series_members place
          ON place.series_id = original.recurrence_series_id
         AND place.journal_id = original.due_journal_id
        JOIN journal_calendar_info event
          ON event.journal_id = original.due_journal_id
         AND event.event_state = :event_cancelled
        WHERE original.id = t.recurrence_of_task_id
          AND original.user_id = t.user_id
          AND original.recurrence_series_id = t.recurrence_series_id
          AND original.status = :cancelled
          AND original_list.archived_at IS NULL
          AND t.created_at >= original.closed_at
    )
    AND NOT EXISTS (
        SELECT 1 FROM task_intermediate_journals link WHERE link.task_id = t.id
    )
)"""

_IS_AFFECTED = f"""
    t.user_id = :user_id
    AND t.recurrence_series_id = ANY(:series_ids)
    AND (t.status = :cancelled
         OR (t.status = :open
             AND t.due_journal_id = ANY(:journal_ids)
             AND EXISTS (
                 SELECT 1 FROM journal_series_members m
                 WHERE m.series_id = t.recurrence_series_id
                   AND m.journal_id = t.due_journal_id
             )))
    AND EXISTS (
        SELECT 1 FROM task_lists l
        WHERE l.id = t.task_list_id AND l.archived_at IS NULL
    )
    AND NOT {_IS_PLACED_COPY}
"""

_STATUSES = {
    "cancelled": TaskStatus.CANCELLED.value,
    "open": TaskStatus.NOT_DONE.value,
    "event_cancelled": EventState.CANCELLED.value,
}

_FIND_SERIES_OF_JOURNALS = text(
    """
    SELECT s.id
    FROM journal_series s
    WHERE s.user_id = :user_id
      AND (EXISTS (SELECT 1 FROM journal_series_members m
                   WHERE m.series_id = s.id AND m.journal_id = ANY(:journal_ids))
           OR EXISTS (SELECT 1 FROM tasks t
                      WHERE t.recurrence_series_id = s.id
                        AND t.user_id = :user_id
                        AND t.due_journal_id = ANY(:journal_ids)))
    """
)

_FIND_PLACES = text(
    f"""
    SELECT DISTINCT t.recurrence_series_id AS series_id, t.due_journal_id
    FROM tasks t
    WHERE {_IS_AFFECTED}
    """
).bindparams(**_STATUSES)

# The copies are locked with them: one taken afterwards would be out of id order.
_LOCK_AFFECTED = text(
    f"""
    SELECT t.id, ({_IS_AFFECTED}) AS is_affected
    FROM tasks t
    WHERE ({_IS_AFFECTED})
       OR EXISTS (
           SELECT 1 FROM tasks original
           WHERE original.id = t.recurrence_of_task_id
             AND original.user_id = :user_id
             AND original.recurrence_series_id = ANY(:series_ids)
             AND original.status = :cancelled
       )
    ORDER BY t.id
    FOR NO KEY UPDATE OF t
    """
).bindparams(**_STATUSES)

_IS_PLACED = text(
    f"""
    SELECT {_IS_PLACED_COPY}
    FROM tasks t
    WHERE t.id = :task_id AND t.user_id = :user_id
    """
).bindparams(
    cancelled=TaskStatus.CANCELLED.value, event_cancelled=EventState.CANCELLED.value
)

_FIND_COPY = text(
    """
    SELECT copy.id,
           EXISTS (SELECT 1 FROM task_intermediate_journals link
                   WHERE link.task_id = copy.id) AS placed_by_hand,
           EXISTS (SELECT 1 FROM tasks later
                   WHERE later.recurrence_of_task_id = copy.id
                     AND later.created_at >= copy.closed_at) AS has_copy
    FROM tasks original
    JOIN tasks copy ON copy.recurrence_of_task_id = original.id
    WHERE original.id = :task_id
      AND original.user_id = :user_id
      AND copy.user_id = :user_id
      AND copy.created_at >= original.closed_at
    ORDER BY copy.id DESC
    LIMIT 1
    """
)

_FIND_LIVE_JOURNALS = text(
    """
    SELECT j.id
    FROM journals j
    WHERE j.id = ANY(:journal_ids)
      AND j.user_id = :user_id
      AND NOT EXISTS (
          SELECT 1 FROM journal_calendar_info info
          WHERE info.journal_id = j.id AND info.event_state = :cancelled
      )
    """
).bindparams(cancelled=EventState.CANCELLED.value)

_IS_MEMBER = text(
    """
    SELECT EXISTS (
        SELECT 1
        FROM journal_series_members m
        JOIN journal_series s ON s.id = m.series_id
        WHERE m.series_id = :series_id
          AND m.journal_id = :journal_id
          AND s.user_id = :user_id
    )
    """
)

# The copy's list is locked before its original, as a move of the original onto
# that list locks them. The count makes the second read wait for the first.
_END_WAIT_OF_ORIGINAL = text(
    """
    WITH held_list AS MATERIALIZED (
        SELECT l.id
        FROM task_lists l
        JOIN tasks copy ON copy.task_list_id = l.id
        WHERE copy.id = :copy_id AND copy.user_id = :user_id
        FOR SHARE OF l
    ), waiting AS (
        SELECT original.id, original.recurrence_series_id AS series_id
        FROM tasks copy
        JOIN tasks original ON original.id = copy.recurrence_of_task_id
        WHERE copy.id = :copy_id
          AND copy.user_id = :user_id
          AND original.user_id = :user_id
          AND original.status = :cancelled
          AND original.recurrence_series_id IS NOT NULL
          AND copy.created_at >= original.closed_at
          AND (SELECT count(*) FROM held_list) >= 0
        FOR NO KEY UPDATE OF original
    )
    UPDATE tasks
    SET recurrence_mode = NULL,
        recurrence_series_id = NULL,
        updated_at = now()
    FROM waiting
    WHERE tasks.id = waiting.id
    RETURNING tasks.id, waiting.series_id
    """
).bindparams(cancelled=TaskStatus.CANCELLED.value)


class SqlWaitingTaskRepository(WaitingTaskRepository):
    """Finds the tasks a cancelled event left waiting, over a request connection."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.conn = connection

    async def find_series_of_journals(
        self, journal_ids: Collection[int], user_id: str
    ) -> set[UUID]:
        rows = await self.conn.scalars(
            _FIND_SERIES_OF_JOURNALS,
            {"journal_ids": list(journal_ids), "user_id": user_id},
        )
        return set(rows)

    async def find_places(
        self,
        series_ids: Collection[UUID],
        user_id: str,
        *,
        cancelled_journal_ids: Collection[int],
    ) -> list[RoutinePlace]:
        rows = await self.conn.execute(
            _FIND_PLACES, _affected(series_ids, user_id, cancelled_journal_ids)
        )
        return [RoutinePlace(row.series_id, row.due_journal_id) for row in rows]

    async def lock_affected(
        self,
        series_ids: Collection[UUID],
        user_id: str,
        *,
        cancelled_journal_ids: Collection[int],
    ) -> list[int]:
        rows = await self.conn.execute(
            _LOCK_AFFECTED, _affected(series_ids, user_id, cancelled_journal_ids)
        )
        return [row.id for row in rows if row.is_affected]

    async def is_placed_copy(self, task_id: int, user_id: str) -> bool:
        placed = await self.conn.scalar(
            _IS_PLACED, {"task_id": task_id, "user_id": user_id}
        )
        return bool(placed)

    async def find_copy(self, original_id: int, user_id: str) -> RoutineCopy | None:
        result = await self.conn.execute(
            _FIND_COPY, {"task_id": original_id, "user_id": user_id}
        )
        row = result.one_or_none()
        return (
            None
            if row is None
            else RoutineCopy(row.id, row.placed_by_hand, row.has_copy)
        )

    async def find_live_journals(
        self, journal_ids: Collection[int], user_id: str
    ) -> set[int]:
        rows = await self.conn.scalars(
            _FIND_LIVE_JOURNALS,
            {"journal_ids": list(journal_ids), "user_id": user_id},
        )
        return set(rows)

    async def is_member(self, place: RoutinePlace, user_id: str) -> bool:
        member = await self.conn.scalar(
            _IS_MEMBER,
            {
                "series_id": place.series_id,
                "journal_id": place.due_journal_id,
                "user_id": user_id,
            },
        )
        return bool(member)

    async def end_wait_of_original(
        self, copy_id: int, user_id: str
    ) -> EndedWait | None:
        result = await self.conn.execute(
            _END_WAIT_OF_ORIGINAL, {"copy_id": copy_id, "user_id": user_id}
        )
        row = result.one_or_none()
        return None if row is None else EndedWait(row.id, row.series_id)


def _affected(
    series_ids: Collection[UUID], user_id: str, cancelled_journal_ids: Collection[int]
) -> dict[str, object]:
    return {
        "series_ids": list(series_ids),
        "user_id": user_id,
        "journal_ids": list(cancelled_journal_ids),
    }
