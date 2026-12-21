"""Fixtures for the Google worker's unit tests."""

from collections.abc import Awaitable, Callable, Iterator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest


@pytest.fixture
def without_push_intents() -> Iterator[None]:
    """Create people directly: a mocked session cannot answer for the intent."""

    async def create(
        _session: AsyncMock,
        client: AsyncMock,
        _contact_id: int,
        person_data: dict[str, Any],
        save_link: Callable[[dict[str, Any]], Awaitable[Any]],
        **_: Any,
    ) -> Any:
        return await save_link(await client.create_contact(person_data))

    with patch("worker.create_person_once", create):
        yield


@pytest.fixture
def without_sync_job_rows() -> Iterator[None]:
    """Skip the ``sync_jobs`` writes a mocked session cannot answer."""
    with (
        patch(
            "core_shared.tracked_enqueue.SyncJobRepository", return_value=AsyncMock()
        ),
        patch("worker.SyncJobRepository", return_value=AsyncMock()),
    ):
        yield
