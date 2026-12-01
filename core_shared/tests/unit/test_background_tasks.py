"""Unit tests for start_logged_task: a background task that dies is logged when it dies."""

from __future__ import annotations

import asyncio

import pytest
from structlog.testing import capture_logs

from core_shared.background_tasks import start_logged_task


async def _settle(task: asyncio.Task[object]) -> None:
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)


class TestStartLoggedTask:
    @pytest.mark.asyncio
    async def test_task_that_raises_is_logged_with_its_name(self) -> None:
        async def crash() -> None:
            raise RuntimeError("boom")

        with capture_logs() as logs:
            task = start_logged_task(crash(), "Inbound event consumer")
            await _settle(task)

        assert logs == [
            {
                "event": "Background task failed",
                "log_level": "error",
                "task_name": "Inbound event consumer",
                "error_type": "RuntimeError",
                "error": "boom",
                "exc_info": task.exception(),
            }
        ]

    @pytest.mark.asyncio
    async def test_cancelled_task_is_not_logged(self) -> None:
        with capture_logs() as logs:
            task = start_logged_task(asyncio.sleep(60), "Outbox relay")
            await asyncio.sleep(0)
            task.cancel()
            await _settle(task)

        assert logs == []

    @pytest.mark.asyncio
    async def test_task_that_returns_is_not_logged_and_keeps_its_result(
        self,
    ) -> None:
        async def finish() -> int:
            return 7

        with capture_logs() as logs:
            task = start_logged_task(finish(), "Attendance transition")
            await _settle(task)

        assert logs == []
        assert task.result() == 7
