"""Unit tests for JournalSeriesService."""

import uuid
from datetime import UTC, datetime
from typing import cast
from unittest.mock import AsyncMock, Mock, call
from zoneinfo import ZoneInfo

import pytest
from core_shared.models.history import Provenance
from core_shared.models.journals import (
    EventDateRange,
    Journal,
    JournalNotFoundError,
    JournalSeriesNotFoundError,
    JournalValidationError,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.models.journal_series import JournalSeries, ListedSeries
from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.journal.services.journal_series_service import JournalSeriesService
from app.core.tasks.services.task_event_cancellation_service import (
    TaskEventCancellationService,
)
from app.core.tasks.services.task_series_recurrence_service import (
    TaskSeriesRecurrenceService,
)

USER_ID = "user-1"
OTHER_USER_ID = "user-2"

# @transactional treats a non-AsyncConnection as "no transaction management";
# the cast keeps unit tests honest about the service signature without a DB.
NO_TRANSACTION = cast(AsyncConnection, None)


def _series_uuid(series: JournalSeries) -> uuid.UUID:
    assert series.id is not None
    return series.id


def _make_series(**overrides: object) -> JournalSeries:
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "user_id": USER_ID,
        "name": "Physio appointments",
    }
    defaults.update(overrides)
    return JournalSeries(**defaults)  # type: ignore[arg-type]


def _make_journal(journal_id: int = 1, user_id: str = USER_ID) -> Journal:
    return Journal(
        id=journal_id,
        user_id=user_id,
        title="Physio session",
        content="",
        event_date_range=EventDateRange(
            start=datetime(2026, 7, 20, 9, 0, tzinfo=UTC),
            end=datetime(2026, 7, 20, 10, 0, tzinfo=UTC),
        ),
    )


@pytest.fixture
def series_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def journal_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def user_settings_repo() -> AsyncMock:
    repo = AsyncMock()
    repo.get_timezone.return_value = "Australia/Sydney"
    return repo


@pytest.fixture
def task_series_recurrence() -> AsyncMock:
    return AsyncMock(spec=TaskSeriesRecurrenceService)


@pytest.fixture
def task_event_cancellation() -> AsyncMock:
    return AsyncMock(spec=TaskEventCancellationService)


@pytest.fixture
def service(
    series_repo: AsyncMock,
    journal_repo: AsyncMock,
    user_settings_repo: AsyncMock,
    task_series_recurrence: AsyncMock,
    task_event_cancellation: AsyncMock,
) -> JournalSeriesService:
    return JournalSeriesService(
        series_repo=series_repo,
        journal_repo=journal_repo,
        date_resolver=JournalDateResolver(user_settings_repo=user_settings_repo),
        task_series_recurrence=task_series_recurrence,
        task_event_cancellation=task_event_cancellation,
    )


class TestJournalSeriesEntity:
    def test_rejects_empty_name(self) -> None:
        with pytest.raises(ValueError, match="name"):
            JournalSeries(user_id=USER_ID, name="   ")

    def test_rejects_name_over_500_chars(self) -> None:
        with pytest.raises(ValueError, match="500"):
            JournalSeries(user_id=USER_ID, name="x" * 501)

    def test_auto_created_when_recurring_event_id_present(self) -> None:
        manual = _make_series()
        synced = _make_series(calendar_id=uuid.uuid4(), recurring_event_id="master123")
        assert manual.auto_created is False
        assert synced.auto_created is True


class TestListSeries:
    async def test_marks_each_series_active_or_not_in_the_repository_order(
        self, service: JournalSeriesService, series_repo: AsyncMock
    ) -> None:
        over, running = _make_series(name="Over"), _make_series(name="Running")
        series_repo.find_all.return_value = [over, running]
        series_repo.find_active_ids.return_value = {_series_uuid(running)}

        listed = await service.list_series(USER_ID)

        assert listed == [
            ListedSeries(series=over, is_active=False),
            ListedSeries(series=running, is_active=True),
        ]

    async def test_activity_is_judged_from_the_users_local_midnight(
        self, service: JournalSeriesService, series_repo: AsyncMock
    ) -> None:
        series_repo.find_all.return_value = []
        late_on_the_17th_in_utc = datetime(2026, 8, 17, 20, 0, tzinfo=UTC)

        await service.list_series(USER_ID, now=late_on_the_17th_in_utc)

        series_repo.find_active_ids.assert_awaited_once_with(
            USER_ID,
            today_start=datetime(2026, 8, 18, tzinfo=ZoneInfo("Australia/Sydney")),
        )


