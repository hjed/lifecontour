"""What calendar sync does to a task recurring in the series it is changing."""

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from core_shared.merged_alias_keys import merged_alias_key
from core_shared.models.history import Provenance
from core_shared.models.journals import EventState
from core_shared.models.tasks import SeriesRecurrence, TaskStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.integrations.journal_outbox_event_processor import (
    JournalOutboxEventProcessor,
)
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.tasks.services.task_event_cancellation_service import (
    task_event_cancellation_on,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import unit_of_work
from tests.integration.concurrency_helpers import overlap
from tests.integration.core.integrations.journal_sync_seeding import (
    MASTER_ID,
    USER_ID,
    build_processor,
    create_calendar,
    journal_exists,
    series_cancelled_event,
    sync_event,
)
from tests.integration.tasks.task_seeding import (
    create_list_task,
    seed_series,
    seed_task_list_id,
    task_events,
)
from tests.integration.tasks.weekly_series_seeding import (
    WEEKS,
    Row,
    Weekly,
    committed_weekly,
    routine,
    set_event_state,
)

pytestmark = pytest.mark.integration

OPEN = TaskStatus.NOT_DONE
CANCELLED = TaskStatus.CANCELLED

SPLIT_ID = f"{MASTER_ID}_R20270101T090000"
UNRELATED_ID = "9p7kac2r5m992mshlenq0j10pf"


@dataclass(frozen=True)
class SyncedRoutine:
    """A synced weekly event and the task recurring in its series."""

    conn: AsyncConnection
    processor: JournalOutboxEventProcessor
    calendar_id: str
    starts: list[datetime]
    weekly: Weekly

    async def rows(self) -> list[Row]:
        return await routine(self.conn, self.weekly)

    async def surviving_weeks(self) -> set[int]:
        return {
            week
            for week, journal_id in enumerate(self.weekly.journals)
            if await journal_exists(self.conn, journal_id)
        }

    async def cancel(self, *weeks: int) -> None:
        for week in weeks:
            await self.processor.process_event(
                sync_event(
                    "journal_event.cancelled",
                    calendar_id=self.calendar_id,
                    external_event_id=f"{MASTER_ID}_week{week}",
                    existing_journal_id=self.weekly.journals[week],
                    recurring_event_id=MASTER_ID,
                )
            )

    async def restore(self, week: int) -> None:
        await self.processor.process_event(
            sync_event(
                "journal_event.updated",
                calendar_id=self.calendar_id,
                external_event_id=f"{MASTER_ID}_week{week}",
                title="Pilates",
                start=self.starts[week],
                etag='"etag-restored"',
                existing_journal_id=self.weekly.journals[week],
                recurring_event_id=MASTER_ID,
                series_recurring_event_id=MASTER_ID,
            )
        )

    async def create(
        self,
        start: datetime,
        *,
        recurring_event_id: str = MASTER_ID,
        series_recurring_event_id: str = MASTER_ID,
    ) -> None:
        """Sync a new instance, which becomes the next week number if it is new."""
        await self._add(
            sync_event(
                "journal_event.created",
                calendar_id=self.calendar_id,
                external_event_id=f"{recurring_event_id}_{start:%Y%m%d}",
                title="Pilates",
                start=start,
                recurring_event_id=recurring_event_id,
                series_recurring_event_id=series_recurring_event_id,
            )
        )

    async def adopt(self, week: int) -> dict[str, Any]:
        """The worker's update pairing an old instance with its unrelated new id."""
        start = self.starts[week] + timedelta(minutes=10)
        return await self._add(
            sync_event(
                "journal_event.updated",
                calendar_id=self.calendar_id,
                external_event_id=f"{UNRELATED_ID}_{start:%Y%m%d}",
                title="Pilates",
                start=start,
                etag='"etag-new"',
                existing_journal_id=self.weekly.journals[week],
                recurring_event_id=UNRELATED_ID,
                series_recurring_event_id=UNRELATED_ID,
                split_adopted_from=MASTER_ID,
            )
        )

    async def merge_away_the_event_adopted_in(self, week: int) -> None:
        """Alias the new instance to another journal, so its update is skipped."""
        adopting = self.starts[week] + timedelta(minutes=10)
        merged = merged_alias_key("google", f"{UNRELATED_ID}_{adopting:%Y%m%d}")
        assert merged is not None
        await self.conn.execute(
            text(
                """
                INSERT INTO journal_merged_aliases
                    (journal_id, user_id, integration_source, external_id,
                     calendar_id)
                VALUES (:journal_id, :user_id, :source, :external_id, :calendar_id)
                """
            ),
            {
                "journal_id": self.weekly.journals[0],
                "calendar_id": self.calendar_id,
                "user_id": USER_ID,
                "source": merged.integration_source,
                "external_id": merged.external_id,
            },
        )

    async def _add(self, event: Any) -> dict[str, Any]:
        result: dict[str, Any] = await self.processor.process_event(event)
        if result["journal_id"] not in self.weekly.journals:
            self.weekly.journals.append(result["journal_id"])
        return result


async def _sync_routine(conn: AsyncConnection, *, due_week: int) -> SyncedRoutine:
    """Four weekly events synced from a calendar, the task due in one of them."""
    calendar_id = await create_calendar(conn)
    processor = build_processor(conn)
    first = datetime.now(UTC).replace(hour=9, minute=0, second=0, microsecond=0)
    starts = [first + timedelta(weeks=week) for week in range(1, 5)]
    journals: list[int] = []
    for week, start in enumerate(starts):
        created = await processor.process_event(
            sync_event(
                "journal_event.created",
                calendar_id=calendar_id,
                external_event_id=f"{MASTER_ID}_week{week}",
                title="Pilates",
                start=start,
                recurring_event_id=MASTER_ID,
                series_recurring_event_id=MASTER_ID,
            )
        )
        journals.append(created["journal_id"])
    [series] = await SqlJournalSeriesRepository(conn).find_all(USER_ID)
    assert series.id is not None
    list_id = await seed_task_list_id(conn, user_id=USER_ID)
    task_id = await create_list_task(
        conn,
        task_list_id=list_id,
        due_journal_id=journals[due_week],
        recurrence=SeriesRecurrence(series_id=series.id),
        user_id=USER_ID,
    )
    return SyncedRoutine(
        conn,
        processor,
        calendar_id,
        starts,
        Weekly(list_id, series.id, journals, task_id),
    )


async def _waiting_beside_a_new_version(
    conn: AsyncConnection, *, new_version_has_task: bool
) -> SyncedRoutine:
    """The task waits on the last week; the new version's one event is after it."""
    synced = await _sync_routine(conn, due_week=3)
    await synced.create(
        synced.starts[3] + timedelta(weeks=1),
        recurring_event_id=UNRELATED_ID,
        series_recurring_event_id=UNRELATED_ID,
    )
    if new_version_has_task:
        [new_series_id] = [
            series.id
            for series in await SqlJournalSeriesRepository(conn).find_all(USER_ID)
            if series.id is not None and series.id != synced.weekly.series_id
        ]
        await create_list_task(
            conn,
            task_list_id=synced.weekly.list_id,
            due_journal_id=synced.weekly.journals[4],
            recurrence=SeriesRecurrence(series_id=new_series_id),
            user_id=USER_ID,
        )
    await synced.cancel(3)
    return synced


async def _series_row_locker(conn: AsyncConnection, series_id: UUID) -> str:
    """The transaction, or savepoint, that last locked the series' row."""
    found = await conn.execute(
        text("SELECT xmax::text FROM journal_series WHERE id = :id"), {"id": series_id}
    )
    return str(found.scalar_one())


@pytest_asyncio.fixture
async def synced(async_connection: AsyncConnection) -> SyncedRoutine:
    """The task is due in the first of the four weeks."""
    return await _sync_routine(async_connection, due_week=0)


@pytest_asyncio.fixture
async def synced_second(async_connection: AsyncConnection) -> SyncedRoutine:
    """The task is due in the second of the four weeks."""
    return await _sync_routine(async_connection, due_week=1)


class TestOneEventIsCancelled:
    async def test_its_task_moves_on_to_the_next_week(
        self, synced: SyncedRoutine
    ) -> None:
        await synced.cancel(0)

        assert await synced.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 1, True)]
        events = await task_events(synced.conn)
        assert len(events) == 2
        for event in events:
            assert event.payload["source"] == Provenance.GOOGLE_CALENDAR.value
            assert event.payload["changed_by"] == "google"

    async def test_restoring_it_reopens_the_task(self, synced: SyncedRoutine) -> None:
        await synced.cancel(0)
        await synced.restore(0)

        assert await synced.rows() == [Row(OPEN, 0, False), Row(OPEN, 1, True)]

    async def test_a_redelivery_leaves_a_reopened_task_open(
        self, synced: SyncedRoutine
    ) -> None:
        await synced.cancel(0)
        await synced.conn.execute(
            text(
                "UPDATE tasks SET status = 'not_done', closed_at = NULL WHERE id = :id"
            ),
            {"id": synced.weekly.task_id},
        )
        reopened = await synced.rows()

        await synced.cancel(0)

        assert await synced.rows() == reopened
        assert reopened[0] == Row(OPEN, 0, True)

    async def test_one_still_live_in_another_calendar_keeps_its_task(
        self, synced: SyncedRoutine
    ) -> None:
        await synced.conn.execute(
            text(
                """
                INSERT INTO journal_external_event_links
                    (journal_id, calendar_id, external_event_id,
                     sync_capability, sync_status)
                VALUES (:journal_id, :calendar_id, 'other-event',
                        'bidirectional', 'synced')
                """
            ),
            {
                "journal_id": synced.weekly.journals[0],
                "calendar_id": await create_calendar(
                    synced.conn, name="Another calendar"
                ),
            },
        )

        await synced.cancel(0)

        assert await synced.rows() == [Row(OPEN, 0, True)]


