"""MCP ``get_daily_summary`` inherits the freshness rule from the service.

The specification says the staleness refresh is a property of the summary, not
of the surface asking for it, so the tool has no logic of its own to test —
what is tested is that it *has* none: the request goes through the mounted MCP
app, the real container, the real ``DailySummaryService`` and the real
repository, with only the Gemini call replaced by a counting stub. A stale
today-summary comes back regenerated and a fresh one comes back cached, exactly
as the REST endpoint would answer.

The clock the DI-built checkers read is pinned so "today" is a fixed date and
the seeded rows are stale or fresh by construction rather than by luck.

The same stubbed call also captures the prompt, which is how the last two
classes show today's briefing — reached through the tool — follows the Tasks
card's rules for list tasks, and a past day tells the list tasks due on it.
"""

import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from core_shared.models.contacts.entities import SummaryStatus
from core_shared.models.journals.daily_summary import JournalDailySummary
from core_shared.models.tasks import TaskStatus
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.daily_summary_repository import (
    SqlJournalDailySummaryRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.services import (
    daily_summary_eligibility,
    daily_summary_freshness,
    daily_summary_service,
)
from app.core.journal.services.daily_summary_service import DailySummaryService
from app.infrastructure.di.journal import DAILY_SUMMARY_STUB_TEXT
from tests.integration.mcp.http_helpers import (
    call_mcp_tool,
)
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    create_journal,
    create_list_task,
    seed_task_list,
)

USER_ID = "test-user-123"  # the id ``test_user`` authenticates as
# 07:00 UTC on 3 September; the test user has no saved timezone, so UTC.
NOW = datetime(2026, 9, 3, 7, 0, tzinfo=UTC)
TODAY = date(2026, 9, 3)
LAST_NIGHT = datetime(2026, 9, 2, 22, 0, tzinfo=UTC)
EARLY_TODAY = datetime(2026, 9, 3, 0, 30, tzinfo=UTC)
OLD_TEXT = "Written last night."
NEW_TEXT = "Written this morning."