class TestCreateSeries:
    async def test_create_series_persists_via_repository(
        self, service: JournalSeriesService, series_repo: AsyncMock
    ) -> None:
        series = _make_series(id=None)
        saved = _make_series()
        series_repo.save.return_value = saved

        result = await service.create_series(series, transaction=NO_TRANSACTION)

        series_repo.save.assert_awaited_once_with(series)
        assert result is saved


class TestUpdateSeries:
    async def test_update_series_renames(
        self, service: JournalSeriesService, series_repo: AsyncMock
    ) -> None:
        existing = _make_series()
        series_repo.find_by_id.return_value = existing
        series_repo.save.side_effect = lambda s: s

        result = await service.update_series(
            series_id=_series_uuid(existing),
            user_id=USER_ID,
            name="Renamed",
            description="new description",
            transaction=NO_TRANSACTION,
        )

        series_repo.find_by_id.assert_awaited_once_with(existing.id, USER_ID)
        assert result.name == "Renamed"
        assert result.description == "new description"

    async def test_update_series_unknown_raises_not_found(
        self, service: JournalSeriesService, series_repo: AsyncMock
    ) -> None:
        series_repo.find_by_id.return_value = None
        series_id = uuid.uuid4()

        with pytest.raises(JournalSeriesNotFoundError):
            await service.update_series(
                series_id=series_id,
                user_id=USER_ID,
                name="Renamed",
                description=None,
                transaction=NO_TRANSACTION,
            )


class TestDeleteSeries:
    async def test_its_tasks_stop_recurring_between_the_lock_and_the_delete(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
        journal_repo: AsyncMock,
        task_series_recurrence: AsyncMock,
    ) -> None:
        series_id = uuid.uuid4()
        series_repo.lock_series.return_value = {series_id}
        calls = Mock()
        calls.attach_mock(series_repo.lock_series, "lock")
        calls.attach_mock(task_series_recurrence.stop_recurring, "stop_recurring")
        calls.attach_mock(series_repo.delete, "delete")

        await service.delete_series(
            series_id,
            USER_ID,
            transaction=NO_TRANSACTION,
            source=Provenance.MCP,
            changed_by="mcp",
        )

        assert calls.mock_calls == [
            call.lock([series_id], USER_ID),
            call.stop_recurring(
                series_id=series_id,
                transaction=NO_TRANSACTION,
                source=Provenance.MCP,
                changed_by="mcp",
            ),
            call.delete(series_id, USER_ID),
        ]
        journal_repo.delete.assert_not_called()

    async def test_an_unknown_series_writes_nothing(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
        task_series_recurrence: AsyncMock,
    ) -> None:
        series_repo.lock_series.return_value = set()

        with pytest.raises(JournalSeriesNotFoundError):
            await service.delete_series(
                uuid.uuid4(), USER_ID, transaction=NO_TRANSACTION
            )

        task_series_recurrence.stop_recurring.assert_not_called()
        series_repo.delete.assert_not_called()


