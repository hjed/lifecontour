"""Migration round-trip and CHECK tests for 0152 (a task that did not recur).

- upgrade ``0151 -> 0152`` adds ``tasks.stopped_series_name``, empty on a task
  stored before it;
- downgrade ``0152 -> 0151`` removes it, and refuses while any task has one;
- only a done task may carry a name.

The migration tests run against an isolated throwaway database so the shared
session DB is untouched.
"""

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.migration_helpers import RunAlembic, columns, execute
from tests.integration.tasks.task_seeding import USER_ID

pytestmark = pytest.mark.integration

_COLUMN = "stopped_series_name"
_INSERT_LIST = """
    INSERT INTO task_lists (user_id, name, position)
    VALUES (:owner, 'Chores', 0)
    RETURNING id
"""
_INSERT_DONE_TASK = """
    INSERT INTO tasks (user_id, text, task_list_id, position, status, closed_at)
    VALUES (:owner, 'Water the plants', :list_id, 0, 'done', now())
    RETURNING id
"""
_STOP = """
    UPDATE tasks SET stopped_series_name = 'Weekly review' WHERE id = :id
    RETURNING stopped_series_name
"""
_READ = "SELECT stopped_series_name FROM tasks WHERE id = :id"
_LEAVE_DONE = text(
    """
    UPDATE tasks
    SET status = CAST(:status AS VARCHAR),
        closed_at = CASE
            WHEN CAST(:status AS VARCHAR) = 'not_done' THEN NULL ELSE now()
        END
    WHERE id = :id
    """
)


async def _seed_done_task(url: str) -> int:
    list_id = await execute(url, _INSERT_LIST, {"owner": USER_ID})
    task_id: int = await execute(
        url, _INSERT_DONE_TASK, {"owner": USER_ID, "list_id": list_id}
    )
    return task_id


@pytest.mark.slow
class TestStoppedSeriesMigration:
    """0152 adds the marker without touching an existing task."""

    async def test_upgrade_adds_the_column_and_downgrade_removes_it(
        self, throwaway_database: URL, run_alembic: RunAlembic
    ) -> None:
        url = throwaway_database.render_as_string(hide_password=False)
        run_alembic(url, "upgrade", "0151")
        assert _COLUMN not in await columns(url, "tasks")
        task_id = await _seed_done_task(url)

        run_alembic(url, "upgrade", "0152")
        assert _COLUMN in await columns(url, "tasks")
        assert await execute(url, _READ, {"id": task_id}) is None

        run_alembic(url, "downgrade", "0151")
        assert _COLUMN not in await columns(url, "tasks")

        run_alembic(url, "upgrade", "0152")
        assert _COLUMN in await columns(url, "tasks")

    async def test_downgrade_is_refused_while_a_task_has_a_name(
        self, throwaway_database: URL, run_alembic: RunAlembic
    ) -> None:
        url = throwaway_database.render_as_string(hide_password=False)
        run_alembic(url, "upgrade", "0152")
        task_id = await _seed_done_task(url)
        await execute(url, _STOP, {"id": task_id})

        with pytest.raises(RuntimeError, match="cannot be downgraded"):
            run_alembic(url, "downgrade", "0151")

        assert await execute(url, _READ, {"id": task_id}) == "Weekly review"


@pytest_asyncio.fixture
async def stopped_task_id(async_connection: AsyncConnection) -> int:
    """A done task that stopped at the end of its series."""
    list_id = (
        await async_connection.execute(text(_INSERT_LIST), {"owner": USER_ID})
    ).scalar_one()
    task_id: int = (
        await async_connection.execute(
            text(_INSERT_DONE_TASK), {"owner": USER_ID, "list_id": list_id}
        )
    ).scalar_one()
    stored = await async_connection.execute(text(_STOP), {"id": task_id})
    assert stored.scalar_one() == "Weekly review"
    return task_id


class TestOnlyADoneTaskStopped:
    """The table refuses a name on a task that is not done."""

    @pytest.mark.parametrize("status", ["not_done", "cancelled"])
    async def test_leaving_done_with_a_name_is_refused(
        self, async_connection: AsyncConnection, stopped_task_id: int, status: str
    ) -> None:
        params = {"id": stopped_task_id, "status": status}

        with pytest.raises(IntegrityError) as exc:
            await async_connection.execute(_LEAVE_DONE, params)

        assert "ck_tasks_stopped_series_only_when_done" in str(exc.value)
