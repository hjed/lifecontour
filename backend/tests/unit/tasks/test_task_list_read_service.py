"""Unit tests for the task list read service: its listing, its open counts
and each list's associated journal.

The listing answers each list with its open-task count: Phase 14's per-list
counts, read in one statement for the listed page, with a list that has no
open tasks reported as zero rather than left out. The page's total is the
repository's, whatever the page holds.

Every list read also carries the list's journal, resolved the way a task's
journals are: one owner-scoped journal fetch and one cancellation lookup for
the whole batch, dated in the user's timezone, read once. How a journal is
dated and judged cancelled is the shared resolver's, covered by the task read
service's suite and the endpoint integration tests; here only the wiring is.
"""

import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from core_shared.models.journals import EventDateRange, Journal
from core_shared.models.tasks import (
    TaskJournalRef,
    TaskList,
    TaskListArchiveFilter,
    TaskListListing,
    TaskListNotFoundError,
    TaskListPage,
    TaskListPageWindow,
    TaskListSummary,
    TaskListSummaryPage,
    TaskListView,
)

from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.tasks.services.task_list_read_service import TaskListReadService
from app.core.tasks.services.upcoming_bounds import timely_window
from tests.unit.tasks.task_doubles import USER_ID

CLUB_MEETING_ID = 12
HUT_TRIP_ID = 13
CLUB_MEETING_DAY = datetime.date(2026, 11, 18)
HUT_TRIP_DAY = datetime.date(2026, 11, 21)
NOW = datetime.datetime(2026, 11, 16, 12, tzinfo=datetime.UTC)


def task_list(
    task_list_id: int, name: str, *, journal_id: int | None = None
) -> TaskList:
    return TaskList(
        id=task_list_id,
        user_id=USER_ID,
        name=name,
        position=0,
        associated_journal_id=journal_id,
    )


def journal(journal_id: int, title: str, day: datetime.date) -> Journal:
    start = datetime.datetime.combine(day, datetime.time(9, 0), tzinfo=datetime.UTC)
    return Journal(
        id=journal_id,
        user_id=USER_ID,
        title=title,
        content="content",
        event_date_range=EventDateRange(start=start, end=start),
    )


def ref(journal_id: int, title: str, day: datetime.date) -> TaskJournalRef:
    return TaskJournalRef(
        id=journal_id, title=title, date=day, last_day=day, cancelled=False
    )


CLUB_MEETING = ref(CLUB_MEETING_ID, "Club meeting", CLUB_MEETING_DAY)
HUT_TRIP = ref(HUT_TRIP_ID, "Hut trip", HUT_TRIP_DAY)


class Doubles:
    """The service under test and the ports a test asserts on."""

    def __init__(
        self,
        lists: list[TaskList],
        counts: dict[int, int],
        *,
        total: int | None = None,
    ) -> None:
        self.task_list_repo = AsyncMock()
        self.task_list_repo.list_for_user.return_value = TaskListPage(
            task_lists=tuple(lists), total=len(lists) if total is None else total
        )
        self.task_repo = AsyncMock()
        self.task_repo.count_open_tasks_by_list.return_value = counts
        self.journal_repo = AsyncMock()
        self.journal_repo.find_by_ids_for_user.return_value = [
            journal(CLUB_MEETING_ID, "Club meeting", CLUB_MEETING_DAY),
            journal(HUT_TRIP_ID, "Hut trip", HUT_TRIP_DAY),
        ]
        self.calendar_info_repo = AsyncMock()
        self.calendar_info_repo.find_cancelled_journal_ids.return_value = set()
        self.settings_repo = AsyncMock()
        self.settings_repo.get_timezone.return_value = None
        self.read_service = TaskListReadService(
            task_list_repo=self.task_list_repo,
            task_repo=self.task_repo,
            journal_repo=self.journal_repo,
            calendar_info_repo=self.calendar_info_repo,
            date_resolver=JournalDateResolver(self.settings_repo),
        )


def service(
    lists: list[TaskList], counts: dict[int, int], *, total: int | None = None
) -> tuple[TaskListReadService, AsyncMock, AsyncMock]:
    doubles = Doubles(lists, counts, total=total)
    return doubles.read_service, doubles.task_list_repo, doubles.task_repo


