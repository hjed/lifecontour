"""Unit tests for sync_calendar_events ARQ task."""

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from core_shared.testing import make_arq_ctx, make_mock_redis

# We need to import after setting up env vars (conftest handles this)

pytestmark = pytest.mark.usefixtures("without_sync_job_rows")


@pytest.fixture(autouse=True)
def _no_merged_aliases():
    """No event here was absorbed by a journal merge.

    The alias lookup would otherwise read the scripted session's next result
    as an alias. It is covered against a real database in
    ``tests/integration/test_merged_alias_sync_integration.py``.
    """
    repo = AsyncMock()
    repo.find_alias.return_value = None
    with patch("worker.MergedAliasRepository", return_value=repo) as repo_class:
        yield repo_class


@pytest.fixture(autouse=True)
def _no_rekeyed_instances():
    """No recurrence here re-issued its instance ids.

    The loader reads links from the database, and would otherwise consume the
    scripted session's results. It is covered against a real database in
    ``tests/integration/test_recurring_series_sync_integration.py``; tests of
    the loop's handling of a plan set this mock's ``return_value``.
    """
    from rekeyed_recurrence import RekeyedPlan

    with patch(
        "rekeyed_recurrence.find_rekeyed_instances",
        AsyncMock(return_value=RekeyedPlan()),
    ) as finder:
        yield finder


def _make_google_event(
    *,
    event_id: str = "google-event-1",
    summary: str = "Team Meeting",
    description: str = "Weekly sync",
    etag: str = '"etag-abc"',
    status: str = "confirmed",
    start_dt: str = "2026-03-20T10:00:00Z",
    end_dt: str = "2026-03-20T11:00:00Z",
    recurring_event_id: str | None = None,
    ical_uid: str | None = None,
    original_start_dt: str | None = None,
) -> dict[str, Any]:
    """Build a raw Google Calendar event response dict."""
    event: dict[str, Any] = {
        "id": event_id,
        "summary": summary,
        "description": description,
        "etag": etag,
        "status": status,
        "start": {"dateTime": start_dt},
        "end": {"dateTime": end_dt},
    }
    if recurring_event_id is not None:
        event["recurringEventId"] = recurring_event_id
    if ical_uid is not None:
        event["iCalUID"] = ical_uid
    if original_start_dt is not None:
        event["originalStartTime"] = {"dateTime": original_start_dt}
    return event


TEST_CALENDAR_UUID = uuid.UUID("12345678-1234-5678-1234-567812345678")


def _make_calendar_row(
    calendar_id: uuid.UUID = TEST_CALENDAR_UUID,
    google_calendar_id: str = "primary",
    is_synced_to_google: bool = True,
) -> MagicMock:
    """Build a mock calendar row from DB query."""
    row = MagicMock()
    row.calendar_id = calendar_id
    row.google_calendar_id = google_calendar_id
    row.is_synced_to_google = is_synced_to_google
    return row


