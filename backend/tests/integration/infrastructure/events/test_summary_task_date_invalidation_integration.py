"""Task and important-date changes marking a daily summary stale, end to end.

The other half of ITER18-005 Phase 7's inputs, driven the way a real write
drives them:

    TaskService.update_task()
        -> OutboxEventPublisher (outbox_events row, same txn)
        -> OutboxRelay.relay_batch()        (-> pms:domain-events stream)
        -> SummaryInvalidationConsumer      (-> journal_daily_summaries PENDING)

Two of the phase's criteria are only assertable here, against real rows and a
real generator: **four ticks in a row cost one regeneration**, and a retarget
invalidates *both* the day that lost the task and the day that gained it.
"""

import json
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from core_shared.models.contacts.entities import SummaryStatus
from core_shared.models.contacts.important_date_types import (
    DatePrecision,
    ImportantDateType,
)
from core_shared.models.history import Provenance
from core_shared.models.journals.daily_summary import JournalDailySummary
from core_shared.models.tasks import Task, TaskIcon, TaskStatus
from core_shared.stream_client import StreamClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.daily_summary_repository import (
    SqlJournalDailySummaryRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.services.daily_summary_models import DailySummaryInput
from app.core.journal.services.daily_summary_service import DailySummaryService
from app.core.journal.services.journal_date_resolver import today_in
from app.core.journal.services.journal_merge_service import journal_merge_service_on
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.settings.timezone_utils import resolve_timezone
from app.core.tasks.services.task_list_patch import TaskListPatch
from app.core.tasks.services.task_service import TaskService
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.events.summary_invalidation_consumer import (
    SummaryInvalidationConsumer,
)
from tests.integration.contact_seeding import seed_contact
from tests.integration.infrastructure.events.consumer_harness import (
    BATCH_SIZE,
    patched_consumer_engine,
    relay_outbox,
)
from tests.integration.tasks.task_seeding import (
    create_journal,
    create_list_task,
    seed_task_list,
    seed_task_list_id,
    service_on,
)
from tests.journal_service_factory import build_journal_service
from tests.task_list_service_factory import build_task_list_service

USER_ID = "user-task-invalidation"
OTHER_USER_ID = "user-task-invalidation-other"
GROUP_NAME = "summary-invalidation"
CONSUMER_MODULE = "app.infrastructure.events.summary_invalidation_consumer"

GENERATED_AT = datetime(2026, 4, 26, 7, 0, tzinfo=UTC)


def _today() -> date:
    """The user's today, resolved the way every read in this phase resolves it.

    Anchored on the real clock rather than a fixed date because the *window* is
    what these tests exercise, and a task due "in three days" has to be three
    days from whatever today actually is when the suite runs.
    """
    return today_in(resolve_timezone(None))


@pytest.fixture
def summary_repo(async_connection: AsyncConnection) -> SqlJournalDailySummaryRepository:
    return SqlJournalDailySummaryRepository(async_connection)


@pytest.fixture
def journal_repository(async_connection: AsyncConnection) -> SqlJournalRepository:
    return SqlJournalRepository(async_connection)


@pytest.fixture
def task_service(async_connection: AsyncConnection) -> TaskService:
    return service_on(async_connection, SqlUserSettingsRepository(async_connection))


@pytest.fixture
def generation_counter() -> AsyncMock:
    """An input assembler that counts how often a summary was generated.

    It is awaited once per generation and never otherwise, so its call count is
    the number of AI calls the scenario paid for — which is the quantity the
    phase's laziness criterion is about.
    """
    assembler = AsyncMock()
    assembler.assemble.return_value = DailySummaryInput(
        user_id=USER_ID,
        summary_date=_today(),
        journals=[],
        journal_count=2,
        event_count=1,
        contact_names=["Alice"],
        mood_values=[7, 8],
    )
    return assembler


@pytest.fixture
def summary_service(
    async_connection: AsyncConnection, generation_counter: AsyncMock
) -> DailySummaryService:
    eligibility = MagicMock()
    eligibility.is_eligible.return_value = True
    prompt_builder = MagicMock()
    prompt_builder.build.return_value = "prompt"
    return DailySummaryService(
        input_assembler=generation_counter,
        eligibility_checker=eligibility,
        prompt_builder=prompt_builder,
        summary_repo=SqlJournalDailySummaryRepository(async_connection),
        gemini_api_key="test-key",
        gemini_model="gemini-2.5-pro",
        _gemini_response_override=json.dumps({"summary_text": "A productive day."}),
    )


def _created_id(task: Task) -> int:
    """The id a freshly created task must have.

    ``Task.id`` is optional on the model because an unsaved task has none;
    everything the service returns has been persisted, so the assertion is a
    statement about this test's setup rather than a defensive check.
    """
    assert task.id is not None
    return task.id


async def _seed_generated_summary(
    repo: SqlJournalDailySummaryRepository, day: date, user_id: str = USER_ID
) -> None:
    await repo.upsert(
        JournalDailySummary(
            user_id=user_id,
            summary_date=day,
            summary_text="The prose the user is looking at.",
            journal_count=2,
            status=SummaryStatus.GENERATED,
            generated_at=GENERATED_AT,
        )
    )


async def _relay_and_invalidate(
    stream_client: StreamClient,
    stream_name: str,
    async_connection: AsyncConnection,
    consumer_name: str = "test-task-invalidation",
) -> None:
    await relay_outbox(stream_client, stream_name, async_connection)

    consumer = SummaryInvalidationConsumer(
        stream_client=stream_client,
        stream_name=stream_name,
        consumer_name=consumer_name,
        block_ms=100,
        batch_size=BATCH_SIZE,
    )
    await stream_client.ensure_consumer_group(stream_name, GROUP_NAME)

    with patched_consumer_engine(CONSUMER_MODULE, async_connection):
        await consumer._process_batch()


async def _status_on(
    repo: SqlJournalDailySummaryRepository, day: date, user_id: str = USER_ID
) -> SummaryStatus | None:
    row = await repo.find_by_user_and_date(user_id, day)
    return row.status if row else None


@pytest.mark.integration
class TestTickingTasksOff:
    """The phase's laziness criterion, counted rather than argued."""

    @pytest.mark.asyncio
    async def test_four_ticks_in_a_row_cost_one_regeneration(
        self,
        task_service: TaskService,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        summary_service: DailySummaryService,
        generation_counter: AsyncMock,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Four status changes, one `PENDING` row, one generation on the read.

        Not four. The invalidation writes a marker and stops; the cost is paid
        once, by whoever next opens the day.
        """
        today = _today()
        await _seed_generated_summary(summary_repo, today)

        due_journal_id = await create_journal(
            journal_repository, days_offset=3, user_id=USER_ID
        )
        creating_journal_id = await create_journal(
            journal_repository, days_offset=0, user_id=USER_ID
        )
        task_ids = [
            _created_id(
                await task_service.create_task(
                    user_id=USER_ID,
                    creating_journal_id=creating_journal_id,
                    due_journal_id=due_journal_id,
                    text=f"commitment {index}",
                    transaction=async_connection,
                )
            )
            for index in range(4)
        ]
        for task_id in task_ids:
            await task_service.update_task(
                user_id=USER_ID,
                task_id=task_id,
                transaction=async_connection,
                status=TaskStatus.DONE,
            )

        await _relay_and_invalidate(stream_client, test_stream_name, async_connection)

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING
        generation_counter.assemble.assert_not_awaited()

        result = await summary_service.get_or_generate(USER_ID, today, async_connection)

        assert result is not None
        assert result.status == SummaryStatus.GENERATED
        assert generation_counter.assemble.await_count == 1

    @pytest.mark.asyncio
    async def test_ticking_off_an_overdue_list_chore_marks_its_day_and_today_stale(
        self,
        task_service: TaskService,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Today's briefing and the summary of the day it was due both name it.

        Left fresh, the briefing would call the chore outstanding all day, and
        the day it was due would go on reporting it undone. The day between
        names it on neither, so it is left alone.
        """
        today = _today()
        due_day = today - timedelta(days=2)
        day_between = today - timedelta(days=1)
        list_id = await seed_task_list_id(async_connection, user_id=USER_ID)
        task_id = await create_list_task(
            async_connection,
            task_list_id=list_id,
            due_date=due_day,
            text="put the bins out",
            user_id=USER_ID,
        )
        for day in (due_day, day_between, today):
            await _seed_generated_summary(summary_repo, day)

        await task_service.update_task(
            user_id=USER_ID,
            task_id=task_id,
            transaction=async_connection,
            status=TaskStatus.DONE,
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-list-tick"
        )

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING
        assert await _status_on(summary_repo, due_day) == SummaryStatus.PENDING
        assert await _status_on(summary_repo, day_between) == SummaryStatus.GENERATED

    @pytest.mark.asyncio
    async def test_an_explicit_regeneration_still_forces_one(
        self,
        summary_repo: SqlJournalDailySummaryRepository,
        summary_service: DailySummaryService,
        generation_counter: AsyncMock,
        async_connection: AsyncConnection,
    ) -> None:
        """The laziness is for *input* changes; a user asking still gets one.

        Nothing has been invalidated here — the row is `GENERATED` and fresh —
        and the regeneration happens anyway, which is what makes the Regenerate
        control mean something.
        """
        today = _today()
        await _seed_generated_summary(summary_repo, today)

        result = await summary_service.regenerate(USER_ID, today, async_connection)

        assert result is not None
        assert result.summary_text == "A productive day."
        assert generation_counter.assemble.await_count == 1


@pytest.mark.integration
class TestRetargetingATask:
    """The criterion in its own words: both the day that lost it and the one that gained it."""

    @pytest.mark.asyncio
    async def test_the_day_that_lost_it_and_the_day_that_gained_it(
        self,
        task_service: TaskService,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Both are the same day here — today — and that is not a weaker test.

        A task can only be retargeted to a *future* journal, and today's prompt
        is where the whole week ahead is rendered, so both journals resolve to
        today's summary. What the test pins is that the retarget is answered at
        all: before this phase a task moving between two future days changed the
        week's list with nothing marking it stale.
        """
        today = _today()
        await _seed_generated_summary(summary_repo, today)

        creating_journal_id = await create_journal(
            journal_repository, days_offset=0, user_id=USER_ID
        )
        first_due = await create_journal(
            journal_repository, days_offset=2, user_id=USER_ID
        )
        second_due = await create_journal(
            journal_repository, days_offset=5, user_id=USER_ID
        )
        task = await task_service.create_task(
            user_id=USER_ID,
            creating_journal_id=creating_journal_id,
            due_journal_id=first_due,
            text="book the venue",
            transaction=async_connection,
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "drain-create"
        )
        await _seed_generated_summary(summary_repo, today)

        await task_service.retarget_due_journal(
            user_id=USER_ID,
            task_id=_created_id(task),
            due_journal_id=second_due,
            transaction=async_connection,
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-retarget"
        )

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING

    @pytest.mark.asyncio
    async def test_a_list_tasks_due_journal_change_marks_its_days_stale(
        self,
        task_service: TaskService,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """The plain edit's ``TaskUpdated`` carries the pair a retarget carries."""
        today = _today()
        first_due = await create_journal(
            journal_repository, days_offset=2, user_id=USER_ID
        )
        second_due = await create_journal(
            journal_repository, days_offset=5, user_id=USER_ID
        )
        list_id = await seed_task_list_id(async_connection, user_id=USER_ID)
        task_id = await create_list_task(
            async_connection,
            task_list_id=list_id,
            due_journal_id=first_due,
            user_id=USER_ID,
        )
        await _seed_generated_summary(summary_repo, today)

        await task_service.update_task(
            user_id=USER_ID,
            task_id=task_id,
            due_journal_id=second_due,
            transaction=async_connection,
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-list-change"
        )

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING

    @pytest.mark.asyncio
    async def test_a_task_due_beyond_the_week_leaves_today_alone(
        self,
        task_service: TaskService,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """No prompt names it, so a regeneration would produce the same prose."""
        today = _today()
        await _seed_generated_summary(summary_repo, today)

        creating_journal_id = await create_journal(
            journal_repository, days_offset=0, user_id=USER_ID
        )
        far_off = await create_journal(
            journal_repository, days_offset=30, user_id=USER_ID
        )
        await task_service.create_task(
            user_id=USER_ID,
            creating_journal_id=creating_journal_id,
            due_journal_id=far_off,
            text="renew the passport",
            transaction=async_connection,
        )
        await _relay_and_invalidate(stream_client, test_stream_name, async_connection)

        assert await _status_on(summary_repo, today) == SummaryStatus.GENERATED


@pytest.mark.integration
class TestADueJournalChanging:
    """Today's briefing names the journal a task is due in."""

    @pytest.mark.asyncio
    async def test_renaming_a_journal_a_list_task_is_due_in_marks_today_stale(
        self,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """The journal is days ahead; the briefing naming it is today's."""
        today = _today()
        due = await create_journal(
            journal_repository, title="Coast walk", days_offset=3, user_id=USER_ID
        )
        list_id = await seed_task_list_id(async_connection, user_id=USER_ID)
        await create_list_task(
            async_connection, task_list_id=list_id, due_journal_id=due, user_id=USER_ID
        )
        await _seed_generated_summary(summary_repo, today)

        journal = await journal_repository.find_by_id(due)
        assert journal is not None
        journal.title = "Coastal walk"
        await build_journal_service(async_connection).update_journal(
            journal, async_connection, changed_by="ui", source=Provenance.UI
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-rename"
        )

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING

    @pytest.mark.asyncio
    async def test_deleting_a_journal_a_list_task_is_due_in_marks_today_stale(
        self,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """The task goes undated and leaves the briefing that named it."""
        today = _today()
        due = await create_journal(
            journal_repository, title="Coast walk", days_offset=1, user_id=USER_ID
        )
        list_id = await seed_task_list_id(async_connection, user_id=USER_ID)
        await create_list_task(
            async_connection, task_list_id=list_id, due_journal_id=due, user_id=USER_ID
        )
        await _seed_generated_summary(summary_repo, today)

        await build_journal_service(async_connection).delete_journal(
            due, async_connection, changed_by="ui", source=Provenance.UI
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-delete"
        )

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING

    @pytest.mark.asyncio
    async def test_merging_its_journal_into_a_distant_one_marks_today_stale(
        self,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """The merge deletes the journal that had put the task on the briefing."""
        absorbed = await create_journal(
            journal_repository, title="Permit", days_offset=3, user_id=USER_ID
        )
        survivor = await create_journal(
            journal_repository, title="Permits", days_offset=30, user_id=USER_ID
        )
        distant = await journal_repository.find_by_id(survivor)
        assert distant is not None
        await create_list_task(
            async_connection,
            task_list_id=await seed_task_list_id(async_connection, user_id=USER_ID),
            due_journal_id=absorbed,
            user_id=USER_ID,
        )
        await _seed_generated_summary(summary_repo, _today())

        await journal_merge_service_on(
            async_connection, OutboxEventPublisher(async_connection)
        ).merge_journals(
            survivor,
            absorbed,
            async_connection,
            overrides={"event_date_range": distant.event_date_range},
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-merge-due"
        )

        assert await _status_on(summary_repo, _today()) == SummaryStatus.PENDING


@pytest.mark.integration
class TestAListTaskLeavingTheBriefing:
    """The days a list task **left** go stale too, not only the ones it joined."""

    @pytest.mark.asyncio
    async def test_re_dating_an_overdue_chore_marks_the_day_it_left_and_today(
        self,
        task_service: TaskService,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Moved to next month: neither the day it was due nor today names it now."""
        today = _today()
        due_day = today - timedelta(days=2)
        day_between = today - timedelta(days=1)
        list_id = await seed_task_list_id(async_connection, user_id=USER_ID)
        task_id = await create_list_task(
            async_connection,
            task_list_id=list_id,
            due_date=due_day,
            text="put the bins out",
            user_id=USER_ID,
        )
        for day in (due_day, day_between, today):
            await _seed_generated_summary(summary_repo, day)

        await task_service.update_task(
            user_id=USER_ID,
            task_id=task_id,
            transaction=async_connection,
            due_date=today + timedelta(days=30),
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-re-date"
        )

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING
        assert await _status_on(summary_repo, due_day) == SummaryStatus.PENDING
        assert await _status_on(summary_repo, day_between) == SummaryStatus.GENERATED

    @pytest.mark.asyncio
    async def test_removing_a_task_overdue_in_an_ended_journal_marks_today(
        self,
        task_service: TaskService,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Journal-only again, it has lapsed, so today's briefing drops it."""
        today = _today()
        creating = await create_journal(
            journal_repository, days_offset=-10, user_id=USER_ID
        )
        ended = await create_journal(
            journal_repository, days_offset=-3, user_id=USER_ID
        )
        list_id = await seed_task_list_id(async_connection, user_id=USER_ID)
        task_id = await create_list_task(
            async_connection,
            task_list_id=list_id,
            creating_journal_id=creating,
            due_journal_id=ended,
            text="return the hire car",
            user_id=USER_ID,
        )
        await _seed_generated_summary(summary_repo, today)

        await task_service.remove_from_list(
            user_id=USER_ID, task_id=task_id, transaction=async_connection
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-leave-list"
        )

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING


@pytest.mark.integration
class TestAListChanging:
    """An archived list's tasks are on no summary; unarchiving brings them back."""

    async def _overdue_chore_on_a_list(
        self, async_connection: AsyncConnection, due_day: date
    ) -> int:
        list_id = await seed_task_list_id(async_connection, user_id=USER_ID)
        await create_list_task(
            async_connection,
            task_list_id=list_id,
            due_date=due_day,
            text="put the bins out",
            user_id=USER_ID,
        )
        return list_id

    @pytest.mark.asyncio
    async def test_archiving_and_unarchiving_mark_the_chores_day_and_today(
        self,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Each marks the day it was due and today's briefing; not the day between."""
        today = _today()
        due_day = today - timedelta(days=2)
        day_between = today - timedelta(days=1)
        list_id = await self._overdue_chore_on_a_list(async_connection, due_day)
        list_service = build_task_list_service(async_connection)

        for change in (
            list_service.archive_task_list,
            list_service.unarchive_task_list,
        ):
            for day in (due_day, day_between, today):
                await _seed_generated_summary(summary_repo, day)

            await change(
                user_id=USER_ID, task_list_id=list_id, transaction=async_connection
            )
            await _relay_and_invalidate(
                stream_client, test_stream_name, async_connection, "test-archive"
            )

            assert await _status_on(summary_repo, today) == SummaryStatus.PENDING
            assert await _status_on(summary_repo, due_day) == SummaryStatus.PENDING
            assert (
                await _status_on(summary_repo, day_between) == SummaryStatus.GENERATED
            )

    @pytest.mark.asyncio
    async def test_changing_only_the_icon_leaves_today_fresh(
        self,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """No summary shows a list's icon."""
        today = _today()
        list_id = await self._overdue_chore_on_a_list(
            async_connection, today - timedelta(days=2)
        )
        await _seed_generated_summary(summary_repo, today)

        await build_task_list_service(async_connection).update_task_list(
            user_id=USER_ID,
            task_list_id=list_id,
            patch=TaskListPatch(icon=TaskIcon.TENT),
            transaction=async_connection,
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-icon"
        )

        assert await _status_on(summary_repo, today) == SummaryStatus.GENERATED


@pytest.mark.integration
class TestAListSurfacedByItsJournal:
    """A packing list for a trip this week is on today's briefing, undated."""

    @pytest.fixture
    async def trip(self, journal_repository: SqlJournalRepository) -> int:
        return await create_journal(
            journal_repository, title="Hut trip", days_offset=3, user_id=USER_ID
        )

    @pytest.fixture
    async def packing(self, async_connection: AsyncConnection, trip: int) -> int:
        """The trip's list, holding one undated task."""
        task_list = await seed_task_list(
            async_connection, "Packing", user_id=USER_ID, associated_journal_id=trip
        )
        assert task_list.id is not None
        await create_list_task(
            async_connection, task_list_id=task_list.id, user_id=USER_ID
        )
        return task_list.id

    @pytest.mark.asyncio
    async def test_associating_and_unlinking_mark_only_the_owners_today(
        self,
        trip: int,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Yesterday's summary and another user's today stay as they are."""
        today = _today()
        yesterday = today - timedelta(days=1)
        list_id = await seed_task_list_id(async_connection, user_id=USER_ID)
        await create_list_task(async_connection, task_list_id=list_id, user_id=USER_ID)
        await _seed_generated_summary(summary_repo, yesterday)
        await _seed_generated_summary(summary_repo, today, OTHER_USER_ID)

        for association in (trip, None):
            await _seed_generated_summary(summary_repo, today)

            await build_task_list_service(async_connection).update_task_list(
                user_id=USER_ID,
                task_list_id=list_id,
                patch=TaskListPatch(associated_journal_id=association),
                transaction=async_connection,
            )
            await _relay_and_invalidate(
                stream_client, test_stream_name, async_connection, "test-association"
            )

            assert await _status_on(summary_repo, today) == SummaryStatus.PENDING

        assert await _status_on(summary_repo, yesterday) == SummaryStatus.GENERATED
        assert (
            await _status_on(summary_repo, today, OTHER_USER_ID)
            == SummaryStatus.GENERATED
        )

    @pytest.mark.asyncio
    async def test_ticking_off_an_undated_task_marks_today(
        self,
        packing: int,
        task_service: TaskService,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        task_id = await create_list_task(
            async_connection, task_list_id=packing, position=1, user_id=USER_ID
        )
        await _seed_generated_summary(summary_repo, _today())

        await task_service.update_task(
            user_id=USER_ID,
            task_id=task_id,
            status=TaskStatus.DONE,
            transaction=async_connection,
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-tick"
        )

        assert await _status_on(summary_repo, _today()) == SummaryStatus.PENDING

    @pytest.mark.asyncio
    async def test_archiving_and_unarchiving_mark_today(
        self,
        packing: int,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        list_service = build_task_list_service(async_connection)

        for change in (
            list_service.archive_task_list,
            list_service.unarchive_task_list,
        ):
            await _seed_generated_summary(summary_repo, _today())

            await change(
                user_id=USER_ID, task_list_id=packing, transaction=async_connection
            )
            await _relay_and_invalidate(
                stream_client, test_stream_name, async_connection, "test-archive-list"
            )

            assert await _status_on(summary_repo, _today()) == SummaryStatus.PENDING

    @pytest.mark.usefixtures("packing")
    @pytest.mark.asyncio
    async def test_renaming_the_journal_marks_today(
        self,
        trip: int,
        journal_repository: SqlJournalRepository,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """The line names the journal the list is for."""
        await _seed_generated_summary(summary_repo, _today())
        journal = await journal_repository.find_by_id(trip)
        assert journal is not None
        journal.title = "Hut trip with Sam"

        await build_journal_service(async_connection).update_journal(
            journal, async_connection, changed_by="ui", source=Provenance.UI
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-rename-trip"
        )

        assert await _status_on(summary_repo, _today()) == SummaryStatus.PENDING

    @pytest.mark.usefixtures("packing")
    @pytest.mark.asyncio
    async def test_deleting_the_journal_marks_today(
        self,
        trip: int,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """The list survives, unassociated, and leaves the briefing."""
        await _seed_generated_summary(summary_repo, _today())

        await build_journal_service(async_connection).delete_journal(
            trip, async_connection, changed_by="ui", source=Provenance.UI
        )
        await _relay_and_invalidate(
            stream_client, test_stream_name, async_connection, "test-delete-trip"
        )

        assert await _status_on(summary_repo, _today()) == SummaryStatus.PENDING


@pytest.mark.integration
class TestAnImportantDateChanging:
    """The current day, and no other."""

    async def _seed_contact_with_date(
        self, async_connection: AsyncConnection, *, days_ahead: int
    ) -> tuple[int, int]:
        occurrence = _today() + timedelta(days=days_ahead)
        # The summaries are the user's, so the contact is too: the event names
        # its owner, and it is that owner's day that goes stale.
        contact_id = await seed_contact(
            async_connection, user_id=USER_ID, first_name="Ada", last_name="Lovelace"
        )
        date_id = (
            await async_connection.execute(
                text(
                    "INSERT INTO contact_important_dates "
                    "(contact_id, date_type, precision, year, month, day) "
                    "VALUES (:contact_id, :date_type, :precision, :year, "
                    ":month, :day) RETURNING id"
                ),
                {
                    "contact_id": contact_id,
                    "date_type": ImportantDateType.BIRTHDAY.value,
                    "precision": DatePrecision.FULL.value,
                    "year": 1990,
                    "month": occurrence.month,
                    "day": occurrence.day,
                },
            )
        ).scalar_one()
        return int(contact_id), int(date_id)

    async def _publish(
        self,
        async_connection: AsyncConnection,
        *,
        contact_id: int,
        date_id: int,
    ) -> None:
        """Publish the event the app's own save path publishes for a date."""
        from app.core.contacts.models.events import ImportantDateAdded
        from app.infrastructure.events.outbox_event_publisher import (
            OutboxEventPublisher,
        )

        await OutboxEventPublisher(async_connection).publish(
            ImportantDateAdded(
                contact_id,
                date_id,
                ImportantDateType.BIRTHDAY.value,
                transaction=async_connection,
                user_id=USER_ID,
            )
        )

    @pytest.mark.asyncio
    async def test_a_date_in_the_week_marks_today_and_no_past_day(
        self,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Upcoming dates are current-day material; a past day never showed them."""
        today = _today()
        yesterday = today - timedelta(days=1)
        await _seed_generated_summary(summary_repo, today)
        await _seed_generated_summary(summary_repo, yesterday)

        contact_id, date_id = await self._seed_contact_with_date(
            async_connection, days_ahead=2
        )
        await self._publish(async_connection, contact_id=contact_id, date_id=date_id)
        await _relay_and_invalidate(stream_client, test_stream_name, async_connection)

        assert await _status_on(summary_repo, today) == SummaryStatus.PENDING
        assert await _status_on(summary_repo, yesterday) == SummaryStatus.GENERATED

    @pytest.mark.asyncio
    async def test_a_date_outside_the_week_marks_nothing(
        self,
        summary_repo: SqlJournalDailySummaryRepository,
        async_connection: AsyncConnection,
        stream_client: StreamClient,
        test_stream_name: str,
    ) -> None:
        """Saving a contact re-adds every date, so this is the common case.

        Without the window test, editing a phone number would cost an AI call
        for a birthday six months away.
        """
        today = _today()
        await _seed_generated_summary(summary_repo, today)

        contact_id, date_id = await self._seed_contact_with_date(
            async_connection, days_ahead=90
        )
        await self._publish(async_connection, contact_id=contact_id, date_id=date_id)
        await _relay_and_invalidate(stream_client, test_stream_name, async_connection)

        assert await _status_on(summary_repo, today) == SummaryStatus.GENERATED
