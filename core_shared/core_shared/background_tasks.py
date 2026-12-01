"""Background asyncio tasks whose failure is logged the moment it happens.

A task created with ``asyncio.create_task`` that raises keeps its exception to
itself until someone awaits it — for a long-running consumer or loop that is
usually shutdown, so the process runs degraded with nothing in the logs.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

from core_shared.logging import get_logger

logger = get_logger(__name__)


def start_logged_task[T](
    coro: Coroutine[Any, Any, T], task_name: str
) -> asyncio.Task[T]:
    """Start ``coro`` as a task that logs an error naming it if it raises."""
    task = asyncio.create_task(coro, name=task_name)

    def log_failure(done: asyncio.Task[T]) -> None:
        if done.cancelled():
            return
        exc = done.exception()
        if exc is not None:
            logger.error(
                "Background task failed",
                task_name=task_name,
                error_type=type(exc).__name__,
                error=str(exc),
                exc_info=exc,
            )

    task.add_done_callback(log_failure)
    return task