class TestTheRecurrenceEnds:
    async def test_deleting_it_leaves_the_task_cancelled_on_its_journal(
        self, synced: SyncedRoutine
    ) -> None:
        await synced.processor.process_event(series_cancelled_event(synced.calendar_id))

        assert await synced.rows() == [Row(CANCELLED, 0, True)]
        assert await synced.surviving_weeks() == {0}

    @pytest.mark.parametrize("order", [(1, 2, 3), (3, 2, 1), (2, 3, 1), (1, 3, 2)])
    async def test_shortening_it_leaves_nothing_open_and_no_extra_journal(
        self, synced_second: SyncedRoutine, order: tuple[int, ...]
    ) -> None:
        await synced_second.cancel(*order)

        assert set(await synced_second.rows()) == {Row(CANCELLED, 1, True)}
        assert await synced_second.surviving_weeks() == {0, 1}

    async def test_an_event_added_later_takes_the_routine_up_again(
        self, synced: SyncedRoutine
    ) -> None:
        await synced.processor.process_event(series_cancelled_event(synced.calendar_id))

        await synced.create(synced.starts[3] + timedelta(weeks=1))

        assert await synced.rows() == [Row(CANCELLED, 0, True), Row(OPEN, 4, True)]


class TestTheRecurrenceSplits:
    """The routine carries on in the new version, with one open recurring task."""

    async def test_paired_in_one_sync_the_task_stays_on_its_journal(
        self, synced_second: SyncedRoutine
    ) -> None:
        for week in (1, 2, 3):
            await synced_second.adopt(week)

        assert await synced_second.rows() == [Row(OPEN, 1, True)]

    async def test_on_the_same_day_in_a_later_sync_the_task_reopens(
        self, synced_second: SyncedRoutine
    ) -> None:
        await synced_second.cancel(1, 2, 3)

        await synced_second.create(
            synced_second.starts[1] + timedelta(minutes=10),
            recurring_event_id=UNRELATED_ID,
            series_recurring_event_id=UNRELATED_ID,
        )

        rows = await synced_second.rows()
        assert [row for row in rows if row.status is OPEN] == [Row(OPEN, 1, True)]
        assert [row.recurs for row in rows].count(True) == 1

    @pytest.mark.parametrize("cancel_first", [True, False])
    async def test_moved_to_another_day_the_task_carries_on_there(
        self, synced_second: SyncedRoutine, cancel_first: bool
    ) -> None:
        if cancel_first:
            await synced_second.cancel(1, 2, 3)
        for start in synced_second.starts[1:]:
            await synced_second.create(
                start + timedelta(days=1), recurring_event_id=SPLIT_ID
            )
        if not cancel_first:
            await synced_second.cancel(1, 2, 3)

        rows = await synced_second.rows()
        assert rows == [Row(CANCELLED, 1, True), Row(OPEN, 4, True)]

    async def test_into_a_series_already_started_the_task_reopens(
        self, synced_second: SyncedRoutine
    ) -> None:
        await synced_second.create(
            synced_second.starts[3] + timedelta(weeks=1),
            recurring_event_id=UNRELATED_ID,
            series_recurring_event_id=UNRELATED_ID,
        )
        await synced_second.cancel(1, 2, 3)

        await synced_second.adopt(1)

        rows = await synced_second.rows()
        assert [row for row in rows if row.status is OPEN] == [Row(OPEN, 1, True)]
        assert [row.recurs for row in rows].count(True) == 1

    @pytest.mark.parametrize("new_version_has_task", [False, True])
    async def test_a_fold_gives_a_waiting_task_the_new_versions_next_event(
        self, async_connection: AsyncConnection, new_version_has_task: bool
    ) -> None:
        """The adopted journal was live throughout, so only the fold helps it."""
        synced = await _waiting_beside_a_new_version(
            async_connection, new_version_has_task=new_version_has_task
        )

        await synced.adopt(1)

        assert await synced.rows() == [Row(CANCELLED, 3, True), Row(OPEN, 4, True)]

    @pytest.mark.parametrize("new_version_has_task", [False, True])
    async def test_an_adoption_skipped_as_merged_still_settles_what_it_folded(
        self, async_connection: AsyncConnection, new_version_has_task: bool
    ) -> None:
        synced = await _waiting_beside_a_new_version(
            async_connection, new_version_has_task=new_version_has_task
        )
        await synced.merge_away_the_event_adopted_in(1)

        adoption = await synced.adopt(1)

        assert adoption["reason"] == "merged_alias"
        assert await synced.rows() == [Row(CANCELLED, 3, True), Row(OPEN, 4, True)]

    async def test_a_fold_settles_its_series_when_the_adopted_journal_has_left_it(
        self, async_connection: AsyncConnection
    ) -> None:
        synced = await _waiting_beside_a_new_version(
            async_connection, new_version_has_task=False
        )
        await SqlJournalSeriesRepository(async_connection).remove_member(
            synced.weekly.series_id, synced.weekly.journals[1]
        )
        await synced.merge_away_the_event_adopted_in(1)

        await synced.adopt(1)

        assert await synced.rows() == [Row(CANCELLED, 3, True), Row(OPEN, 4, True)]

    async def test_a_fold_locks_no_other_series_the_adopted_journal_is_in(
        self, async_connection: AsyncConnection
    ) -> None:
        """One taken after the fold's own pair could deadlock with a merge."""
        synced = await _waiting_beside_a_new_version(
            async_connection, new_version_has_task=False
        )
        other = await seed_series(async_connection, user_id=USER_ID)
        await SqlJournalSeriesRepository(async_connection).add_member(
            other, synced.weekly.journals[1]
        )
        before = await _series_row_locker(async_connection, other)

        async with async_connection.begin_nested():
            await synced.adopt(1)

        assert await _series_row_locker(async_connection, other) == before

    @pytest.mark.parametrize("new_version_has_task", [False, True])
    async def test_an_adoption_with_an_unchanged_etag_still_settles_what_it_folded(
        self, async_connection: AsyncConnection, new_version_has_task: bool
    ) -> None:
        """The journal's link already names the new event, at the same version."""
        synced = await _waiting_beside_a_new_version(
            async_connection, new_version_has_task=new_version_has_task
        )
        adopting = synced.starts[1] + timedelta(minutes=10)
        await async_connection.execute(
            text(
                """
                UPDATE journal_external_event_links
                SET external_event_id = :external_id, external_version = '"etag-new"'
                WHERE journal_id = :journal_id
                """
            ),
            {
                "external_id": f"{UNRELATED_ID}_{adopting:%Y%m%d}",
                "journal_id": synced.weekly.journals[1],
            },
        )

        adoption = await synced.adopt(1)

        assert adoption["reason"] == "etag_unchanged"
        assert await synced.rows() == [Row(CANCELLED, 3, True), Row(OPEN, 4, True)]

    async def test_with_the_adopted_journal_deleted_it_recurs_in_the_new_one(
        self, synced: SyncedRoutine
    ) -> None:
        await synced.cancel(0, 1, 2, 3)
        assert await synced.surviving_weeks() == {0}

        await synced.adopt(1)

        rows = await synced.rows()
        assert [row for row in rows if row.status is OPEN] == [Row(OPEN, 4, True)]


