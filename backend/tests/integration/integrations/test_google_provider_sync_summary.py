"""The Google status counts every sync, and every sync that left something behind."""

from datetime import UTC, datetime

import pytest
from core_shared.repositories import SyncJobRepository
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.integrations.registry.google_provider import GoogleIntegrationProvider

pytestmark = pytest.mark.asyncio

_USER = "sync-summary-user"


async def _record(
    conn: AsyncConnection,
    job_id: str,
    status: str,
    *,
    hour: int,
    error: str | None = None,
    user_id: str = _USER,
    source: str = "google",
) -> None:
    repo = SyncJobRepository(conn)
    await repo.create(
        job_id=job_id, user_id=user_id, integration_source=source, sync_type="smart"
    )
    await repo.update_status(
        job_id=job_id,
        status=status,
        completed_at=datetime(2026, 1, 1, hour, tzinfo=UTC),
        error_message=error,
    )


async def test_a_sync_that_could_not_send_a_contact_counts_as_an_error(
    clean_database: AsyncConnection,
) -> None:
    await _record(clean_database, "clean", "completed", hour=1)
    await _record(
        clean_database,
        "partial",
        "completed",
        hour=2,
        error="3 contacts could not be sent to Google",
    )
    await _record(clean_database, "failed", "failed", hour=3, error="revoked")
    await _record(clean_database, "running", "running", hour=4)
    await _record(clean_database, "other", "failed", hour=5, user_id="someone-else")
    await _record(clean_database, "immich", "failed", hour=6, source="immich")

    info = await GoogleIntegrationProvider().get_integration_info(_USER, clean_database)

    assert info.sync_summary.sync_count == 2
    assert info.sync_summary.error_count == 2
    assert info.sync_summary.last_sync_time == datetime(2026, 1, 1, 2, tzinfo=UTC)