class TestAddJournalToSeries:
    async def test_adds_member_when_series_and_journal_exist(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
        journal_repo: AsyncMock,
    ) -> None:
        series = _make_series()
        series_repo.find_by_id.return_value = series
        journal_repo.find_by_id.return_value = _make_journal(journal_id=42)

        await service.add_journal_to_series(
            series_id=_series_uuid(series),
            journal_id=42,
            user_id=USER_ID,
            transaction=NO_TRANSACTION,
        )

        series_repo.add_member.assert_awaited_once_with(series.id, 42)

    @pytest.mark.parametrize("is_new_member", [True, False])
    async def test_settles_waiting_tasks_only_for_a_new_member(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
        journal_repo: AsyncMock,
        task_event_cancellation: AsyncMock,
        is_new_member: bool,
    ) -> None:
        series = _make_series()
        series_repo.find_by_id.return_value = series
        series_repo.add_member.return_value = is_new_member
        journal_repo.find_by_id.return_value = _make_journal(journal_id=42)

        await service.add_journal_to_series(
            series_id=_series_uuid(series),
            journal_id=42,
            user_id=USER_ID,
            transaction=NO_TRANSACTION,
        )

        assert task_event_cancellation.settle.await_count == int(is_new_member)

    async def test_unknown_series_raises_not_found(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
        journal_repo: AsyncMock,
    ) -> None:
        series_repo.find_by_id.return_value = None
        journal_repo.find_by_id.return_value = _make_journal(journal_id=42)

        with pytest.raises(JournalSeriesNotFoundError):
            await service.add_journal_to_series(
                series_id=uuid.uuid4(),
                journal_id=42,
                user_id=USER_ID,
                transaction=NO_TRANSACTION,
            )
        series_repo.add_member.assert_not_called()

    async def test_unknown_journal_raises_not_found(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
        journal_repo: AsyncMock,
    ) -> None:
        series = _make_series()
        series_repo.find_by_id.return_value = series
        journal_repo.find_by_id.return_value = None

        with pytest.raises(JournalNotFoundError):
            await service.add_journal_to_series(
                series_id=_series_uuid(series),
                journal_id=42,
                user_id=USER_ID,
                transaction=NO_TRANSACTION,
            )
        series_repo.add_member.assert_not_called()

    async def test_journal_of_other_user_raises_not_found(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
        journal_repo: AsyncMock,
    ) -> None:
        series = _make_series()
        series_repo.find_by_id.return_value = series
        journal_repo.find_by_id.return_value = _make_journal(
            journal_id=42, user_id=OTHER_USER_ID
        )

        with pytest.raises(JournalNotFoundError):
            await service.add_journal_to_series(
                series_id=_series_uuid(series),
                journal_id=42,
                user_id=USER_ID,
                transaction=NO_TRANSACTION,
            )
        series_repo.add_member.assert_not_called()


class TestRemoveJournalFromSeries:
    async def test_remove_is_idempotent(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
    ) -> None:
        series = _make_series()
        series_repo.find_by_id.return_value = series

        # Repository remove_member is a no-op when the membership doesn't
        # exist; the service must not raise either time.
        await service.remove_journal_from_series(
            series_id=_series_uuid(series),
            journal_id=42,
            user_id=USER_ID,
            transaction=NO_TRANSACTION,
        )
        await service.remove_journal_from_series(
            series_id=_series_uuid(series),
            journal_id=42,
            user_id=USER_ID,
            transaction=NO_TRANSACTION,
        )

        assert series_repo.remove_member.await_count == 2

    async def test_unknown_series_raises_not_found(
        self,
        service: JournalSeriesService,
        series_repo: AsyncMock,
    ) -> None:
        series_repo.find_by_id.return_value = None

        with pytest.raises(JournalSeriesNotFoundError):
            await service.remove_journal_from_series(
                series_id=uuid.uuid4(),
                journal_id=42,
                user_id=USER_ID,
                transaction=NO_TRANSACTION,
            )


class TestUpdateSeriesValidation:
    """PR-review hardening: renames re-run entity validation."""

    async def test_update_series_rejects_blank_name(
        self, service: JournalSeriesService, series_repo: AsyncMock
    ) -> None:
        existing = _make_series()
        series_repo.find_by_id.return_value = existing

        with pytest.raises(JournalValidationError):
            await service.update_series(
                series_id=_series_uuid(existing),
                user_id=USER_ID,
                name="   ",
                description=None,
                transaction=NO_TRANSACTION,
            )
        series_repo.save.assert_not_called()

    async def test_update_series_rejects_name_over_500_chars(
        self, service: JournalSeriesService, series_repo: AsyncMock
    ) -> None:
        existing = _make_series()
        series_repo.find_by_id.return_value = existing

        with pytest.raises(JournalValidationError):
            await service.update_series(
                series_id=_series_uuid(existing),
                user_id=USER_ID,
                name="x" * 501,
                description=None,
                transaction=NO_TRANSACTION,
            )
        series_repo.save.assert_not_called()
