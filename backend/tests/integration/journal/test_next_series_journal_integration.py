"""Integration tests for finding the next journal in a series.

``find_next_journal_id`` answers where a recurring task's next copy is due: the
non-cancelled member right after the task's own due journal, or — when that
journal is not in the series — the first one from tomorrow on.
``find_and_hold`` reads the series it is asked about and keeps it from being
deleted, without blocking a journal merge that adds members to it.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from core_shared.models.journals.event_state import EventState
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    USER_ID,
    create_journal,
    mark_journal_as_event,
    seed_series,
)

pytestmark = pytest.mark.integration

_FIRST_DAY = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)
_TOMORROW = datetime(2026, 8, 18, 0, 0, tzinfo=UTC)


class Series:
    """A seeded series, and the lookup under test on it."""

    def __init__(self, conn: AsyncConnection, series_id: UUID) -> None:
        self.id = series_id
        self.repository = SqlJournalSeriesRepository(conn)
        self._conn = conn
        self._journals = SqlJournalRepository(conn)

    async def journal(
        self, start: datetime, *, user_id: str = USER_ID, member: bool = True
    ) -> int:
        journal_id = await create_journal(self._journals, start=start, user_id=user_id)
        if member:
            await self.repository.add_member(self.id, journal_id)
        return journal_id

    async def week(self, number: int) -> int:
        """The weekly member ``number`` weeks after the first day."""
        return await self.journal(_FIRST_DAY + timedelta(weeks=number))

    async def cancel(self, journal_id: int) -> None:
        await mark_journal_as_event(
            self._conn, journal_id, event_state=EventState.CANCELLED
        )

    async def next_after(
        self, due_journal_id: int | None, *, user_id: str = USER_ID
    ) -> int | None:
        return await self.repository.find_next_journal_id(
            self.id, user_id, due_journal_id=due_journal_id, tomorrow=_TOMORROW
        )


@pytest_asyncio.fixture
async def series(async_connection: AsyncConnection) -> Series:
    return Series(async_connection, await seed_series(async_connection))


class TestNextAfterTheDueJournal:
    """A due journal in the series is the place to count from."""

    async def test_the_one_right_after_it_even_when_that_is_past(
        self, series: Series
    ) -> None:
        due, following, _later = [await series.week(number) for number in range(3)]

        assert await series.next_after(due) == following

    async def test_a_second_journal_the_same_day_is_next(self, series: Series) -> None:
        due = await series.week(0)
        await series.week(1)
        same_day = await series.journal(_FIRST_DAY + timedelta(hours=3))

        assert await series.next_after(due) == same_day

    async def test_journals_starting_together_are_taken_in_id_order(
        self, series: Series
    ) -> None:
        first, second = [await series.week(0) for _ in range(2)]
        following = await series.week(1)

        assert await series.next_after(first) == second
        assert await series.next_after(second) == following

    async def test_the_last_journal_has_no_next(self, series: Series) -> None:
        await series.week(0)
        last = await series.week(1)

        assert await series.next_after(last) is None

    async def test_a_cancelled_journal_is_skipped(self, series: Series) -> None:
        due, cancelled, following = [await series.week(number) for number in range(3)]
        await series.cancel(cancelled)

        assert await series.next_after(due) == following

    async def test_a_cancelled_due_journal_still_marks_the_place(
        self, series: Series
    ) -> None:
        due, following, _later = [await series.week(number) for number in range(3)]
        await series.cancel(due)

        assert await series.next_after(due) == following

    async def test_an_event_that_is_not_cancelled_counts(
        self, series: Series, async_connection: AsyncConnection
    ) -> None:
        due, following = [await series.week(number) for number in range(2)]
        await mark_journal_as_event(
            async_connection, following, event_state=EventState.TENTATIVE
        )

        assert await series.next_after(due) == following


class TestNextFromTomorrow:
    """With no place in the series, the first journal from tomorrow is next."""

    async def test_no_due_journal(self, series: Series) -> None:
        await series.journal(_TOMORROW - timedelta(microseconds=1))
        await series.journal(_TOMORROW + timedelta(days=7))
        first = await series.journal(_TOMORROW)

        assert await series.next_after(None) == first

    async def test_a_due_journal_outside_the_series(self, series: Series) -> None:
        elsewhere = await series.journal(_FIRST_DAY, member=False)
        await series.week(1)
        first = await series.journal(_TOMORROW)

        assert await series.next_after(elsewhere) == first

    async def test_a_cancelled_journal_is_skipped(self, series: Series) -> None:
        cancelled = await series.journal(_TOMORROW)
        following = await series.journal(_TOMORROW + timedelta(days=7))
        await series.cancel(cancelled)

        assert await series.next_after(None) == following

    async def test_only_past_journals_have_no_next(self, series: Series) -> None:
        await series.week(0)

        assert await series.next_after(None) is None


class TestLookupScope:
    """Only the caller's own members of the caller's own series are found."""

    async def test_a_journal_outside_the_series_is_ignored(
        self, series: Series
    ) -> None:
        due = await series.week(0)
        await series.journal(_FIRST_DAY + timedelta(days=1), member=False)

        assert await series.next_after(due) is None

    async def test_another_users_journal_is_ignored(self, series: Series) -> None:
        due = await series.week(0)
        await series.journal(_FIRST_DAY + timedelta(days=1), user_id=OTHER_USER_ID)

        assert await series.next_after(due) is None

    async def test_another_users_series_answers_nothing(self, series: Series) -> None:
        due = await series.week(0)
        await series.week(1)

        assert await series.next_after(due, user_id=OTHER_USER_ID) is None


class TestFindAndHold:
    """The series is read by its owner only."""

    async def test_the_owner_reads_the_series(self, series: Series) -> None:
        held = await series.repository.find_and_hold(series.id, USER_ID)

        assert held is not None
        assert (held.id, held.name) == (series.id, "Weekly review")

    async def test_another_users_series_is_not_found(self, series: Series) -> None:
        assert await series.repository.find_and_hold(series.id, OTHER_USER_ID) is None

    async def test_an_unknown_series_is_not_found(self, series: Series) -> None:
        assert await series.repository.find_and_hold(uuid4(), USER_ID) is None
