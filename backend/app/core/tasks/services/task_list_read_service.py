"""Reading task lists back for their owner.

Separate from :class:`TaskListService` for the reason ``TaskReadService`` is
separate from ``TaskService``: a read needs no transaction, lock or event, and a
caller that only reads a list should not be handed the ability to change one.

Every read is owner-scoped in the repository, so another user's list is
reported exactly as a missing one.

Every read answers with :class:`TaskListView`: the list and its associated
journal, resolved as a task's journals are, so a write's response is the same
shape when its controller passes the written list through :meth:`view`.
"""

import datetime
from collections.abc import Sequence
from zoneinfo import ZoneInfo

from core_shared.models.tasks import (
    TaskJournalRef,
    TaskList,
    TaskListListing,
    TaskListNotFoundError,
    TaskListSummary,
    TaskListSummaryPage,
    TaskListView,
)

from app.core.journal.models.repositories import (
    CalendarInfoRepository,
    JournalRepository,
)
from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.tasks.models.repositories import TaskListRepository, TaskRepository
from app.core.tasks.services.journal_refs import resolve_journal_refs
from app.core.tasks.services.upcoming_bounds import timely_window


class TaskListReadService:
    """Reads one list, or a listing of the owner's lists."""

    def __init__(
        self,
        task_list_repo: TaskListRepository,
        task_repo: TaskRepository,
        journal_repo: JournalRepository,
        calendar_info_repo: CalendarInfoRepository,
        date_resolver: JournalDateResolver,
    ) -> None:
        self.task_list_repo = task_list_repo
        # For the listing's open-task counts, which are task rows.
        self.task_repo = task_repo
        self.journal_repo = journal_repo
        self.calendar_info_repo = calendar_info_repo
        self.date_resolver = date_resolver

    async def get_task_list_view(
        self, *, user_id: str, task_list_id: int
    ) -> TaskListView:
        """Return one of the user's lists with its journal.

        Raises:
            TaskListNotFoundError: No such list, it belongs to someone else, or
                it is a template, which no working-list read returns.
        """
        found = await self.task_list_repo.find_by_id(task_list_id, user_id)
        if found is None or not found.is_working_list:
            raise TaskListNotFoundError(task_list_id)
        return await self.view(user_id, found)

    async def view(self, user_id: str, task_list: TaskList) -> TaskListView:
        """One of the user's lists with its journal."""
        (found,) = await self.views(user_id, [task_list])
        return found

    async def views(
        self,
        user_id: str,
        task_lists: Sequence[TaskList],
        *,
        zone: ZoneInfo | None = None,
    ) -> tuple[TaskListView, ...]:
        """The user's lists, each with its journal, in the order given.

        The timezone is read once, unless given as ``zone``, and the journals resolved in one batch, for
        the associated lists only; with none associated, neither is read. A
        journal the batch does not return reads as ``None``: it was deleted
        after the list was read.
        """
        journal_ids = list(
            dict.fromkeys(
                task_list.associated_journal_id
                for task_list in task_lists
                if task_list.associated_journal_id is not None
            )
        )
        refs: dict[int, TaskJournalRef] = {}
        if journal_ids:
            zone = zone or await self.date_resolver.timezone_for(user_id)
            refs = await resolve_journal_refs(
                self.journal_repo, self.calendar_info_repo, user_id, journal_ids, zone
            )
        return tuple(
            TaskListView(
                task_list=task_list,
                associated_journal=(
                    refs.get(task_list.associated_journal_id)
                    if task_list.associated_journal_id is not None
                    else None
                ),
            )
            for task_list in task_lists
        )

    async def list_task_lists(
        self,
        *,
        user_id: str,
        listing: TaskListListing,
        now: datetime.datetime | None = None,
    ) -> TaskListSummaryPage:
        """Return the user's working lists for one listing, each with its open-task
        count, in the order the repository defines for its archived filter:
        manual order for ``ACTIVE`` and ``ALL``, most-recently-archived first
        for ``ARCHIVED``. ``ACTIVE`` leaves out an instance list until its
        journal enters the upcoming window, judged from ``now``.

        The counts are one owner-scoped statement for the listed page, and a
        list with no open tasks — absent from the counts — reads as zero. Each
        list carries its journal, resolved for the page in one batch. The
        total is every list the listing matches, across pages.
        """
        zone = await self.date_resolver.timezone_for(user_id)
        page = await self.task_list_repo.list_for_user(
            user_id, listing, timely_window=timely_window(zone, now)
        )
        if not page.task_lists:
            return TaskListSummaryPage(summaries=(), total=page.total)
        # A listed list is persisted, so its id is always set.
        list_ids = [task_list.id for task_list in page.task_lists if task_list.id]
        counts = await self.task_repo.count_open_tasks_by_list(list_ids, user_id)
        views = await self.views(user_id, page.task_lists, zone=zone)
        return TaskListSummaryPage(
            summaries=tuple(
                TaskListSummary(
                    view=view,
                    open_task_count=counts.get(view.task_list.id or 0, 0),
                )
                for view in views
            ),
            total=page.total,
        )
