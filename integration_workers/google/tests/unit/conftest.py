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
