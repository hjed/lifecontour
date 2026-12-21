"""What today's briefing can mention of a journal or a list.

A list associated with a journal that is coming up or under way is briefed as
one line carrying its undated open tasks, and a dated task by a line naming the
journal it is due in. This is the read half of "did one of those lines change";
the date rules are in
:mod:`app.core.journal.services.daily_summary_invalidation_targets`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core_shared.models.date_window import DEFAULT_UPCOMING_DAYS_AHEAD, upcoming_window
from core_shared.models.tasks import TaskStatus

from app.core.journal.services.daily_summary_invalidation_targets import (
    DaySpan,
    day_span_of,
    reaches_todays_briefing,
    surfaces_on_todays_briefing,
)

if TYPE_CHECKING:
    import datetime
    from collections.abc import Collection, Sequence
    from zoneinfo import ZoneInfo

    from app.core.journal.models.repositories import JournalRepository
    from app.core.tasks.models.repositories import TaskListRepository, TaskRepository


class TodaysBriefingReach:
    """Answers which journals and lists today's briefing can mention."""

    def __init__(
        self,
        journal_repo: JournalRepository,
        task_repo: TaskRepository,
        task_list_repo: TaskListRepository,
    ) -> None:
        self.journal_repo = journal_repo
        self.task_repo = task_repo
        self.task_list_repo = task_list_repo

    async def journal_change_reaches(
        self,
        user_id: str,
        journal_id: int,
        spans: Sequence[DaySpan],
        *,
        tz: ZoneInfo,
        today: datetime.date,
    ) -> bool:
        """Whether a change to this journal can change today's briefing.

        It can through a task due in it, a list associated with it, or a task
        whose list another journal surfaces. The last holds however far away
        this journal is: cancelling it leaves the task undated, which puts it on
        its list's line.

        Args:
            user_id: The journal's owner
            journal_id: The journal that changed
            spans: The days it occupies, and any it has just left
            tz: The owner's timezone
            today: Today's date in that timezone
        """
        return (
            await self._holds_briefed_tasks(user_id, journal_id, spans, today)
            or await self._surfaces_a_list(user_id, journal_id, spans, today)
            or await self._holds_a_surfaced_lists_task(
                user_id, journal_id, tz=tz, today=today
            )
        )

    async def _holds_briefed_tasks(
        self,
        user_id: str,
        journal_id: int,
        spans: Sequence[DaySpan],
        today: datetime.date,
    ) -> bool:
        """Whether a not-done task due in this journal is on today's briefing.

        The span rule first, so a journal out of reach is not counted.
        """
        window = upcoming_window(today, DEFAULT_UPCOMING_DAYS_AHEAD)
        if not any(
            reaches_todays_briefing(span, today=today, window=window) for span in spans
        ):
            return False
        counts = await self.task_repo.count_not_done_tasks_by_due_journal(
            [journal_id], user_id
        )
        return counts.get(journal_id, 0) > 0

    async def _surfaces_a_list(
        self,
        user_id: str,
        journal_id: int,
        spans: Sequence[DaySpan],
        today: datetime.date,
    ) -> bool:
        """Whether an unarchived list on this journal is on today's briefing."""
        window = upcoming_window(today, DEFAULT_UPCOMING_DAYS_AHEAD)
        if not any(
            surfaces_on_todays_briefing(span, today=today, window=window)
            for span in spans
        ):
            return False
        lists = await self.task_list_repo.find_associated_with_journal(
            journal_id, user_id
        )
        return any(not task_list.is_archived for task_list in lists)

    async def _holds_a_surfaced_lists_task(
        self, user_id: str, journal_id: int, *, tz: ZoneInfo, today: datetime.date
    ) -> bool:
        """Whether an open task due in this journal sits on a surfaced list."""
        tasks = await self.task_repo.find_tasks_for_journal(journal_id, user_id)
        return await self.any_list_is_surfaced(
            user_id,
            {
                task.task_list_id
                for task in tasks
                if task.task_list_id is not None
                and task.due_journal_id == journal_id
                and task.status is TaskStatus.NOT_DONE
            },
            tz=tz,
            today=today,
        )

    async def any_journal_surfaces_lists(
        self,
        user_id: str,
        journal_ids: Collection[int],
        *,
        tz: ZoneInfo,
        today: datetime.date,
    ) -> bool:
        """Whether a list on any of these journals is on today's briefing.

        A journal deleted since surfaces nothing: the delete announces the
        association it removed.
        """
        if not journal_ids:
            return False
        window = upcoming_window(today, DEFAULT_UPCOMING_DAYS_AHEAD)
        journals = await self.journal_repo.find_by_ids_for_user(
            user_id, sorted(journal_ids)
        )
        return any(
            surfaces_on_todays_briefing(
                day_span_of(journal.event_date_range, tz), today=today, window=window
            )
            for journal in journals
        )

    async def any_list_is_surfaced(
        self,
        user_id: str,
        task_list_ids: Collection[int],
        *,
        tz: ZoneInfo,
        today: datetime.date,
    ) -> bool:
        """Whether any of these lists is, or may have been, on today's briefing.

        A list deleted since can no longer say which journal it belonged to, so
        it counts as surfaced. An archived one does not: archiving it announces
        the line it removed.
        """
        if not task_list_ids:
            return False
        lists = await self.task_list_repo.find_by_ids(sorted(task_list_ids), user_id)
        if any(task_list_id not in lists for task_list_id in task_list_ids):
            return True
        return await self.any_journal_surfaces_lists(
            user_id,
            {
                task_list.associated_journal_id
                for task_list in lists.values()
                if task_list.associated_journal_id is not None
                and not task_list.is_archived
            },
            tz=tz,
            today=today,
        )
