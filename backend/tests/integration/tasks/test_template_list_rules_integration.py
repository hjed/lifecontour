"""Integration tests: a template holds no work, against real PostgreSQL.

The unit tests pin where each task write asks the list's rule. These prove what
the database is left holding after the refusals that reach it by another route
than a plain task edit — a create, a move onto the template, a delete, which
refuses *after* its statement, and a reorder of the list — and that a template
has no place among the lists its owner reorders.
"""

from collections.abc import Awaitable, Callable

import pytest
from core_shared.models.tasks import TaskListIsTemplateError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.services.task_read_service import TaskReadService
from app.core.tasks.services.task_service import TaskService
from tests.integration.tasks.task_seeding import (
    USER_ID,
    SeededTemplate,
    count,
    create_list_task,
    seed_task_list_id,
    seed_template,
    task_state,
)
from tests.task_list_service_factory import build_task_list_service

pytestmark = pytest.mark.integration

_COUNT_TASKS = "SELECT COUNT(*) FROM tasks"
_COUNT_OUTBOX = "SELECT COUNT(*) FROM outbox_events"

Write = Callable[[TaskService, SeededTemplate, int, AsyncConnection], Awaitable[object]]


async def _create(
    service: TaskService, template: SeededTemplate, _: int, tx: AsyncConnection
) -> object:
    return await service.create_list_task(
        user_id=USER_ID,
        task_list_id=template.task_list_id,
        text="pack the stove",
        transaction=tx,
    )


async def _move_onto(
    service: TaskService, template: SeededTemplate, task_id: int, tx: AsyncConnection
) -> object:
    return await service.move_to_list(
        user_id=USER_ID,
        task_id=task_id,
        task_list_id=template.task_list_id,
        transaction=tx,
    )


async def _delete(
    service: TaskService, template: SeededTemplate, _: int, tx: AsyncConnection
) -> object:
    await service.delete_task(user_id=USER_ID, task_id=template.task_id, transaction=tx)
    return None


async def _reorder(
    service: TaskService, template: SeededTemplate, _: int, tx: AsyncConnection
) -> object:
    return await service.reorder_list_tasks(
        user_id=USER_ID,
        task_list_id=template.task_list_id,
        task_ids=[template.task_id],
        transaction=tx,
    )


async def _stored_list_order(conn: AsyncConnection) -> list[int]:
    """Every list the user has, templates included, top to bottom."""
    result = await conn.execute(
        text("SELECT id FROM task_lists WHERE user_id = :user_id ORDER BY position"),
        {"user_id": USER_ID},
    )
    return [int(row.id) for row in result]


class TestATemplateRefusesTaskWrites:
    @pytest.mark.parametrize("write", [_create, _move_onto, _delete, _reorder])
    async def test_the_write_is_refused_and_leaves_everything_as_it_was(
        self, write: Write, service: TaskService, async_connection: AsyncConnection
    ) -> None:
        template = await seed_template(async_connection)
        ordinary_id = await seed_task_list_id(async_connection)
        task_id = await create_list_task(async_connection, task_list_id=ordinary_id)

        async def stored() -> tuple[object, ...]:
            return (
                await task_state(async_connection, template.task_id),
                await task_state(async_connection, task_id),
                await count(async_connection, _COUNT_TASKS, {}),
                await count(async_connection, _COUNT_OUTBOX, {}),
            )

        before = await stored()

        with pytest.raises(TaskListIsTemplateError) as refused:
            await write(service, template, task_id, async_connection)

        assert refused.value.task_list_id == template.task_list_id
        assert await stored() == before


class TestATemplatesTasksAreNotWork:
    async def test_they_are_not_on_the_dashboard(
        self, read_service: TaskReadService, async_connection: AsyncConnection
    ) -> None:
        await seed_template(async_connection)

        upcoming = await read_service.read_models_for_upcoming_window(USER_ID)

        assert upcoming.tasks == ()


class TestReorderingAroundATemplate:
    async def test_the_index_and_the_answer_leave_the_template_out(
        self, async_connection: AsyncConnection
    ) -> None:
        first_id = await seed_task_list_id(async_connection)
        template = await seed_template(async_connection)
        second_id = await seed_task_list_id(async_connection)
        third_id = await seed_task_list_id(async_connection)

        answer = await build_task_list_service(async_connection).move_task_list(
            user_id=USER_ID,
            task_list_id=third_id,
            index=1,
            transaction=async_connection,
        )

        assert [each.id for each in answer] == [first_id, third_id, second_id]
        assert await _stored_list_order(async_connection) == [
            first_id,
            template.task_list_id,
            third_id,
            second_id,
        ]

    async def test_moving_the_template_itself_is_refused_and_moves_nothing(
        self, async_connection: AsyncConnection
    ) -> None:
        await seed_task_list_id(async_connection)
        template = await seed_template(async_connection)
        before = await _stored_list_order(async_connection)

        with pytest.raises(TaskListIsTemplateError):
            await build_task_list_service(async_connection).move_task_list(
                user_id=USER_ID,
                task_list_id=template.task_list_id,
                index=0,
                transaction=async_connection,
            )

        assert await _stored_list_order(async_connection) == before
