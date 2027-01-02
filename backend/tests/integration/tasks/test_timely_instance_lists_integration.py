"""Integration tests: an instance list joins its owner's lists while timely.

The repository suite pins the rule against a given window. These prove where
the window comes from — the owner's today, in their timezone — that a journal's
new date is followed, and that a move counts the lists the listing returns.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from core_shared.models.tasks import (
    TaskList,
    TaskListArchiveFilter,
    TaskListKind,
    TaskListListing,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.settings.models import UserSettings
from app.core.tasks.services.task_list_read_service import TaskListReadService
from tests.integration.tasks.task_seeding import (
    USER_ID,
    create_journal,
    make_task_container,
    seed_task_list,
    seed_task_list_id,
)
from tests.task_list_service_factory import build_task_list_service

pytestmark = pytest.mark.integration

# 16 November in UTC and already 17 November in Sydney.
NOW = datetime(2026, 11, 16, 14, tzinfo=UTC)
FAR_OFF = NOW + timedelta(days=60)
# 24 November in both, which is day eight in UTC and day seven in Sydney.
SYDNEYS_SEVENTH_DAY = datetime(2026, 11, 24, 10, tzinfo=UTC)


@pytest_asyncio.fixture
async def list_read_service(
    async_connection: AsyncConnection,
) -> AsyncIterator[TaskListReadService]:
    container = make_task_container(async_connection)
    async with container() as request:
        yield await request.get(TaskListReadService)
    await container.close()


async def _listed_ids(read_service: TaskListReadService) -> list[int | None]:
    page = await read_service.list_task_lists(
        user_id=USER_ID,
        listing=TaskListListing(archived=TaskListArchiveFilter.ACTIVE),
        now=NOW,
    )
    return [summary.view.task_list.id for summary in page.summaries]


async def _seed_copy(conn: AsyncConnection, journal_id: int) -> int:
    copy = await seed_task_list(
        conn,
        "Weekly prep",
        kind=TaskListKind.INSTANCE,
        associated_journal_id=journal_id,
    )
    assert copy.id is not None
    return copy.id


async def _stored_order(conn: AsyncConnection) -> list[int]:
    result = await conn.execute(
        text("SELECT id FROM task_lists WHERE user_id = :user_id ORDER BY position"),
        {"user_id": USER_ID},
    )
    return [int(row.id) for row in result]


class TestTheWindowIsTheOwners:
    async def test_day_seven_is_judged_in_their_timezone(
        self,
        list_read_service: TaskListReadService,
        async_connection: AsyncConnection,
        journal_repository: SqlJournalRepository,
        user_settings_repository: SqlUserSettingsRepository,
    ) -> None:
        journal_id = await create_journal(journal_repository, start=SYDNEYS_SEVENTH_DAY)
        copy_id = await _seed_copy(async_connection, journal_id)

        in_utc = await _listed_ids(list_read_service)
        await user_settings_repository.save(
            UserSettings(user_id=USER_ID, timezone="Australia/Sydney")
        )
        in_sydney = await _listed_ids(list_read_service)

        assert in_utc == []
        assert in_sydney == [copy_id]


class TestAJournalsNewDateIsFollowed:
    async def test_its_list_is_shown_and_hidden_again(
        self,
        list_read_service: TaskListReadService,
        async_connection: AsyncConnection,
        journal_repository: SqlJournalRepository,
    ) -> None:
        journal_id = await create_journal(journal_repository, start=FAR_OFF)
        copy_id = await _seed_copy(async_connection, journal_id)

        async def listed_once_dated(start: datetime) -> list[int | None]:
            await async_connection.execute(
                text(
                    "UPDATE journals SET event_date_range_start = :start,"
                    " event_date_range_end = :start WHERE id = :id"
                ),
                {"start": start, "id": journal_id},
            )
            return await _listed_ids(list_read_service)

        assert await _listed_ids(list_read_service) == []
        assert await listed_once_dated(NOW + timedelta(days=2)) == [copy_id]
        assert await listed_once_dated(FAR_OFF) == []


class TestMovingAroundAHiddenList:
    # Stored order: first, hidden, second, third.
    @pytest_asyncio.fixture
    async def seeded(
        self,
        async_connection: AsyncConnection,
        journal_repository: SqlJournalRepository,
    ) -> tuple[int, int, int, int]:
        journal_id = await create_journal(journal_repository, start=FAR_OFF)
        first = await seed_task_list_id(async_connection)
        hidden = await _seed_copy(async_connection, journal_id)
        second = await seed_task_list_id(async_connection)
        third = await seed_task_list_id(async_connection)
        return first, hidden, second, third

    async def _move(
        self, conn: AsyncConnection, list_id: int, index: int
    ) -> list[TaskList]:
        return await build_task_list_service(conn).move_task_list(
            user_id=USER_ID,
            task_list_id=list_id,
            index=index,
            transaction=conn,
            now=NOW,
        )

    async def test_the_index_and_the_answer_leave_it_out(
        self,
        async_connection: AsyncConnection,
        seeded: tuple[int, int, int, int],
    ) -> None:
        first, hidden, second, third = seeded

        answer = await self._move(async_connection, third, 1)

        assert [each.id for each in answer] == [first, third, second]
        assert await _stored_order(async_connection) == [first, hidden, third, second]

    async def test_moving_it_places_it_and_still_leaves_it_out_of_the_answer(
        self,
        async_connection: AsyncConnection,
        seeded: tuple[int, int, int, int],
    ) -> None:
        first, hidden, second, third = seeded

        answer = await self._move(async_connection, hidden, 0)

        assert [each.id for each in answer] == [first, second, third]
        assert await _stored_order(async_connection) == [hidden, first, second, third]
