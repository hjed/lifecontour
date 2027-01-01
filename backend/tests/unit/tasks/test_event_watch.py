"""When a write to an event reaches the recurring tasks due in it."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from core_shared.models.history import Provenance

from app.core.tasks.services.task_event_cancellation_service import (
    EventWatch,
    TaskEventCancellationService,
)

EVENT = 7
LIVE = {EVENT}
CANCELLED: set[int] = set()


def _watch(before: set[int], after: set[int]) -> tuple[EventWatch, AsyncMock]:
    cancellation = AsyncMock(spec=TaskEventCancellationService)
    cancellation.waiting_repo = AsyncMock()
    cancellation.waiting_repo.find_live_journals.return_value = after
    watch = EventWatch(
        cancellation=cancellation,
        series_ids=[uuid4()],
        journal_ids=[EVENT],
        live_before=before,
        user_id="user-1",
        transaction=AsyncMock(),
        source=Provenance.UI,
        changed_by="ui",
    )
    return watch, cancellation


@pytest.mark.parametrize("state", [LIVE, CANCELLED])
async def test_a_write_that_keeps_the_state_touches_no_task(state: set[int]) -> None:
    watch, cancellation = _watch(before=state, after=state)

    await watch.settle()

    cancellation.settle.assert_not_awaited()


@pytest.mark.parametrize(
    ("before", "after", "newly_cancelled"),
    [(LIVE, CANCELLED, LIVE), (CANCELLED, LIVE, set())],
)
async def test_entering_or_leaving_cancelled_settles_the_series(
    before: set[int], after: set[int], newly_cancelled: set[int]
) -> None:
    watch, cancellation = _watch(before=before, after=after)

    await watch.settle()

    cancellation.settle.assert_awaited_once()
    settled = cancellation.settle.await_args.kwargs
    assert settled["cancelled_journal_ids"] == newly_cancelled