@pytest.fixture
def pinned_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fix the instant the DI-built pipeline reads as *now*.

    The service reads the clock once and imposes that instant on the checkers,
    so pinning it there is what decides the day; the checkers' own defaults are
    pinned too, for any path that calls them without one.
    """
    monkeypatch.setattr(daily_summary_service, "_utc_now", lambda: NOW)
    monkeypatch.setattr(daily_summary_freshness, "_utc_now", lambda: NOW)
    monkeypatch.setattr(daily_summary_eligibility, "_utc_now", lambda: NOW)


@pytest.fixture
def gemini_configured(test_settings) -> None:
    """Without a key the service answers ``None`` before it reads the cache."""
    test_settings.gemini_api_key = "test-key"


@pytest.fixture
async def gemini_stub() -> AsyncIterator[AsyncMock]:
    stub = AsyncMock(return_value=json.dumps({"summary_text": NEW_TEXT}))
    with patch.object(DailySummaryService, "_call_gemini", stub):
        yield stub


async def seed_todays_summary(
    connection: AsyncConnection, generated_at: datetime
) -> None:
    await SqlJournalDailySummaryRepository(connection).upsert(
        JournalDailySummary(
            user_id=USER_ID,
            summary_date=TODAY,
            summary_text=OLD_TEXT,
            journal_count=2,
            status=SummaryStatus.GENERATED,
            generated_at=generated_at,
        )
    )


async def call_get_daily_summary(client: Any, day: date = TODAY) -> dict[str, Any]:
    """A day's summary, unwrapped from the tool's ``{"data": ...}`` envelope."""
    payload = await call_mcp_tool(
        client, "get_daily_summary", {"summary_date": day.isoformat()}
    )
    summary: dict[str, Any] = payload["data"]
    return summary


@pytest.mark.integration
@pytest.mark.usefixtures("pinned_clock", "gemini_configured")
class TestGetDailySummaryInheritsFreshness:
    @pytest.mark.asyncio
    async def test_a_stale_today_summary_is_regenerated(
        self,
        authenticated_lifespan_client,
        clean_database: AsyncConnection,
        gemini_stub: AsyncMock,
    ) -> None:
        await seed_todays_summary(clean_database, LAST_NIGHT)

        async with authenticated_lifespan_client() as client:
            payload = await call_get_daily_summary(client)

        assert "error" not in payload
        assert payload["status"] == "generated"
        assert payload["summary_text"] == NEW_TEXT
        gemini_stub.assert_awaited_once()
        persisted = await SqlJournalDailySummaryRepository(
            clean_database
        ).find_by_user_and_date(USER_ID, TODAY)
        assert persisted is not None
        assert persisted.summary_text == NEW_TEXT

    @pytest.mark.asyncio
    async def test_a_fresh_today_summary_is_served_from_cache(
        self,
        authenticated_lifespan_client,
        clean_database: AsyncConnection,
        gemini_stub: AsyncMock,
    ) -> None:
        await seed_todays_summary(clean_database, EARLY_TODAY)

        async with authenticated_lifespan_client() as client:
            payload = await call_get_daily_summary(client)

        assert "error" not in payload
        assert payload["status"] == "generated"
        assert payload["summary_text"] == OLD_TEXT
        gemini_stub.assert_not_awaited()


@pytest.fixture
def daily_summary_stub(test_settings) -> None:
    """The e2e stack's model: no key, only the settings-driven stub.

    Nothing is patched here, so these tests also prove the flag reaches the
    service through the container MCP resolves it from.
    """
    test_settings.gemini_api_key = ""
    test_settings.enable_test_daily_summary_stub = True


@pytest.mark.integration
@pytest.mark.usefixtures("pinned_clock", "daily_summary_stub")
class TestGetDailySummaryInheritsEligibilityAndInvalidation:
    """Today is always eligible, and an invalidated today regenerates on read."""

    @pytest.mark.asyncio
    async def test_a_quiet_today_is_generated_not_disabled(
        self,
        authenticated_lifespan_client,
        clean_database: AsyncConnection,
    ) -> None:
        async with authenticated_lifespan_client() as client:
            payload = await call_get_daily_summary(client)

        assert "error" not in payload
        assert payload["status"] == "generated"
        assert payload["summary_text"] == DAILY_SUMMARY_STUB_TEXT
        assert payload["journal_count"] == 0

    @pytest.mark.asyncio
    async def test_an_invalidated_today_is_regenerated_on_read(
        self,
        authenticated_lifespan_client,
        clean_database: AsyncConnection,
    ) -> None:
        await seed_todays_summary(clean_database, EARLY_TODAY)
        await SqlJournalDailySummaryRepository(clean_database).invalidate_for_date(
            USER_ID, TODAY
        )

        async with authenticated_lifespan_client() as client:
            payload = await call_get_daily_summary(client)

        assert "error" not in payload
        assert payload["status"] == "generated"
        assert payload["summary_text"] == DAILY_SUMMARY_STUB_TEXT


@pytest.mark.integration
@pytest.mark.usefixtures("pinned_clock", "gemini_configured")
class TestTodaysBriefingCarriesListTasks:
    """The prompt behind ``get_daily_summary`` names the card's list tasks."""

    @pytest.mark.asyncio
    async def test_dated_and_overdue_list_tasks_reach_the_prompt(
        self,
        authenticated_lifespan_client,
        clean_database: AsyncConnection,
        gemini_stub: AsyncMock,
    ) -> None:
        """A due date, an overdue chore, and a trip's leftover, each by its list.

        The trip ran 30 Aug to 1 Sep, so its task is overdue and still due in a
        journal — the line that names both a list and a journal.
        """
        chores = await seed_task_list(clean_database, "Chores")
        assert chores.id is not None
        trip = await create_journal(
            SqlJournalRepository(clean_database),
            title="Coast walk",
            start=datetime(2026, 8, 30, 9, 0, tzinfo=UTC),
            end=datetime(2026, 9, 1, 17, 0, tzinfo=UTC),
        )
        await create_list_task(
            clean_database,
            task_list_id=chores.id,
            position=0,
            due_date=TODAY + timedelta(days=2),
            text="buy the milk",
        )
        await create_list_task(
            clean_database,
            task_list_id=chores.id,
            position=1,
            due_date=TODAY - timedelta(days=1),
            text="put the bins out",
        )
        await create_list_task(
            clean_database,
            task_list_id=chores.id,
            position=2,
            due_journal_id=trip,
            text="return the hire car",
        )
        theirs = await seed_task_list(clean_database, "Theirs", user_id=OTHER_USER_ID)
        assert theirs.id is not None
        await create_list_task(
            clean_database,
            task_list_id=theirs.id,
            due_date=TODAY,
            text="someone else's errand",
            user_id=OTHER_USER_ID,
        )

        async with authenticated_lifespan_client() as client:
            payload = await call_get_daily_summary(client)

        assert payload["status"] == "generated"
        gemini_stub.assert_awaited_once()
        assert gemini_stub.await_args is not None
        prompt = gemini_stub.await_args.args[0]
        assert 'Due 05 Sep (in 2 days): buy the milk (on list "Chores")' in prompt
        assert (
            'Due 02 Sep (yesterday), now overdue: put the bins out (on list "Chores")'
            in prompt
        )
        assert (
            "Due 30 Aug (4 days ago), now overdue: return the hire car "
            '(on list "Chores") (in "Coast walk")'
        ) in prompt
        assert "someone else's errand" not in prompt

    @pytest.mark.asyncio
    async def test_a_list_kept_for_this_weeks_trip_reaches_the_prompt(
        self,
        authenticated_lifespan_client,
        clean_database: AsyncConnection,
        gemini_stub: AsyncMock,
    ) -> None:
        """One line for its undated tasks, in the list's own order."""
        trip = await create_journal(
            SqlJournalRepository(clean_database),
            title="Hut trip",
            start=datetime(2026, 9, 7, 9, 0, tzinfo=UTC),
        )
        packing = await seed_task_list(
            clean_database, "Packing", associated_journal_id=trip
        )
        assert packing.id is not None
        for position, item in ((1, "tent"), (0, "passport")):
            await create_list_task(
                clean_database, task_list_id=packing.id, position=position, text=item
            )

        async with authenticated_lifespan_client() as client:
            await call_get_daily_summary(client)

        assert gemini_stub.await_args is not None
        assert (
            '- List "Packing" for "Hut trip" (07 Sep, in 4 days), 2 open tasks with '
            "no date of their own: passport; tent"
        ) in gemini_stub.await_args.args[0]