class TestTheListingCarriesOpenCounts:
    async def test_each_list_carries_its_count_and_an_empty_one_zero(self) -> None:
        packing, shopping = task_list(1, "Packing"), task_list(2, "Shopping")
        read_service, _, _ = service([packing, shopping], {1: 3})

        listing = await read_service.list_task_lists(
            user_id=USER_ID,
            listing=TaskListListing(archived=TaskListArchiveFilter.ACTIVE),
        )

        assert listing == TaskListSummaryPage(
            summaries=(
                TaskListSummary(
                    view=TaskListView(task_list=packing, associated_journal=None),
                    open_task_count=3,
                ),
                TaskListSummary(
                    view=TaskListView(task_list=shopping, associated_journal=None),
                    open_task_count=0,
                ),
            ),
            total=2,
        )

    async def test_the_counts_are_one_owner_scoped_read_for_the_listed_page(
        self,
    ) -> None:
        asked = TaskListListing(
            archived=TaskListArchiveFilter.ARCHIVED,
            name_contains="trip",
            page=TaskListPageWindow(limit=2, offset=2),
        )
        read_service, task_list_repo, task_repo = service(
            [task_list(7, "Bali trip"), task_list(4, "Snow trip")], {}, total=9
        )

        listing = await read_service.list_task_lists(
            user_id=USER_ID, listing=asked, now=NOW
        )

        task_list_repo.list_for_user.assert_awaited_once_with(
            USER_ID, asked, timely_window=timely_window(ZoneInfo("UTC"), NOW)
        )
        task_repo.count_open_tasks_by_list.assert_awaited_once_with([7, 4], USER_ID)
        assert listing.total == 9

    async def test_an_empty_page_asks_for_no_counts_and_keeps_the_total(
        self,
    ) -> None:
        read_service, _, task_repo = service([], {}, total=5)

        listing = await read_service.list_task_lists(
            user_id=USER_ID,
            listing=TaskListListing(
                archived=TaskListArchiveFilter.ARCHIVED,
                page=TaskListPageWindow(limit=20, offset=20),
            ),
        )

        assert listing == TaskListSummaryPage(summaries=(), total=5)
        task_repo.count_open_tasks_by_list.assert_not_awaited()


class TestEachListCarriesItsJournal:
    async def test_the_batch_resolves_only_its_associated_journals_once(
        self,
    ) -> None:
        meeting_prep = task_list(1, "Meeting prep", journal_id=CLUB_MEETING_ID)
        shopping = task_list(2, "Shopping")
        hut_gear = task_list(3, "Hut gear", journal_id=HUT_TRIP_ID)
        doubles = Doubles([], {})

        views = await doubles.read_service.views(
            USER_ID, [meeting_prep, shopping, hut_gear]
        )

        assert views == (
            TaskListView(task_list=meeting_prep, associated_journal=CLUB_MEETING),
            TaskListView(task_list=shopping, associated_journal=None),
            TaskListView(task_list=hut_gear, associated_journal=HUT_TRIP),
        )
        doubles.journal_repo.find_by_ids_for_user.assert_awaited_once_with(
            USER_ID, [CLUB_MEETING_ID, HUT_TRIP_ID]
        )
        doubles.calendar_info_repo.find_cancelled_journal_ids.assert_awaited_once()
        doubles.settings_repo.get_timezone.assert_awaited_once_with(USER_ID)

    async def test_lists_with_no_journal_read_neither_timezone_nor_journals(
        self,
    ) -> None:
        shopping = task_list(2, "Shopping")
        doubles = Doubles([], {})

        views = await doubles.read_service.views(USER_ID, [shopping])

        assert views == (TaskListView(task_list=shopping, associated_journal=None),)
        doubles.settings_repo.get_timezone.assert_not_awaited()
        doubles.journal_repo.find_by_ids_for_user.assert_not_awaited()
        doubles.calendar_info_repo.find_cancelled_journal_ids.assert_not_awaited()

    async def test_a_journal_the_fetch_does_not_return_reads_as_none(
        self,
    ) -> None:
        doubles = Doubles([], {})
        doubles.journal_repo.find_by_ids_for_user.return_value = []
        orphaned = task_list(1, "Meeting prep", journal_id=CLUB_MEETING_ID)

        view = await doubles.read_service.view(USER_ID, orphaned)

        assert view == TaskListView(task_list=orphaned, associated_journal=None)

    async def test_one_list_reads_with_its_journal(self) -> None:
        meeting_prep = task_list(1, "Meeting prep", journal_id=CLUB_MEETING_ID)
        doubles = Doubles([], {})
        doubles.task_list_repo.find_by_id.return_value = meeting_prep

        view = await doubles.read_service.get_task_list_view(
            user_id=USER_ID, task_list_id=1
        )

        assert view == TaskListView(
            task_list=meeting_prep, associated_journal=CLUB_MEETING
        )
        doubles.task_list_repo.find_by_id.assert_awaited_once_with(1, USER_ID)

    async def test_an_unknown_list_is_not_found(self) -> None:
        doubles = Doubles([], {})
        doubles.task_list_repo.find_by_id.return_value = None

        with pytest.raises(TaskListNotFoundError):
            await doubles.read_service.get_task_list_view(
                user_id=USER_ID, task_list_id=99
            )

    async def test_the_listing_carries_each_lists_journal_beside_its_count(
        self,
    ) -> None:
        meeting_prep = task_list(1, "Meeting prep", journal_id=CLUB_MEETING_ID)
        shopping = task_list(2, "Shopping")
        doubles = Doubles([meeting_prep, shopping], {1: 2})

        listing = await doubles.read_service.list_task_lists(
            user_id=USER_ID,
            listing=TaskListListing(archived=TaskListArchiveFilter.ACTIVE),
        )

        assert listing.summaries == (
            TaskListSummary(
                view=TaskListView(
                    task_list=meeting_prep, associated_journal=CLUB_MEETING
                ),
                open_task_count=2,
            ),
            TaskListSummary(
                view=TaskListView(task_list=shopping, associated_journal=None),
                open_task_count=0,
            ),
        )
        doubles.journal_repo.find_by_ids_for_user.assert_awaited_once_with(
            USER_ID, [CLUB_MEETING_ID]
        )
        doubles.settings_repo.get_timezone.assert_awaited_once_with(USER_ID)
