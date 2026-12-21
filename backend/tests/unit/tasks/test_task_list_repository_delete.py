"""Unit tests: which database refusals of a list delete are "busy".

The integration suite proves the refusal on the PostgreSQL it runs. Versions
before 18 report the same ``RESTRICT`` as ``23503``, which only a stub can raise
here.
"""

from unittest.mock import AsyncMock

import pytest
from core_shared.models.tasks import TaskListBusyError
from sqlalchemy.exc import DBAPIError

from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository


class _DriverError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def _repository_refused_with(sqlstate: str) -> SqlTaskListRepository:
    connection = AsyncMock()
    connection.execute.side_effect = DBAPIError("DELETE", {}, _DriverError(sqlstate))
    return SqlTaskListRepository(connection)


@pytest.mark.parametrize("sqlstate", ["55P03", "23001", "23503"])
async def test_a_held_or_still_referenced_list_is_busy(sqlstate: str) -> None:
    with pytest.raises(TaskListBusyError):
        await _repository_refused_with(sqlstate).delete(1, "user")


async def test_any_other_database_error_is_left_alone() -> None:
    with pytest.raises(DBAPIError):
        await _repository_refused_with("40P01").delete(1, "user")
