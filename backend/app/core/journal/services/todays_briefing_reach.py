"""Whether a list is on today's briefing through the journal it belongs to.

A list associated with a journal that is coming up or under way is briefed as
one line carrying its undated open tasks. This is the read half of "did that
line change"; the date rule is
:func:`~app.core.journal.services.daily_summary_invalidation_targets.surfaces_on_todays_briefing`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core_shared.models.date_window import DEFAULT_UPCOMING_DAYS_AHEAD, upcoming_window

from app.core.journal.services.daily_summary_invalidation_targets import (
    day_span_of,
    surfaces_on_todays_briefing,
)

if TYPE_CHECKING:
    import datetime
    from collections.abc import Collection
    from zoneinfo import ZoneInfo

    from app.core.journal.models.repositories import JournalRepository
    from app.core.tasks.models.repositories import TaskListRepository


class TodaysBriefingReach:
    """Answers which lists today's briefing can mention."""

    def __init__(
        self, journal_repo: JournalRepository, task_list_repo: TaskListRepository
    ) -> None:
        self.journal_repo = journal_repo
        self.task_list_repo = task_list_repo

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