async def test_an_event_cancelled_while_sync_waits_to_restore_it_reopens_its_task(
    async_engine: AsyncEngine,
) -> None:
    async with committed_weekly(async_engine) as (owner, weekly):
        event_id = weekly.journals[0]
        async with async_engine.begin() as setup:
            calendar_id = await create_calendar(setup, user_id=owner)
            await set_event_state(setup, event_id, EventState.CONFIRMED, user_id=owner)

        async def cancel(conn: AsyncConnection) -> None:
            watch = await task_event_cancellation_on(
                conn, OutboxEventPublisher(conn)
            ).watch(
                [event_id],
                user_id=owner,
                transaction=conn,
                source=Provenance.UI,
                changed_by="ui",
            )
            await set_event_state(conn, event_id, EventState.CANCELLED, user_id=owner)
            await watch.settle()

        async def sync(conn: AsyncConnection, *, etag: str = '"etag-2"') -> None:
            async with unit_of_work(conn):
                await build_processor(conn).process_event(
                    sync_event(
                        "journal_event.updated",
                        user_id=owner,
                        calendar_id=calendar_id,
                        external_event_id="weekly-review",
                        start=WEEKS[0],
                        etag=etag,
                        existing_journal_id=event_id,
                    )
                )

        try:
            async with async_engine.connect() as linking:
                await sync(linking, etag='"etag-1"')
            await overlap(async_engine, cancel, sync)

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [
                    Row(OPEN, 0, False),
                    Row(OPEN, 1, True),
                ]
        finally:
            async with async_engine.begin() as cleanup:
                await cleanup.execute(
                    text("DELETE FROM calendars WHERE user_id = :owner"),
                    {"owner": owner},
                )


