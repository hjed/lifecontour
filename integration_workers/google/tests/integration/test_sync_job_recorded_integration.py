"""Every Google sync leaves a ``sync_jobs`` row that says how it went.

The integration status and the sync history read only that table, so a sync
that records nothing, or hides what it could not send, looks healthy for ever.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from core_shared.repositories import SyncJobRepository
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from worker import (
    ARQ_QUEUE_NAME,
    periodic_sync_all_accounts,
    sync_calendar_events,
    sync_google_contacts,
)

pytestmark = pytest.mark.asyncio

_OWNER = "sync-job-owner"
_ACCOUNT = "sync-job@example.com"
_JOB = "recorded-job"


class _Redis:
    """Records each queued job and the state of its row at that moment."""

    def __init__(self, session: AsyncSession, refuse: str | None = None) -> None:
        self.queued: list[tuple[str, tuple[Any, ...], str, str | None]] = []
        self._session = session
        self._refuse = refuse

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> Any:
        assert kwargs["_queue_name"] == ARQ_QUEUE_NAME
        job_id = kwargs.get("_job_id", "")
        row = await _job(self._session, job_id)
        self.queued.append((function, args, job_id, row.status if row else None))
        return None if function == self._refuse else MagicMock(job_id=job_id)


async def _job(session: AsyncSession, job_id: str) -> Any:
    return await SyncJobRepository(await session.connection()).get_by_job_id(job_id)


def _ctx(session: AsyncSession, redis: Any = None) -> dict[str, Any]:
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        try:
            yield session
        finally:
            await session.rollback()

    return {"session_factory": factory, "redis": redis, "job_id": _JOB}


@pytest.fixture
def client() -> AsyncMock:
    client = AsyncMock()
    client.list_connections.return_value = {"connections": [], "nextSyncToken": "t"}
    client.list_contact_groups.return_value = {"contactGroups": []}
    client.get_client_data.return_value = {}
    return client


async def _queued_job(session: AsyncSession) -> None:
    await SyncJobRepository(await session.connection()).create(
        job_id=_JOB, user_id=_OWNER, integration_source="google", sync_type="smart"
    )
    await session.commit()


class TestPeriodicSyncIsRecorded:
    async def _connect(self, session: AsyncSession) -> None:
        await session.execute(
            text("""
                INSERT INTO user_google_auth
                    (user_id, google_account_email, encrypted_access_token,
                     encrypted_refresh_token, expires_at, created_at, updated_at)
                VALUES (:user_id, :email, 'a', 'r', now(), now(), now())
            """),
            {"user_id": _OWNER, "email": _ACCOUNT},
        )
        await session.commit()

    async def test_each_job_has_its_row_before_it_is_queued(
        self, db_session: AsyncSession
    ) -> None:
        await self._connect(db_session)
        redis = _Redis(db_session)

        await periodic_sync_all_accounts(_ctx(db_session, redis))

        ours = [queued for queued in redis.queued if queued[1][1] == _OWNER]
        assert [(function, args, status) for function, args, _, status in ours] == [
            ("sync_google_contacts", (_ACCOUNT, _OWNER, "smart"), "queued"),
            ("sync_calendar_events", (_ACCOUNT, _OWNER, "smart"), "queued"),
        ]

    async def test_a_job_that_was_not_queued_is_a_failure(
        self, db_session: AsyncSession
    ) -> None:
        await self._connect(db_session)
        redis = _Redis(db_session, refuse="sync_google_contacts")

        result = await periodic_sync_all_accounts(_ctx(db_session, redis))

        [contacts, calendar] = [q for q in redis.queued if q[1][1] == _OWNER]
        assert (await _job(db_session, contacts[2])).status == "failed"
        assert (await _job(db_session, calendar[2])).status == "queued"
        assert len(result["errors"]) >= 1


class TestContactsSyncIsRecorded:
    async def _sync(self, session: AsyncSession, client: AsyncMock, push: Any) -> Any:
        await _queued_job(session)
        with (
            patch("worker.GoogleAuthService"),
            patch("worker.GoogleAPIClient", return_value=client),
            patch("worker._push_pending_local_contacts", push),
        ):
            await sync_google_contacts(_ctx(session), _ACCOUNT, _OWNER, "full")
        return await _job(session, _JOB)

    @pytest.mark.parametrize(
        ("push", "message"),
        [
            (AsyncMock(return_value={"error_count": 0}), None),
            (
                AsyncMock(return_value={"error_count": 1}),
                "1 contact could not be sent to Google",
            ),
            (
                AsyncMock(return_value={"error_count": 3}),
                "3 contacts could not be sent to Google",
            ),
            (
                AsyncMock(side_effect=RuntimeError("groups unavailable")),
                "Contacts could not be sent to Google",
            ),
        ],
        ids=["all-sent", "one-failed", "some-failed", "none-sent"],
    )
    async def test_a_completed_sync_says_what_it_could_not_send(
        self,
        db_session: AsyncSession,
        client: AsyncMock,
        push: AsyncMock,
        message: str | None,
    ) -> None:
        job = await self._sync(db_session, client, push)

        assert (job.status, job.error_message) == ("completed", message)

    async def test_a_contact_it_could_not_read_is_reported(
        self, db_session: AsyncSession, client: AsyncMock
    ) -> None:
        client.list_connections.return_value["connections"] = [
            {"resourceName": "people/bad", "etag": "e"}
        ]
        push = AsyncMock(return_value={"error_count": 2})

        with patch(
            "worker.GoogleContactTransformer.transform_person",
            side_effect=ValueError("bad"),
        ):
            job = await self._sync(db_session, client, push)

        assert job.error_message == (
            "2 contacts could not be sent to Google; "
            "1 contact could not be read from Google"
        )


class TestCalendarSyncIsRecorded:
    async def _sync(self, session: AsyncSession, client: AsyncMock) -> Any:
        await _queued_job(session)
        with patch("worker._create_google_client", return_value=client):
            await sync_calendar_events(_ctx(session), _ACCOUNT, _OWNER, "smart")
        return await _job(session, _JOB)

    async def test_it_runs_then_completes(
        self, db_session: AsyncSession, client: AsyncMock
    ) -> None:
        while_running: list[str] = []

        async def refresh(*_: Any, **__: Any) -> None:
            while_running.append((await _job(db_session, _JOB)).status)

        with patch("worker._refresh_calendar_access_roles", refresh):
            job = await self._sync(db_session, client)

        assert while_running == ["running"]
        assert (job.status, job.error_message) == ("completed", None)
        assert job.started_at is not None
        assert job.completed_at is not None

    async def _synced_calendar(self, session: AsyncSession) -> None:
        await session.execute(
            text("""
                INSERT INTO calendars (id, user_id, name, color, created_at,
                                       updated_at, google_calendar_id,
                                       is_synced_to_google)
                VALUES (gen_random_uuid(), :user_id, 'c', '#FF0000', now(), now(),
                        'c@example.com', true)
            """),
            {"user_id": _OWNER},
        )

    async def test_a_sync_cancelled_while_running_stays_cancelled(
        self, db_session: AsyncSession, client: AsyncMock
    ) -> None:
        await self._synced_calendar(db_session)

        async def cancel(*_: Any, **__: Any) -> None:
            await SyncJobRepository(await db_session.connection()).update_status(
                job_id=_JOB, status="cancelled"
            )
            await db_session.commit()

        sync_calendar = AsyncMock()
        with (
            patch("worker._refresh_calendar_access_roles", cancel),
            patch("worker._sync_calendar_inbound", sync_calendar),
        ):
            job = await self._sync(db_session, client)

        assert job.status == "cancelled"
        sync_calendar.assert_not_called()

    async def test_a_calendar_that_failed_is_reported(
        self, db_session: AsyncSession, client: AsyncMock
    ) -> None:
        await self._synced_calendar(db_session)
        with (
            patch("worker._refresh_calendar_access_roles"),
            patch("worker._sync_calendar_inbound", side_effect=RuntimeError("gone")),
        ):
            job = await self._sync(db_session, client)

        assert (job.status, job.error_message) == (
            "completed",
            "1 calendar could not be synced",
        )

    async def test_a_failed_sync_is_failed(
        self, db_session: AsyncSession, client: AsyncMock
    ) -> None:
        with patch(
            "worker._refresh_calendar_access_roles", side_effect=RuntimeError("revoked")
        ):
            job = await self._sync(db_session, client)

        assert (job.status, job.error_message) == ("failed", "revoked")