@pytest.mark.integration
@pytest.mark.usefixtures("pinned_clock", "gemini_configured")
class TestAPastDayCarriesListTasks:
    """The prompt behind a past day's ``get_daily_summary`` tells its list tasks."""

    @pytest.mark.asyncio
    async def test_a_list_task_due_that_day_reaches_the_prompt_with_its_outcome(
        self,
        authenticated_lifespan_client,
        clean_database: AsyncConnection,
        gemini_stub: AsyncMock,
    ) -> None:
        """Yesterday's chores by date: one done, one now overdue; not another user's.

        Two journals make the past day eligible for a summary at all.
        """
        yesterday = TODAY - timedelta(days=1)
        journals = SqlJournalRepository(clean_database)
        for hour, title in ((9, "Morning walk"), (18, "Dinner")):
            await create_journal(
                journals,
                title=title,
                start=datetime.combine(yesterday, time(hour), tzinfo=UTC),
            )
        chores = await seed_task_list(clean_database, "Chores")
        assert chores.id is not None
        await create_list_task(
            clean_database,
            task_list_id=chores.id,
            position=0,
            due_date=yesterday,
            text="put the bins out",
            status=TaskStatus.DONE,
        )
        await create_list_task(
            clean_database,
            task_list_id=chores.id,
            position=1,
            due_date=yesterday,
            text="water the plants",
        )
        theirs = await seed_task_list(clean_database, "Theirs", user_id=OTHER_USER_ID)
        assert theirs.id is not None
        await create_list_task(
            clean_database,
            task_list_id=theirs.id,
            due_date=yesterday,
            text="someone else's errand",
            user_id=OTHER_USER_ID,
        )

        async with authenticated_lifespan_client() as client:
            payload = await call_get_daily_summary(client, yesterday)

        assert payload["status"] == "generated"
        gemini_stub.assert_awaited_once()
        assert gemini_stub.await_args is not None
        prompt = gemini_stub.await_args.args[0]
        assert "## Tasks Due On This Day" in prompt
        assert '- put the bins out (on list "Chores") — done' in prompt
        assert (
            '- water the plants (on list "Chores") — still not done; now overdue'
            in prompt
        )
        assert "someone else's errand" not in prompt