async def test_an_event_restored_in_one_calendar_while_cancelled_in_another_stays_live(
    async_engine: AsyncEngine,
) -> None:
    async with committed_weekly(async_engine) as (owner, weekly):
        event_id = weekly.journals[0]
        async with async_engine.begin() as setup:
            await set_event_state(setup, event_id, EventState.CONFIRMED, user_id=owner)
            work, personal = [
                await create_calendar(setup, name=name, user_id=owner)
                for name in ("Work", "Personal")
            ]

        def syncing(
            event_type: str, calendar_id: str, etag: str
        ) -> Callable[[AsyncConnection], Coroutine[Any, Any, None]]:
            async def sync(conn: AsyncConnection) -> None:
                async with unit_of_work(conn):
                    await build_processor(conn).process_event(
                        sync_event(
                            event_type,
                            user_id=owner,
                            calendar_id=calendar_id,
                            external_event_id=f"event-in-{calendar_id}",
                            start=WEEKS[0],
                            etag=etag,
                            existing_journal_id=event_id,
                        )
                    )

            return sync

        try:
            for before in (
                syncing("journal_event.updated", work, '"etag-1"'),
                syncing("journal_event.updated", personal, '"etag-1"'),
                syncing("journal_event.cancelled", personal, '"etag-2"'),
            ):
                async with async_engine.connect() as conn:
                    await before(conn)

            await overlap(
                async_engine,
                syncing("journal_event.updated", personal, '"etag-3"'),
                syncing("journal_event.cancelled", work, '"etag-2"'),
            )

            async with async_engine.connect() as check:
                assert await routine(check, weekly) == [Row(OPEN, 0, True)]
                assert (
                    await check.scalar(
                        text(
                            "SELECT event_state FROM journal_calendar_info "
                            "WHERE journal_id = :id"
                        ),
                        {"id": event_id},
                    )
                    == EventState.CONFIRMED.value
                )
        finally:
            async with async_engine.begin() as cleanup:
                await cleanup.execute(
                    text("DELETE FROM calendars WHERE user_id = :owner"),
                    {"owner": owner},
                )