class TestSyncCalendarEvents:
    """Tests for the sync_calendar_events ARQ task."""

    @pytest.fixture(autouse=True)
    def mock_metrics_collector(self):
        """Mock the metrics_collector with spec to catch API misuse."""
        from core_shared.metrics import MetricsCollector

        with patch("worker.metrics_collector", spec_set=MetricsCollector) as mock_mc:
            yield mock_mc

    @pytest.fixture
    def mock_session(self) -> AsyncMock:
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        return session

    @pytest.fixture
    def mock_session_factory(self, mock_session: AsyncMock) -> MagicMock:
        factory = MagicMock()
        factory.return_value = mock_session
        return factory

    @pytest.fixture
    def mock_ctx(self, mock_session_factory: MagicMock) -> dict[str, Any]:
        return make_arq_ctx(
            session_factory=mock_session_factory, redis=make_mock_redis()
        )

    @pytest.fixture
    def mock_google_client(self) -> MagicMock:
        client = MagicMock()
        client.list_events = AsyncMock()
        return client

    @pytest.mark.asyncio
    async def test_sync_ignores_non_synced_calendars(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """When no calendars have is_synced_to_google=true, no events should be processed."""
        from worker import sync_calendar_events

        # Set up: query returns empty (no synced calendars)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = []
        mock_session.execute.return_value = cal_result

        with patch(
            "worker._create_google_client",
        ) as mock_create:
            mock_create.return_value = MagicMock()
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        assert result.get("events_processed", 0) == 0

    @pytest.mark.asyncio
    async def test_sync_creates_outbox_events_for_new_events(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """New events with no existing link should create journal_event.created outbox events."""
        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)

        # Calendar query
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]

        # Sync token query (none found)
        token_result = MagicMock()
        token_result.scalar.return_value = None

        # Existing link lookup (none found for new event)
        link_result = MagicMock()
        link_result.fetchone.return_value = None

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            MagicMock(),  # sync token update
        ]

        google_events = {
            "items": [_make_google_event()],
            "nextSyncToken": "new-sync-token-123",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        assert result["events_processed"] >= 1
        # Verify outbox event was added to session
        mock_session.add.assert_called_once()

    @pytest.mark.asyncio
    async def test_sync_skips_unchanged_events(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Events with same ETag as stored should not create outbox events."""
        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)

        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]

        token_result = MagicMock()
        token_result.scalar.return_value = None

        # Existing link with same ETag
        existing_link = MagicMock()
        existing_link.external_version = '"etag-abc"'
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 42
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            link_result,
            MagicMock(),  # sync token save
        ]

        google_events = {
            "items": [_make_google_event(etag='"etag-abc"')],
            "nextSyncToken": "new-sync-token",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        # No outbox events should be created for unchanged event
        mock_session.add.assert_not_called()

    @pytest.mark.asyncio
    async def test_sync_updates_unchanged_events_if_new_contacts(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Events with same ETag should STILL be updated if a new contact match is found."""
        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]

        token_result = MagicMock()
        token_result.scalar.return_value = None

        # Existing link with same ETag
        existing_link = MagicMock()
        existing_link.external_version = '"etag-abc"'
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 42
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        # Check result indicating a new contact matched
        check_result = MagicMock()
        check_result.fetchone.return_value = (
            1,
        )  # returning a row means new match found

        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            link_result,
            check_result,
            MagicMock(),  # sync token save
        ]

        google_event_dict = _make_google_event(etag='"etag-abc"')
        google_event_dict["attendees"] = [{"email": "new.contact@example.com"}]
        google_events = {
            "items": [google_event_dict],
            "nextSyncToken": "new-sync-token",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        # Outbox event should be created for the unchanged event because check_result found a new contact
        mock_session.add.assert_called_once()

    @pytest.mark.asyncio
    async def test_sync_saves_calendar_sync_token(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """After successful sync, sync token should be saved to DB."""
        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]
        token_result = MagicMock()
        token_result.scalar.return_value = None

        # No events to process
        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            MagicMock(),  # sync token update
        ]

        google_events = {
            "items": [],
            "nextSyncToken": "saved-sync-token-xyz",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        # Verify the sync token was saved (session.execute called with update statement)
        execute_calls = mock_session.execute.call_args_list
        assert len(execute_calls) >= 3  # calendar query + token query + token save

    @pytest.mark.asyncio
    async def test_sync_falls_back_to_full_on_missing_token(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """When no token exists, should do full sync with time_min."""
        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]
        token_result = MagicMock()
        token_result.scalar.return_value = None  # No sync token

        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            MagicMock(),  # sync token save
        ]

        google_events = {
            "items": [],
            "nextSyncToken": "first-sync-token",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "smart"
            )

        assert result["status"] == "success"
        # list_events should have been called without sync_token (i.e., with time_min)
        call_kwargs = mock_client.list_events.call_args.kwargs
        assert "time_min" in call_kwargs
        assert "sync_token" not in call_kwargs

    @pytest.mark.asyncio
    async def test_sync_paginates_events(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Should follow nextPageToken until exhausted, collecting all events."""
        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]
        token_result = MagicMock()
        token_result.scalar.return_value = None

        # Existing link lookup (none found) — used per event
        link_result = MagicMock()
        link_result.fetchone.return_value = None

        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            link_result,  # link lookup for event on page 1
            link_result,  # link lookup for event on page 2
            MagicMock(),  # sync token save
        ]

        page_1 = {
            "items": [_make_google_event(event_id="event-page1")],
            "nextPageToken": "page2-token",
        }
        page_2 = {
            "items": [_make_google_event(event_id="event-page2")],
            "nextSyncToken": "final-sync-token",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(side_effect=[page_1, page_2])

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        # list_events should have been called twice (two pages)
        assert mock_client.list_events.call_count == 2
        # Two outbox events should be added (one per page)
        assert mock_session.add.call_count == 2

    @pytest.mark.asyncio
    async def test_sync_skips_cancellation_for_past_events(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Cancelled events whose end date is in the past should be skipped, not cancelled.

        Some calendars (e.g. shared/subscribed) don't preserve past events and
        return them as cancelled during incremental sync. Since the event already
        happened, we should not mark the journal as cancelled.
        """
        from datetime import UTC, datetime, timedelta

        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]

        token_result = MagicMock()
        token_result.scalar.return_value = None

        # Existing link for the cancelled event
        existing_link = MagicMock()
        existing_link.external_version = '"etag-old"'
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 42
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        # Journal end date query — event ended 3 days ago (well past the 1-day buffer)
        past_end_date = datetime.now(UTC) - timedelta(days=3)
        journal_end_result = MagicMock()
        journal_end_result.scalar.return_value = past_end_date

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            journal_end_result,  # journal end date lookup
            MagicMock(),  # sync token save
        ]

        # Google returns a cancelled event (minimal — only id + status as per API spec)
        cancelled_event = {
            "id": "google-event-past",
            "status": "cancelled",
            "etag": '"etag-cancelled"',
        }
        google_events = {
            "items": [cancelled_event],
            "nextSyncToken": "new-sync-token",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        # No outbox event should be created — the cancellation was skipped
        mock_session.add.assert_not_called()
        assert result["events_skipped"] >= 1

    @pytest.mark.asyncio
    async def test_sync_cancels_future_events_normally(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Cancelled events whose end date is in the future should still be cancelled."""
        from datetime import UTC, datetime, timedelta

        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]

        token_result = MagicMock()
        token_result.scalar.return_value = None

        # Existing link for the cancelled event
        existing_link = MagicMock()
        existing_link.external_version = '"etag-old"'
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 99
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        # Journal end date query — event ends tomorrow (in the future)
        future_end_date = datetime.now(UTC) + timedelta(days=1)
        journal_end_result = MagicMock()
        journal_end_result.scalar.return_value = future_end_date

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            journal_end_result,  # journal end date lookup
            MagicMock(),  # sync token save
        ]

        cancelled_event = {
            "id": "google-event-future",
            "status": "cancelled",
            "etag": '"etag-cancelled"',
        }
        google_events = {
            "items": [cancelled_event],
            "nextSyncToken": "new-sync-token",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        # Outbox event SHOULD be created — this is a genuine cancellation
        mock_session.add.assert_called_once()
        assert result.get("events_cancelled", 0) >= 1

    @pytest.mark.asyncio
    async def test_sync_does_not_skip_same_day_all_day_cancellation(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Same-day all-day events with midnight-normalised end dates must not be skipped.

        The 1-day buffer ensures that events ending at midnight today (all-day events
        stored as 00:00:00 UTC) are still eligible for genuine cancellation.
        """
        from datetime import UTC, datetime

        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]

        token_result = MagicMock()
        token_result.scalar.return_value = None

        existing_link = MagicMock()
        existing_link.external_version = '"etag-old"'
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 101
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        # End date is midnight today (how all-day events are stored)
        today_midnight = datetime.now(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        journal_end_result = MagicMock()
        journal_end_result.scalar.return_value = today_midnight

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            journal_end_result,  # journal end date lookup
            MagicMock(),  # sync token save
        ]

        cancelled_event = {
            "id": "google-event-same-day",
            "status": "cancelled",
            "etag": '"etag-cancelled"',
        }
        google_events = {
            "items": [cancelled_event],
            "nextSyncToken": "new-sync-token",
        }

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch(
            "worker._create_google_client",
            return_value=mock_client,
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        # Outbox event SHOULD be created — same-day events must not be skipped
        mock_session.add.assert_called_once()
        assert result.get("events_cancelled", 0) >= 1

    @pytest.mark.asyncio
    async def test_sync_invalid_sync_token_clears_token(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """When the API returns 410 Gone for a sync token, it should clear the token and retry."""
        from googleapiclient.errors import HttpError

        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]

        # Setup existing sync token
        token_result = MagicMock()
        token_result.scalar.return_value = "invalid-token"

        mock_session.execute.side_effect = [
            cal_result,  # calendars
            token_result,  # token
            MagicMock(),  # update token
            MagicMock(),  # save new token
        ]

        mock_client = MagicMock()

        # Create mock HttpError
        mock_resp = MagicMock()
        mock_resp.status = 410
        http_error = HttpError(resp=mock_resp, content=b"Sync token is no longer valid")

        # First call raises HttpError, second call succeeds
        google_events = {
            "items": [],
            "nextSyncToken": "new-sync-token",
        }
        mock_client.list_events = AsyncMock(side_effect=[http_error, google_events])

        with patch("worker._create_google_client", return_value=mock_client):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "incremental"
            )

        assert result["status"] == "success"

        # Verify the client was called twice
        assert mock_client.list_events.call_count == 2

        # First call should have the sync_token
        first_call_args = mock_client.list_events.call_args_list[0][1]
        assert first_call_args["sync_token"] == "invalid-token"
        assert first_call_args["single_events"] is True

        # Second call should not have sync_token, but should have time_min
        second_call_args = mock_client.list_events.call_args_list[1][1]
        assert "sync_token" not in second_call_args
        assert "time_min" in second_call_args
        assert second_call_args["single_events"] is True

    @staticmethod
    def _two_calendars_one_unreadable(
        mock_session: AsyncMock, first_error: Exception
    ) -> MagicMock:
        """Script two synced calendars whose first ``events.list`` raises.

        The failing calendar never reaches its link lookup or token save, so
        the session sees: calendars, its token, the healthy calendar's token,
        the healthy event's link lookup, and the healthy token save.
        """
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [
            _make_calendar_row(
                calendar_id=uuid.uuid4(), google_calendar_id="gone@example.com"
            ),
            _make_calendar_row(google_calendar_id="healthy@example.com"),
        ]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        link_result = MagicMock()
        link_result.fetchone.return_value = None
        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            token_result,
            link_result,
            MagicMock(),
        ]

        async def _list_events(**kwargs: Any) -> dict[str, Any]:
            if kwargs["calendar_id"] == "gone@example.com":
                raise first_error
            return {"items": [_make_google_event()], "nextSyncToken": "tok"}

        client = MagicMock()
        client.list_events = AsyncMock(side_effect=_list_events)
        return client

    @pytest.mark.asyncio
    async def test_an_unreadable_calendar_does_not_stop_its_siblings(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """A calendar that 404s is skipped; the healthy one still syncs."""
        from googleapiclient.errors import HttpError

        from worker import sync_calendar_events

        not_found = HttpError(
            resp=MagicMock(status=404, reason="Not Found"),
            content=b'{"error": {"code": 404}}',
        )
        client = self._two_calendars_one_unreadable(mock_session, not_found)

        with patch("worker._create_google_client", return_value=client):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        assert result["errors"] == 1
        assert result["calendars_failed"] == 1
        assert result["events_created"] == 1
        mock_session.add.assert_called_once()
        mock_session.rollback.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_any_calendar_failure_is_isolated_not_only_http_errors(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """A non-HTTP failure in one calendar is skipped the same way."""
        from worker import sync_calendar_events

        client = self._two_calendars_one_unreadable(
            mock_session, RuntimeError("unexpected payload")
        )

        with patch("worker._create_google_client", return_value=client):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        assert result["calendars_failed"] == 1
        assert result["events_created"] == 1

    @pytest.mark.asyncio
    async def test_a_rolled_back_calendar_reports_none_of_its_events(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Events queued before the calendar failed were discarded, so not counted."""
        from worker import sync_calendar_events

        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        link_result = MagicMock()
        link_result.fetchone.return_value = None
        mock_session.execute.side_effect = [cal_result, token_result, link_result]

        client = MagicMock()
        client.list_events = AsyncMock(
            return_value={"items": [_make_google_event()], "nextSyncToken": "tok"}
        )

        with (
            patch("worker._create_google_client", return_value=client),
            patch(
                "worker._save_calendar_sync_token",
                side_effect=RuntimeError("token save failed"),
            ),
        ):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        mock_session.add.assert_called_once()
        assert result["calendars_failed"] == 1
        assert result["errors"] == 1
        assert result["events_created"] == 0
        assert result["events_processed"] == 0

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "account_error_name",
        ["revoked", "tokens_missing", "unauthorised", "refresh_rejected"],
    )
    async def test_an_account_level_failure_still_fails_the_sync(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        account_error_name: str,
    ) -> None:
        """Auth failures are the account's, not one calendar's: they fail the task.

        ``refresh_rejected`` is how a real 401 surfaces: the client's
        credentials carry no refresh token, so the transport's refresh attempt
        raises ``RefreshError`` instead of returning the 401.
        """
        from google.auth.exceptions import RefreshError
        from googleapiclient.errors import HttpError

        from google_auth_service import (
            GoogleAuthTokensNotFoundError,
            TokenRevokedError,
        )
        from worker import sync_calendar_events

        account_errors: dict[str, Exception] = {
            "revoked": TokenRevokedError("revoked"),
            "tokens_missing": GoogleAuthTokensNotFoundError("no tokens"),
            "unauthorised": HttpError(
                resp=MagicMock(status=401, reason="Unauthorized"), content=b"{}"
            ),
            "refresh_rejected": RefreshError("cannot refresh the access token"),
        }
        client = self._two_calendars_one_unreadable(
            mock_session, account_errors[account_error_name]
        )

        with patch("worker._create_google_client", return_value=client):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "error"


class TestSyncRecurringSeries:
    """Recurring-series support: recurring id passthrough, master
    cancellations, and backfill promotion of unchanged events."""

    @pytest.fixture(autouse=True)
    def mock_metrics_collector(self):
        from core_shared.metrics import MetricsCollector

        with patch("worker.metrics_collector", spec_set=MetricsCollector) as mock_mc:
            yield mock_mc

    @pytest.fixture
    def mock_session(self) -> AsyncMock:
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        return session

    @pytest.fixture
    def mock_session_factory(self, mock_session: AsyncMock) -> MagicMock:
        factory = MagicMock()
        factory.return_value = mock_session
        return factory

    @pytest.fixture
    def mock_ctx(self, mock_session_factory: MagicMock) -> dict[str, Any]:
        return make_arq_ctx(
            session_factory=mock_session_factory, redis=make_mock_redis()
        )

    @staticmethod
    async def _run_sync_with_events(
        mock_ctx: dict[str, Any],
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Run sync_calendar_events with the given raw Google items."""
        from worker import sync_calendar_events

        google_events = {"items": items, "nextSyncToken": "new-sync-token"}
        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch("worker._create_google_client", return_value=mock_client):
            return await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

    @pytest.mark.asyncio
    async def test_created_outbox_event_includes_recurring_event_id(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """New recurring instances carry the master id into the outbox payload."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        link_result = MagicMock()
        link_result.fetchone.return_value = None

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            [
                _make_google_event(
                    event_id="master-1_20260320T100000Z",
                    recurring_event_id="master-1",
                )
            ],
        )

        assert result["status"] == "success"
        mock_session.add.assert_called_once()
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.created"
        assert outbox_event.event_data["recurring_event_id"] == "master-1"

    @pytest.mark.asyncio
    async def test_cancelled_instance_outbox_event_includes_recurring_event_id(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Cancelled recurring instances carry the master id for deletion logic."""
        from datetime import UTC, datetime, timedelta

        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None

        existing_link = MagicMock()
        existing_link.external_version = '"etag-old"'
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 42
        existing_link.recurring_event_id = None
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        journal_end_result = MagicMock()
        journal_end_result.scalar.return_value = datetime.now(UTC) + timedelta(days=7)

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            journal_end_result,  # journal end date lookup
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            [
                {
                    "id": "master-1_20260320T100000Z",
                    "status": "cancelled",
                    "etag": '"etag-cancelled"',
                    "recurringEventId": "master-1",
                }
            ],
        )

        assert result["status"] == "success"
        mock_session.add.assert_called_once()
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.cancelled"
        assert outbox_event.event_data["recurring_event_id"] == "master-1"

    @pytest.mark.asyncio
    async def test_split_instance_carries_its_root_as_the_series_key(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """A "this and following" split keeps its own id but shares the root's series."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        link_result = MagicMock()
        link_result.fetchone.return_value = None

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            [
                _make_google_event(
                    event_id="master-1_R20260320T100000_20260321T100000Z",
                    recurring_event_id="master-1_R20260320T100000",
                )
            ],
        )

        assert result["status"] == "success"
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.created"
        assert (
            outbox_event.event_data["recurring_event_id"] == "master-1_R20260320T100000"
        )
        assert outbox_event.event_data["series_recurring_event_id"] == "master-1"

    @pytest.mark.asyncio
    async def test_cancelled_split_instance_carries_its_root_as_the_series_key(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Cancellations carry the same series key as every other sync payload."""
        from datetime import UTC, datetime, timedelta

        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None

        existing_link = MagicMock()
        existing_link.external_version = '"etag-old"'
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 42
        existing_link.recurring_event_id = "master-1_R20260320T100000"
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        journal_end_result = MagicMock()
        journal_end_result.scalar.return_value = datetime.now(UTC) + timedelta(days=7)

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            journal_end_result,  # journal end date lookup
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            [
                {
                    "id": "master-1_R20260320T100000_20260321T100000Z",
                    "status": "cancelled",
                    "etag": '"etag-cancelled"',
                    "recurringEventId": "master-1_R20260320T100000",
                }
            ],
        )

        assert result["status"] == "success"
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.cancelled"
        assert (
            outbox_event.event_data["recurring_event_id"] == "master-1_R20260320T100000"
        )
        assert outbox_event.event_data["series_recurring_event_id"] == "master-1"

    @pytest.mark.asyncio
    async def test_master_cancellation_emits_series_cancelled_event(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """A cancelled master id with linked instances emits one series event."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None

        # No direct link for the master id itself…
        link_result = MagicMock()
        link_result.fetchone.return_value = None
        # …but instances of the series are linked (EXISTS finds a row).
        series_links_result = MagicMock()
        series_links_result.scalar.return_value = 1

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            series_links_result,  # series links EXISTS check
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            [
                {
                    "id": "master-1",
                    "status": "cancelled",
                    "etag": '"etag-cancelled"',
                }
            ],
        )

        assert result["status"] == "success"
        mock_session.add.assert_called_once()
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.series_cancelled"
        assert outbox_event.event_data["recurring_event_id"] == "master-1"
        assert outbox_event.event_data["calendar_id"] == str(TEST_CALENDAR_UUID)

    @pytest.mark.asyncio
    async def test_master_cancellation_without_series_links_is_skipped(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """A cancelled unknown id with no linked instances stays skipped."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        link_result = MagicMock()
        link_result.fetchone.return_value = None
        series_links_result = MagicMock()
        series_links_result.scalar.return_value = None

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            series_links_result,  # series links EXISTS check
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            [
                {
                    "id": "unknown-event",
                    "status": "cancelled",
                    "etag": '"etag-cancelled"',
                }
            ],
        )

        assert result["status"] == "success"
        mock_session.add.assert_not_called()
        assert result["events_skipped"] >= 1

    @pytest.mark.asyncio
    async def test_unchanged_event_with_new_recurring_id_promoted_to_update(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """ETag-unchanged events backfill the recurring id via an UPDATE."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None

        existing_link = MagicMock()
        existing_link.external_version = '"etag-abc"'  # same as the event
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 42
        existing_link.recurring_event_id = None  # not yet backfilled
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            [
                _make_google_event(
                    event_id="master-1_20260320T100000Z",
                    etag='"etag-abc"',
                    recurring_event_id="master-1",
                )
            ],
        )

        assert result["status"] == "success"
        mock_session.add.assert_called_once()
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.updated"
        assert outbox_event.event_data["recurring_event_id"] == "master-1"
        assert outbox_event.event_data["existing_journal_id"] == 42

    @pytest.mark.asyncio
    async def test_unchanged_event_with_stored_recurring_id_stays_skipped(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Already-backfilled unchanged events are not re-synced."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None

        existing_link = MagicMock()
        existing_link.external_version = '"etag-abc"'  # same as the event
        existing_link.sync_capability = "bidirectional"
        existing_link.journal_id = 42
        existing_link.recurring_event_id = "master-1"  # already backfilled
        link_result = MagicMock()
        link_result.fetchone.return_value = existing_link

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            [
                _make_google_event(
                    event_id="master-1_20260320T100000Z",
                    etag='"etag-abc"',
                    recurring_event_id="master-1",
                )
            ],
        )

        assert result["status"] == "success"
        mock_session.add.assert_not_called()
        assert result["events_skipped"] >= 1

    @staticmethod
    def _old_start():  # type: ignore[no-untyped-def]
        """A week out, so the pairing never ages out from under the test."""
        from datetime import UTC, datetime, timedelta

        return (datetime.now(UTC) + timedelta(days=7)).replace(
            hour=1, minute=10, second=0, microsecond=0
        )

    @classmethod
    def _split_batch(cls, **new_event: Any) -> list[dict[str, Any]]:
        """One sync of a "this and following" edit under an unrelated id.

        The cancellation comes first, as Google may send it.
        """
        from datetime import timedelta

        new_start = cls._old_start() + timedelta(minutes=10)
        return [
            {
                "id": "old-1_old",
                "status": "cancelled",
                "etag": '"etag-cancelled"',
                "recurringEventId": "old-1",
            },
            _make_google_event(
                event_id="new-1_new",
                summary="Pilates",
                description="Studio 2",
                start_dt=new_start.isoformat(),
                end_dt=(new_start + timedelta(minutes=80)).isoformat(),
                recurring_event_id="new-1",
                **new_event,
            ),
        ]

    @staticmethod
    def _old_link_lookups() -> tuple[MagicMock, MagicMock]:
        """The old instance's link lookup and end-date lookup, in sync order."""
        from datetime import UTC, datetime, timedelta

        old_link = MagicMock()
        old_link.fetchone.return_value = MagicMock(
            journal_id=42,
            external_version='"etag-old"',
            sync_capability="bidirectional",
            sync_status="synced",
            recurring_event_id="old-1",
            external_identity=None,
        )
        old_end = MagicMock()
        old_end.scalar.return_value = datetime.now(UTC) + timedelta(days=7)
        return old_link, old_end

    @classmethod
    def _old_instance_row(cls) -> MagicMock:
        from datetime import timedelta

        row = MagicMock()
        row.external_event_id = "old-1_old"
        row.journal_id = 42
        row.sync_capability = "bidirectional"
        row.title = "Pilates"
        row.event_date_range_start = cls._old_start()
        row.event_date_range_end = cls._old_start() + timedelta(minutes=75)
        return row

    @pytest.mark.asyncio
    async def test_a_split_in_one_sync_adopts_the_old_journal(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """The new instance updates the old journal; its cancellation is dropped."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        split_links = MagicMock()
        split_links.fetchall.return_value = [self._old_instance_row()]
        new_link = MagicMock()
        new_link.fetchone.return_value = None

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            split_links,  # the batch's links, for split pairing
            new_link,  # the new instance's link lookup
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(mock_ctx, self._split_batch())

        assert result["status"] == "success"
        mock_session.add.assert_called_once()
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.updated"
        data = outbox_event.event_data
        assert data["existing_journal_id"] == 42
        assert data["external_event_id"] == "new-1_new"
        assert data["split_adopted_from"] == "old-1"
        # Carried so the backend can still create the journal if the old one
        # was deleted in the meantime; an adoption itself keeps the notes.
        assert data["journal_data"]["content"] == "Studio 2"
        assert result["events_split_adopted"] == 1

    @pytest.mark.asyncio
    async def test_a_new_half_deduped_elsewhere_leaves_the_old_cancellation(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """When the cross-calendar de-dupe sends the new instance to another
        journal, the old journal is not adopted - so it must still be told
        its event was cancelled, not left linked to a dead event."""

        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        split_links = MagicMock()
        split_links.fetchall.return_value = [self._old_instance_row()]
        new_link = MagicMock()
        new_link.fetchone.return_value = None
        identity_hit = MagicMock()
        identity_hit.fetchone.return_value = MagicMock(journal_id=77)
        old_link, old_end = self._old_link_lookups()

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            split_links,  # the batch's links, for split pairing
            new_link,  # the new instance's link lookup (live events first)
            identity_hit,  # cross-calendar de-dupe finds journal 77
            old_link,  # the old instance's link lookup
            old_end,  # the old journal's end, for the past-event skip
            MagicMock(),  # sync token save
        ]

        result = await self._run_sync_with_events(
            mock_ctx,
            self._split_batch(
                ical_uid="shared-uid@google.com",
                original_start_dt=self._old_start().isoformat(),
            ),
        )

        assert result["status"] == "success"
        added = [call.args[0] for call in mock_session.add.call_args_list]
        assert [e.event_type for e in added] == [
            "journal_event.updated",
            "journal_event.cancelled",
        ]
        assert added[0].event_data["existing_journal_id"] == 77
        assert added[0].event_data["split_adopted_from"] is None
        assert added[1].event_data["existing_journal_id"] == 42
        assert result.get("events_split_adopted", 0) == 0

    @pytest.mark.asyncio
    async def test_a_replacement_the_transformer_rejects_leaves_the_cancellation(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """No adoption was sent, so the old journal must still be cancelled."""

        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        split_links = MagicMock()
        split_links.fetchall.return_value = [self._old_instance_row()]
        new_link = MagicMock()
        new_link.fetchone.return_value = None
        old_link, old_end = self._old_link_lookups()

        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            split_links,
            new_link,
            old_link,
            old_end,
            MagicMock(),
        ]

        with patch(
            "event_transformer.GoogleEventTransformer.transform_event",
            return_value=None,
        ):
            result = await self._run_sync_with_events(mock_ctx, self._split_batch())

        assert result["status"] == "success"
        added = [call.args[0] for call in mock_session.add.call_args_list]
        assert [e.event_type for e in added] == ["journal_event.cancelled"]
        assert added[0].event_data["existing_journal_id"] == 42

    @pytest.mark.asyncio
    async def test_an_unpaired_batch_costs_no_extra_query(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """A batch without both halves of a split is synced as before."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        link_result = MagicMock()
        link_result.fetchone.return_value = None

        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            link_result,
            MagicMock(),
        ]

        result = await self._run_sync_with_events(mock_ctx, self._split_batch()[1:])

        assert result["status"] == "success"
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.created"
        assert outbox_event.event_data["split_adopted_from"] is None


class TestMasterCancellationLegacyLinks:
    """Audit fix: legacy links (no backfilled recurring id) must still gate
    CANCEL_SERIES via an external_event_id prefix fallback."""

    @pytest.fixture(autouse=True)
    def mock_metrics_collector(self):
        from core_shared.metrics import MetricsCollector

        with patch("worker.metrics_collector", spec_set=MetricsCollector) as mock_mc:
            yield mock_mc

    @pytest.fixture
    def mock_session(self) -> AsyncMock:
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        return session

    @pytest.fixture
    def mock_session_factory(self, mock_session: AsyncMock) -> MagicMock:
        factory = MagicMock()
        factory.return_value = mock_session
        return factory

    @pytest.fixture
    def mock_ctx(self, mock_session_factory: MagicMock) -> dict[str, Any]:
        return make_arq_ctx(
            session_factory=mock_session_factory, redis=make_mock_redis()
        )

    @pytest.mark.asyncio
    async def test_series_links_check_includes_prefix_fallback(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """The EXISTS gate matches unbackfilled links by instance-id prefix so
        deleting a legacy series still emits journal_event.series_cancelled."""
        from worker import sync_calendar_events

        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        link_result = MagicMock()
        link_result.fetchone.return_value = None
        series_links_result = MagicMock()
        series_links_result.scalar.return_value = 1

        mock_session.execute.side_effect = [
            cal_result,  # calendar query
            token_result,  # sync token query
            link_result,  # existing link lookup
            series_links_result,  # series links EXISTS check
            MagicMock(),  # sync token save
        ]

        google_events = {
            "items": [{"id": "master-1", "status": "cancelled", "etag": '"etag-c"'}],
            "nextSyncToken": "new-sync-token",
        }
        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(return_value=google_events)

        with patch("worker._create_google_client", return_value=mock_client):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        series_check_call = mock_session.execute.call_args_list[3]
        sql_text = str(series_check_call[0][0].text)
        assert "recurring_event_id = :recurring_event_id" in sql_text
        assert "recurring_event_id IS NULL" in sql_text
        assert "LIKE :instance_prefix" in sql_text
        assert series_check_call[0][1]["instance_prefix"] == "master-1\\_%"


class TestCrossCalendarDeDupe:
    """The same event in two calendars must become one journal.

    Google gives each calendar's copy its own event id, so the per-calendar
    link lookup can never see the other copy. The identity token is what
    joins them up.
    """

    @pytest.fixture(autouse=True)
    def mock_metrics_collector(self):
        from core_shared.metrics import MetricsCollector

        with patch("worker.metrics_collector", spec_set=MetricsCollector) as mock_mc:
            yield mock_mc

    @pytest.fixture
    def mock_session(self) -> AsyncMock:
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        return session

    @pytest.fixture
    def mock_ctx(self, mock_session: AsyncMock) -> dict[str, Any]:
        factory = MagicMock()
        factory.return_value = mock_session
        return make_arq_ctx(session_factory=factory, redis=make_mock_redis())

    @staticmethod
    async def _run_sync(
        mock_ctx: dict[str, Any], items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        from worker import sync_calendar_events

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(
            return_value={"items": items, "nextSyncToken": "new-sync-token"}
        )
        with patch("worker._create_google_client", return_value=mock_client):
            return await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

    @staticmethod
    def _queue(mock_session: AsyncMock, *results: Any) -> None:
        """Queue the ordered execute() results for one calendar's sync."""
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        mock_session.execute.side_effect = [
            cal_result,  # synced calendars
            token_result,  # sync token
            *results,
            MagicMock(),  # sync token save
        ]

    @staticmethod
    def _no_link() -> MagicMock:
        result = MagicMock()
        result.fetchone.return_value = None
        return result

    @staticmethod
    def _identity_match(journal_id: int) -> MagicMock:
        row = MagicMock()
        row.journal_id = journal_id
        result = MagicMock()
        result.fetchone.return_value = row
        return result

    @pytest.mark.asyncio
    async def test_new_event_carries_its_identity_token(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """A created event tells the backend how to recognise its twin."""
        self._queue(mock_session, self._no_link(), self._no_link())

        result = await self._run_sync(
            mock_ctx,
            [_make_google_event(ical_uid="shared-uid@google.com")],
        )

        assert result["status"] == "success"
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.created"
        assert outbox_event.event_data["external_identity"] == (
            "google:shared-uid@google.com:"
        )

    @pytest.mark.asyncio
    async def test_recurring_instance_token_includes_its_start(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Instances share a uid, so the token has to separate them."""
        self._queue(mock_session, self._no_link(), self._no_link())

        result = await self._run_sync(
            mock_ctx,
            [
                _make_google_event(
                    event_id="master-1_20260320T100000Z",
                    recurring_event_id="master-1",
                    ical_uid="series-uid@google.com",
                    original_start_dt="2026-03-20T10:00:00Z",
                )
            ],
        )

        assert result["status"] == "success"
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_data["external_identity"] == (
            "google:series-uid@google.com:2026-03-20T10:00:00+00:00"
        )

    @pytest.mark.asyncio
    async def test_event_without_a_uid_carries_no_token(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """No trustworthy identity means the old per-calendar path, not a guess."""
        self._queue(mock_session, self._no_link())

        result = await self._run_sync(mock_ctx, [_make_google_event()])

        assert result["status"] == "success"
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_data["external_identity"] is None

    @pytest.mark.asyncio
    async def test_a_uidless_event_is_not_looked_up_by_identity(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """Without a token there is nothing to match on, so we don't ask."""
        self._queue(mock_session, self._no_link())

        await self._run_sync(mock_ctx, [_make_google_event()])

        queries = [str(call[0][0].text) for call in mock_session.execute.call_args_list]
        assert not any(
            "external_identity = :external_identity" in query for query in queries
        )

    @pytest.mark.asyncio
    async def test_second_calendars_copy_updates_the_existing_journal(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """The whole point: one journal, not two.

        The personal calendar's copy has its own event id, so the
        per-calendar lookup misses. The token finds the journal the work
        calendar already created, and the event becomes an update against
        it — which is what makes the backend add a second link rather than
        a second journal.
        """
        self._queue(mock_session, self._no_link(), self._identity_match(42))

        result = await self._run_sync(
            mock_ctx,
            [
                _make_google_event(
                    event_id="personal-copy-9",
                    ical_uid="shared-uid@google.com",
                )
            ],
        )

        assert result["status"] == "success"
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.updated"
        assert outbox_event.event_data["existing_journal_id"] == 42
        # The link it creates must belong to the calendar being synced, not
        # to the one that already holds a link.
        assert outbox_event.event_data["calendar_id"] == str(TEST_CALENDAR_UUID)
        assert outbox_event.event_data["external_event_id"] == "personal-copy-9"

    @pytest.mark.asyncio
    async def test_identity_lookup_is_scoped_to_the_user_and_other_calendars(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """A token is only meaningful within one user's own calendars."""
        self._queue(mock_session, self._no_link(), self._no_link())

        await self._run_sync(
            mock_ctx,
            [_make_google_event(ical_uid="shared-uid@google.com")],
        )

        identity_call = mock_session.execute.call_args_list[3]
        sql_text = str(identity_call[0][0].text)
        assert "external_identity = :external_identity" in sql_text
        assert "user_id = :user_id" in sql_text
        assert identity_call[0][1]["external_identity"] == (
            "google:shared-uid@google.com:"
        )
        assert identity_call[0][1]["user_id"] == "user-1"


class TestIdentityBackfill:
    """Links made before the token existed have to acquire one.

    Nothing else would ever give them one: an unchanged event is skipped on
    its ETag, so without a nudge the de-dupe would only ever work for events
    synced after the feature shipped.
    """

    @pytest.fixture(autouse=True)
    def mock_metrics_collector(self):
        from core_shared.metrics import MetricsCollector

        with patch("worker.metrics_collector", spec_set=MetricsCollector) as mock_mc:
            yield mock_mc

    @pytest.fixture
    def mock_session(self) -> AsyncMock:
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        return session

    @pytest.fixture
    def mock_ctx(self, mock_session: AsyncMock) -> dict[str, Any]:
        factory = MagicMock()
        factory.return_value = mock_session
        return make_arq_ctx(session_factory=factory, redis=make_mock_redis())

    @staticmethod
    def _existing_link(external_identity: str | None) -> MagicMock:
        link = MagicMock()
        link.external_version = '"etag-abc"'
        link.sync_capability = "bidirectional"
        link.journal_id = 42
        link.recurring_event_id = None
        link.external_identity = external_identity
        result = MagicMock()
        result.fetchone.return_value = link
        return result

    async def _run(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock, link: MagicMock
    ) -> dict[str, Any]:
        from worker import sync_calendar_events

        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            link,
            MagicMock(),  # sync token save
        ]

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(
            return_value={
                "items": [
                    _make_google_event(
                        etag='"etag-abc"',  # unchanged: normally skipped
                        ical_uid="shared-uid@google.com",
                    )
                ],
                "nextSyncToken": "new-sync-token",
            }
        )
        with patch("worker._create_google_client", return_value=mock_client):
            return await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

    @pytest.mark.asyncio
    async def test_a_tokenless_link_is_resynced_once(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """An unchanged event is re-emitted so the token can be stored."""
        result = await self._run(mock_ctx, mock_session, self._existing_link(None))

        assert result["status"] == "success"
        mock_session.add.assert_called_once()
        outbox_event = mock_session.add.call_args[0][0]
        assert outbox_event.event_type == "journal_event.updated"
        assert outbox_event.event_data["existing_journal_id"] == 42
        assert outbox_event.event_data["external_identity"] == (
            "google:shared-uid@google.com:"
        )

    @pytest.mark.asyncio
    async def test_a_link_that_already_has_a_token_stays_skipped(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        """The backfill fires once, not on every sync forever."""
        result = await self._run(
            mock_ctx,
            mock_session,
            self._existing_link("google:shared-uid@google.com:"),
        )

        assert result["status"] == "success"
        mock_session.add.assert_not_called()
        assert result["events_skipped"] == 1


class TestSyncCalendarEventsTimezones:
    """What the inbound sync records about an event's zone.

    Clock times are only meaningful in the zone they were entered in, and an
    all-day event's date only in the zone it is read in, so both travel with
    the event into the outbox payload.
    """

    @pytest.fixture(autouse=True)
    def mock_metrics_collector(self):
        from core_shared.metrics import MetricsCollector

        with patch("worker.metrics_collector", spec_set=MetricsCollector) as mock_mc:
            yield mock_mc

    @pytest.fixture
    def mock_session(self) -> AsyncMock:
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        return session

    @pytest.fixture
    def mock_ctx(self, mock_session: AsyncMock) -> dict[str, Any]:
        factory = MagicMock()
        factory.return_value = mock_session
        return make_arq_ctx(session_factory=factory, redis=make_mock_redis())

    @staticmethod
    async def _sync_one(
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        raw_event: dict[str, Any],
        *,
        user_timezone: str | None = None,
    ) -> Any:
        """Run a full sync over one new event and return the outbox event."""
        from worker import sync_calendar_events

        synced_cal = _make_calendar_row(is_synced_to_google=True)
        synced_cal.user_timezone = user_timezone
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [synced_cal]
        token_result = MagicMock()
        token_result.scalar.return_value = None
        link_result = MagicMock()
        link_result.fetchone.return_value = None
        mock_session.execute.side_effect = [
            cal_result,
            token_result,
            link_result,
            MagicMock(),
        ]

        mock_client = MagicMock()
        mock_client.list_events = AsyncMock(
            return_value={"items": [raw_event], "nextSyncToken": "tok"}
        )
        with patch("worker._create_google_client", return_value=mock_client):
            result = await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", "full"
            )

        assert result["status"] == "success"
        mock_session.add.assert_called_once()
        return mock_session.add.call_args[0][0]

    @pytest.mark.asyncio
    async def test_a_timed_event_carries_its_google_zone(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        raw_event = _make_google_event(
            start_dt="2026-09-04T09:00:00-07:00", end_dt="2026-09-04T10:00:00-07:00"
        )
        raw_event["start"]["timeZone"] = "America/Los_Angeles"
        raw_event["end"]["timeZone"] = "America/Los_Angeles"

        outbox_event = await self._sync_one(mock_ctx, mock_session, raw_event)

        calendar_info = outbox_event.event_data["calendar_info_data"]
        assert calendar_info["timezone"] == "America/Los_Angeles"
        assert calendar_info["start_time"] == "09:00:00"

    @pytest.mark.asyncio
    async def test_an_all_day_event_is_stored_at_local_midnight_in_the_users_zone(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        raw_event = _make_google_event()
        raw_event["start"] = {"date": "2026-09-05"}
        raw_event["end"] = {"date": "2026-09-06"}

        outbox_event = await self._sync_one(
            mock_ctx, mock_session, raw_event, user_timezone="Australia/Sydney"
        )

        journal_data = outbox_event.event_data["journal_data"]
        calendar_info = outbox_event.event_data["calendar_info_data"]
        assert journal_data["event_date_range_start"] == "2026-09-04T14:00:00+00:00"
        assert journal_data["event_date_range_end"] == "2026-09-04T14:00:00+00:00"
        assert calendar_info["is_all_day"] is True
        assert calendar_info["timezone"] == "Australia/Sydney"

    @pytest.mark.asyncio
    async def test_an_all_day_event_without_a_user_zone_stays_at_utc_midnight(
        self, mock_ctx: dict[str, Any], mock_session: AsyncMock
    ) -> None:
        raw_event = _make_google_event()
        raw_event["start"] = {"date": "2026-09-05"}
        raw_event["end"] = {"date": "2026-09-06"}

        outbox_event = await self._sync_one(mock_ctx, mock_session, raw_event)

        journal_data = outbox_event.event_data["journal_data"]
        calendar_info = outbox_event.event_data["calendar_info_data"]
        assert journal_data["event_date_range_start"] == "2026-09-05T00:00:00+00:00"
        assert calendar_info["timezone"] is None


def _calendar_list_page(
    *calendars: tuple[str, str], next_page_token: str | None = None
) -> dict[str, Any]:
    """One page of a Google calendarList response."""
    page: dict[str, Any] = {
        "items": [
            {"id": calendar_id, "accessRole": access_role}
            for calendar_id, access_role in calendars
        ]
    }
    if next_page_token is not None:
        page["nextPageToken"] = next_page_token
    return page


class TestRefreshCalendarAccessRoles:
    """Re-reading what the account may do with each calendar.

    The outbound push is skipped for calendars the account can only read, so
    that guard is only as good as the stored role — and Google can change the
    role at any time without telling us.
    """

    @staticmethod
    def _session(
        rowcount: int = 1, account_count: int = 1, vanished: int = 0
    ) -> AsyncMock:
        """A session that answers each of the refresh's statements in kind.

        The refresh runs three shapes of query — the per-calendar role update,
        the connected-account count and the absent-calendar reconciliation —
        and a single canned result would let one stand in for another.
        """

        def _execute(statement: Any, params: Any = None) -> MagicMock:
            result = MagicMock()
            sql = str(statement)
            if "count(*)" in sql:
                result.scalar.return_value = account_count
                result.rowcount = 0
            elif "<> ALL(:seen)" in sql:
                result.rowcount = vanished
            else:
                result.rowcount = rowcount
            return result

        session = AsyncMock()
        session.execute.side_effect = _execute
        return session

    @staticmethod
    def _vanished_update(session: AsyncMock) -> list[Any]:
        return [
            call
            for call in session.execute.call_args_list
            if "google_calendar_id <> ALL(:seen)" in str(call[0][0])
        ]

    @staticmethod
    def _client(*pages: dict[str, Any]) -> MagicMock:
        client = MagicMock()
        client.list_calendars = AsyncMock(side_effect=list(pages))
        return client

    @staticmethod
    def _update_calls(session: AsyncMock) -> list[dict[str, Any]]:
        """The per-calendar role updates, not the absent-calendar sweep."""
        return [
            call[0][1]
            for call in session.execute.call_args_list
            if "UPDATE calendars" in str(call[0][0])
            and "google_calendar_id = :google_calendar_id" in str(call[0][0])
        ]

    @pytest.mark.asyncio
    async def test_stores_the_role_for_each_calendar(self) -> None:
        from worker import _refresh_calendar_access_roles

        session = self._session()
        client = self._client(
            _calendar_list_page(("primary", "owner"), ("shared@example.com", "reader"))
        )

        changed = await _refresh_calendar_access_roles(session, client, "user-1")

        assert changed == 2
        assert self._update_calls(session) == [
            {
                "user_id": "user-1",
                "google_calendar_id": "primary",
                "access_role": "owner",
            },
            {
                "user_id": "user-1",
                "google_calendar_id": "shared@example.com",
                "access_role": "reader",
            },
        ]

    @pytest.mark.asyncio
    async def test_only_the_owning_users_calendars_are_updated(self) -> None:
        """The UPDATE is scoped by user, not by Google calendar id alone."""
        from worker import _refresh_calendar_access_roles

        session = self._session()
        client = self._client(_calendar_list_page(("shared@example.com", "reader")))

        await _refresh_calendar_access_roles(session, client, 7)

        statement = str(session.execute.call_args[0][0])
        assert "user_id = :user_id" in statement
        assert session.execute.call_args[0][1]["user_id"] == "7"

    @pytest.mark.asyncio
    async def test_follows_every_page(self) -> None:
        from worker import _refresh_calendar_access_roles

        session = self._session()
        client = self._client(
            _calendar_list_page(("primary", "owner"), next_page_token="page-2"),
            _calendar_list_page(("shared@example.com", "reader")),
        )

        await _refresh_calendar_access_roles(session, client, "user-1")

        assert client.list_calendars.await_count == 2
        assert client.list_calendars.await_args_list[1][1]["page_token"] == "page-2"
        assert len(self._update_calls(session)) == 2

    @pytest.mark.asyncio
    async def test_an_unchanged_role_is_not_counted(self) -> None:
        """The UPDATE skips rows already holding the role, so nothing changed."""
        from worker import _refresh_calendar_access_roles

        session = self._session(rowcount=0)
        client = self._client(_calendar_list_page(("primary", "owner")))

        changed = await _refresh_calendar_access_roles(session, client, "user-1")

        assert changed == 0

    @pytest.mark.asyncio
    async def test_a_changed_role_is_committed(self) -> None:
        from worker import _refresh_calendar_access_roles

        session = self._session()
        client = self._client(_calendar_list_page(("primary", "reader")))

        await _refresh_calendar_access_roles(session, client, "user-1")

        session.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_it_leaves_no_open_transaction_behind(self) -> None:
        """Its caller is mid-push and must not inherit a transaction to close."""
        from worker import _refresh_calendar_access_roles

        session = self._session(rowcount=0)
        client = self._client(_calendar_list_page(("primary", "owner")))

        await _refresh_calendar_access_roles(session, client, "user-1")

        session.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_calendar_without_a_role_is_left_alone(self) -> None:
        from worker import _refresh_calendar_access_roles

        session = self._session()
        client = MagicMock()
        client.list_calendars = AsyncMock(return_value={"items": [{"id": "primary"}]})

        changed = await _refresh_calendar_access_roles(session, client, "user-1")

        assert changed == 0
        assert self._update_calls(session) == []

    @pytest.mark.asyncio
    async def test_a_failed_calendar_list_leaves_the_stored_roles_alone(self) -> None:
        """A refresh that cannot reach Google must not fail its caller."""
        from worker import _refresh_calendar_access_roles

        session = self._session()
        client = MagicMock()
        client.list_calendars = AsyncMock(side_effect=RuntimeError("network down"))

        changed = await _refresh_calendar_access_roles(session, client, "user-1")

        assert changed == 0
        assert self._update_calls(session) == []

    @pytest.mark.asyncio
    async def test_a_calendar_that_left_the_list_is_marked_unreachable(self) -> None:
        """Revoking a share drops the calendar rather than downgrading it."""
        from worker import _refresh_calendar_access_roles

        session = self._session(rowcount=0, vanished=1)
        client = self._client(_calendar_list_page(("primary", "owner")))

        changed = await _refresh_calendar_access_roles(session, client, "user-1")

        assert changed == 1
        update = self._vanished_update(session)
        assert update, "calendars absent from the list were never reconciled"
        assert update[0][0][1]["no_access"] == "none"
        assert update[0][0][1]["seen"] == ["primary"]

    @pytest.mark.asyncio
    async def test_a_second_google_account_stops_the_absence_check(self) -> None:
        """One account's list cannot speak for another account's calendars."""
        from worker import _refresh_calendar_access_roles

        session = self._session(account_count=2)
        client = self._client(_calendar_list_page(("primary", "owner")))

        await _refresh_calendar_access_roles(session, client, "user-1")

        assert self._vanished_update(session) == []

    @pytest.mark.asyncio
    async def test_an_empty_list_unsyncs_nothing(self) -> None:
        """One odd response must not look like "every calendar is gone"."""
        from worker import _refresh_calendar_access_roles

        session = self._session()
        client = self._client(_calendar_list_page())

        await _refresh_calendar_access_roles(session, client, "user-1")

        assert self._vanished_update(session) == []

    @pytest.mark.asyncio
    async def test_the_primary_alias_counts_as_seen(self) -> None:
        """A calendar stored as Google's "primary" alias is not a stranger."""
        from worker import _fetch_calendar_access_roles

        client = MagicMock()
        client.list_calendars = AsyncMock(
            return_value={
                "items": [
                    {"id": "me@example.com", "accessRole": "owner", "primary": True}
                ]
            }
        )

        roles = await _fetch_calendar_access_roles(client)

        assert roles == {"me@example.com": "owner", "primary": "owner"}


class TestSyncRefreshesAccessRoles:
    """The periodic calendar sync is what keeps the stored roles current."""

    @pytest.mark.asyncio
    async def test_sync_refreshes_the_access_roles_before_syncing(self) -> None:
        from worker import sync_calendar_events

        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = []
        session.execute.return_value = cal_result

        factory = MagicMock()
        factory.return_value = session
        ctx = make_arq_ctx(session_factory=factory, redis=make_mock_redis())

        client = MagicMock()
        client.list_calendars = AsyncMock(
            return_value=_calendar_list_page(("primary", "owner"))
        )

        with patch("worker._create_google_client", return_value=client):
            result = await sync_calendar_events(ctx, "test@example.com", "user-1")

        assert result["status"] == "success"
        client.list_calendars.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_failed_refresh_does_not_stop_the_sync(self) -> None:
        from worker import sync_calendar_events

        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        cal_result = MagicMock()
        cal_result.fetchall.return_value = []
        session.execute.return_value = cal_result

        factory = MagicMock()
        factory.return_value = session
        ctx = make_arq_ctx(session_factory=factory, redis=make_mock_redis())

        client = MagicMock()
        client.list_calendars = AsyncMock(side_effect=RuntimeError("network down"))

        with patch("worker._create_google_client", return_value=client):
            result = await sync_calendar_events(ctx, "test@example.com", "user-1")

        assert result["status"] == "success"


class TestRekeyedRecurrence:
    """A recurrence re-timed as a whole re-issues every instance id, and
    Google never cancels the old ones. The loop acts on the loader's plan:
    new instances adopt the old journals, and retired ids nobody adopted are
    cancelled as if Google had said so."""

    RECURRENCE = "dc7pp0jpb9fdfg6b6csu2jbfes"

    @pytest.fixture(autouse=True)
    def mock_metrics_collector(self):
        from core_shared.metrics import MetricsCollector

        with patch("worker.metrics_collector", spec_set=MetricsCollector) as mock_mc:
            yield mock_mc

    @pytest.fixture
    def mock_session(self) -> AsyncMock:
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=None)
        return session

    @pytest.fixture
    def mock_ctx(self, mock_session: AsyncMock) -> dict[str, Any]:
        factory = MagicMock(return_value=mock_session)
        return make_arq_ctx(session_factory=factory, redis=make_mock_redis())

    @classmethod
    def _instance(cls, day: int, hour: int = 3, minute: int = 30) -> str:
        return f"{cls.RECURRENCE}_202612{day:02d}T{hour:02d}{minute:02d}00Z"

    @classmethod
    def _new_event(cls, day: int, **overrides: Any) -> dict[str, Any]:
        start = f"2026-12-{day:02d}T03:30:00Z"
        return _make_google_event(
            event_id=cls._instance(day),
            summary="Retro",
            start_dt=start,
            end_dt=f"2026-12-{day:02d}T04:30:00Z",
            recurring_event_id=cls.RECURRENCE,
            **overrides,
        )

    @classmethod
    def _retired(cls, day: int, journal_id: int) -> Any:
        from rekeyed_recurrence import RetiredInstance

        return RetiredInstance(
            external_event_id=cls._instance(day, minute=0),
            recurring_event_id=cls.RECURRENCE,
            journal_id=journal_id,
        )

    @classmethod
    def _adoption(cls, day: int, journal_id: int) -> Any:
        from split_adoption import InstanceAdoption

        return InstanceAdoption(
            journal_id=journal_id,
            old_event_id=cls._instance(day, minute=0),
            rekeyed=True,
        )

    @staticmethod
    def _no_link() -> MagicMock:
        result = MagicMock()
        result.fetchone.return_value = None
        return result

    @classmethod
    def _old_link(cls, journal_id: int) -> tuple[MagicMock, MagicMock]:
        """An old instance's link lookup and its journal's (future) end."""
        from datetime import UTC, datetime, timedelta

        link = MagicMock()
        link.fetchone.return_value = MagicMock(
            journal_id=journal_id,
            external_version='"etag-old"',
            sync_capability="bidirectional",
            sync_status="synced",
            recurring_event_id=cls.RECURRENCE,
            external_identity=None,
        )
        end = MagicMock()
        end.scalar.return_value = datetime.now(UTC) + timedelta(days=30)
        return link, end

    @staticmethod
    def _calendar_and_token(token: str | None = None) -> list[MagicMock]:
        cal_result = MagicMock()
        cal_result.fetchall.return_value = [_make_calendar_row()]
        token_result = MagicMock()
        token_result.scalar.return_value = token
        return [cal_result, token_result]

    @staticmethod
    async def _sync(
        mock_ctx: dict[str, Any],
        items: list[dict[str, Any]],
        sync_type: str = "full",
        list_events: AsyncMock | None = None,
    ) -> dict[str, Any]:
        from worker import sync_calendar_events

        client = MagicMock()
        client.list_events = list_events or AsyncMock(
            return_value={"items": items, "nextSyncToken": "new-sync-token"}
        )
        with patch("worker._create_google_client", return_value=client):
            return await sync_calendar_events(
                mock_ctx, "test@example.com", "user-1", sync_type
            )

    @pytest.mark.asyncio
    async def test_rekeyed_instances_adopt_the_old_journals(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
    ) -> None:
        """Each new id updates its old journal, and no old id is cancelled."""
        from rekeyed_recurrence import RekeyedPlan

        _no_rekeyed_instances.return_value = RekeyedPlan(
            targets={
                self._instance(7): self._adoption(7, 100),
                self._instance(14): self._adoption(14, 101),
                self._instance(21): self._adoption(21, 102),
            },
            retired=(
                self._retired(7, 100),
                self._retired(14, 101),
                self._retired(21, 102),
            ),
        )
        mock_session.execute.side_effect = [
            *self._calendar_and_token(),
            self._no_link(),
            self._no_link(),
            self._no_link(),
            MagicMock(),  # sync token save
        ]

        result = await self._sync(
            mock_ctx, [self._new_event(7), self._new_event(14), self._new_event(21)]
        )

        assert result["status"] == "success"
        added = [call.args[0] for call in mock_session.add.call_args_list]
        assert [e.event_type for e in added] == ["journal_event.updated"] * 3
        assert [
            (
                e.event_data["external_event_id"],
                e.event_data["existing_journal_id"],
                e.event_data["rekeyed_from"],
                e.event_data["split_adopted_from"],
            )
            for e in added
        ] == [
            (self._instance(day), journal_id, self._instance(day, minute=0), None)
            for day, journal_id in ((7, 100), (14, 101), (21, 102))
        ]
        # Carried for the backend's fallback when the adopted journal has gone.
        assert added[0].event_data["journal_data"]["content"] == "Weekly sync"
        assert result["events_rekey_adopted"] == 3

    @pytest.mark.asyncio
    async def test_unadopted_retired_instances_are_cancelled_after_live_events(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
    ) -> None:
        """A move to another day pairs nothing: the new instance is created
        and the old id is cancelled, exactly as an explicit cancellation."""
        from rekeyed_recurrence import RekeyedPlan

        _no_rekeyed_instances.return_value = RekeyedPlan(
            retired=(self._retired(7, 100),)
        )
        old_link, old_end = self._old_link(100)
        mock_session.execute.side_effect = [
            *self._calendar_and_token(),
            self._no_link(),  # the new instance
            old_link,  # the retired id's link
            old_end,  # its journal's end, for the past-event skip
            MagicMock(),  # sync token save
        ]

        result = await self._sync(mock_ctx, [self._new_event(8)])

        assert result["status"] == "success"
        added = [call.args[0] for call in mock_session.add.call_args_list]
        assert [e.event_type for e in added] == [
            "journal_event.created",
            "journal_event.cancelled",
        ]
        cancelled = added[1].event_data
        assert cancelled["external_event_id"] == self._instance(7, minute=0)
        assert cancelled["existing_journal_id"] == 100
        assert cancelled["recurring_event_id"] == self.RECURRENCE
        assert added[0].event_data["rekeyed_from"] is None

    @pytest.mark.asyncio
    async def test_a_new_instance_deduped_elsewhere_leaves_the_cancellation(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
    ) -> None:
        """Sent to another journal by the cross-calendar de-dupe, the new
        instance adopted nothing, so the old journal must still be cancelled."""
        from rekeyed_recurrence import RekeyedPlan

        _no_rekeyed_instances.return_value = RekeyedPlan(
            targets={self._instance(7): self._adoption(7, 100)},
            retired=(self._retired(7, 100),),
        )
        identity_hit = MagicMock()
        identity_hit.fetchone.return_value = MagicMock(journal_id=77)
        old_link, old_end = self._old_link(100)
        mock_session.execute.side_effect = [
            *self._calendar_and_token(),
            self._no_link(),
            identity_hit,  # cross-calendar de-dupe finds journal 77
            old_link,
            old_end,
            MagicMock(),
        ]

        result = await self._sync(
            mock_ctx,
            [
                self._new_event(
                    7,
                    ical_uid="shared@google.com",
                    original_start_dt="2026-12-07T03:30:00Z",
                )
            ],
        )

        assert result["status"] == "success"
        added = [call.args[0] for call in mock_session.add.call_args_list]
        assert [e.event_type for e in added] == [
            "journal_event.updated",
            "journal_event.cancelled",
        ]
        assert added[0].event_data["existing_journal_id"] == 77
        assert added[0].event_data["rekeyed_from"] is None
        assert added[1].event_data["existing_journal_id"] == 100
        assert result.get("events_rekey_adopted", 0) == 0

    @pytest.mark.asyncio
    async def test_a_time_ranged_listing_is_passed_as_complete(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
    ) -> None:
        """A full sync's listing is Google's whole view from its time_min."""
        from datetime import UTC, datetime, timedelta

        mock_session.execute.side_effect = [*self._calendar_and_token(), MagicMock()]

        await self._sync(mock_ctx, [])

        listing_time_min = _no_rekeyed_instances.call_args.kwargs["listing_time_min"]
        assert listing_time_min is not None
        assert abs(
            listing_time_min - (datetime.now(UTC) - timedelta(days=3650))
        ) < timedelta(minutes=5)

    @pytest.mark.asyncio
    async def test_a_sync_token_listing_is_passed_as_partial(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
    ) -> None:
        """An incremental batch holds only what changed."""
        mock_session.execute.side_effect = [
            *self._calendar_and_token("old-token"),
            MagicMock(),
        ]

        await self._sync(mock_ctx, [], sync_type="incremental")

        assert _no_rekeyed_instances.call_args.kwargs["listing_time_min"] is None

    @pytest.mark.asyncio
    async def test_the_invalid_token_fallback_is_passed_as_complete(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
    ) -> None:
        """After a 410 the sync re-lists by time_min, so the listing is whole."""
        from googleapiclient.errors import HttpError

        mock_session.execute.side_effect = [
            *self._calendar_and_token("invalid-token"),
            MagicMock(),  # clear the token
            MagicMock(),  # save the new token
        ]
        gone = HttpError(resp=MagicMock(status=410), content=b"gone")

        await self._sync(
            mock_ctx,
            [],
            sync_type="incremental",
            list_events=AsyncMock(
                side_effect=[gone, {"items": [], "nextSyncToken": "new"}]
            ),
        )

        assert _no_rekeyed_instances.call_args.kwargs["listing_time_min"] is not None

    @pytest.mark.asyncio
    async def test_a_superseded_retirement_names_its_sibling_even_in_the_past(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
    ) -> None:
        """A duplicate beside a live journal is merged into it, which keeps
        both journals' notes, so a past one is not left behind."""
        from dataclasses import replace

        from rekeyed_recurrence import RekeyedPlan

        _no_rekeyed_instances.return_value = RekeyedPlan(
            retired=(replace(self._retired(7, 100), superseded_by_journal_id=200),)
        )
        old_link, _ = self._old_link(100)
        mock_session.execute.side_effect = [
            *self._calendar_and_token(),
            old_link,  # the retired id's link; no end-date read for a merge
            MagicMock(),  # sync token save
        ]

        result = await self._sync(mock_ctx, [])

        assert result["status"] == "success"
        [cancelled] = [call.args[0] for call in mock_session.add.call_args_list]
        assert cancelled.event_type == "journal_event.cancelled"
        assert cancelled.event_data["existing_journal_id"] == 100
        assert cancelled.event_data["superseded_by_journal_id"] == 200

    @pytest.mark.asyncio
    async def test_a_plain_retirement_in_the_past_is_still_skipped(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
    ) -> None:
        from datetime import UTC, datetime, timedelta

        from rekeyed_recurrence import RekeyedPlan

        _no_rekeyed_instances.return_value = RekeyedPlan(
            retired=(self._retired(7, 100),)
        )
        old_link, past_end = self._old_link(100)
        past_end.scalar.return_value = datetime.now(UTC) - timedelta(days=30)
        mock_session.execute.side_effect = [
            *self._calendar_and_token(),
            old_link,
            past_end,
            MagicMock(),
        ]

        result = await self._sync(mock_ctx, [])

        assert result["status"] == "success"
        mock_session.add.assert_not_called()

    @pytest.mark.asyncio
    async def test_an_alias_of_the_journal_it_adopts_is_not_skipped(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
        _no_merged_aliases: MagicMock,
    ) -> None:
        """Re-timed back after a merge, Google re-issues ids the journal holds
        as merged aliases: adopting its own journal takes the id back."""
        from rekeyed_recurrence import RekeyedPlan

        _no_rekeyed_instances.return_value = RekeyedPlan(
            targets={self._instance(7): self._adoption(7, 100)},
            retired=(self._retired(7, 100),),
        )
        _no_merged_aliases.return_value.find_alias.return_value = MagicMock(
            journal_id=100
        )
        mock_session.execute.side_effect = [
            *self._calendar_and_token(),
            self._no_link(),
            MagicMock(),
        ]

        result = await self._sync(mock_ctx, [self._new_event(7)])

        assert result["status"] == "success"
        [adopted] = [call.args[0] for call in mock_session.add.call_args_list]
        assert adopted.event_type == "journal_event.updated"
        assert adopted.event_data["existing_journal_id"] == 100
        assert adopted.event_data["rekeyed_from"] == self._instance(7, minute=0)

    @pytest.mark.asyncio
    async def test_an_alias_of_another_journal_is_still_skipped(
        self,
        mock_ctx: dict[str, Any],
        mock_session: AsyncMock,
        _no_rekeyed_instances: AsyncMock,
        _no_merged_aliases: MagicMock,
    ) -> None:
        from rekeyed_recurrence import RekeyedPlan

        _no_rekeyed_instances.return_value = RekeyedPlan(
            targets={self._instance(7): self._adoption(7, 100)}
        )
        _no_merged_aliases.return_value.find_alias.return_value = MagicMock(
            journal_id=999
        )
        mock_session.execute.side_effect = [
            *self._calendar_and_token(),
            self._no_link(),
            MagicMock(),
        ]

        result = await self._sync(mock_ctx, [self._new_event(7)])

        assert result["status"] == "success"
        mock_session.add.assert_not_called()
        assert result.get("events_skipped_merged") == 1
