"""Migration round trip for 0157 (a task the user re-dated).

It runs against an isolated throwaway database, so the shared session database is
untouched.
"""

import pytest
from sqlalchemy.engine import URL

from tests.integration.migration_helpers import RunAlembic, columns, execute
from tests.integration.tasks.task_seeding import USER_ID

pytestmark = [pytest.mark.integration, pytest.mark.slow]

_COLUMN = "redated_by_hand"
_INSERT_TASK = """
    WITH list AS (
        INSERT INTO task_lists (user_id, name, position)
        VALUES (:owner, 'Chores', 0)
        RETURNING id
    )
    INSERT INTO tasks (user_id, text, task_list_id, position)
    SELECT :owner, 'Water the plants', id, 0 FROM list
    RETURNING id
"""


async def test_a_stored_task_reads_as_not_redated_and_the_column_comes_off(
    throwaway_database: URL, run_alembic: RunAlembic
) -> None:
    url = throwaway_database.render_as_string(hide_password=False)
    run_alembic(url, "upgrade", "0156")
    assert _COLUMN not in await columns(url, "tasks")
    task_id = await execute(url, _INSERT_TASK, {"owner": USER_ID})

    run_alembic(url, "upgrade", "0157")
    read = "SELECT redated_by_hand FROM tasks WHERE id = :id"
    assert await execute(url, read, {"id": task_id}) is False

    run_alembic(url, "downgrade", "0156")
    assert _COLUMN not in await columns(url, "tasks")
