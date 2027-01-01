"""Integration tests: the working-list and task routes, met with a template.

A template is a pattern rather than work, so the routes that read working lists
answer it as a missing list, and the routes that would put a task on it answer
**409** ``TASK_LIST_IS_TEMPLATE``. The rules themselves are proved in
``tests/integration/tasks/test_template_list_rules_integration.py``; this file
is about what reaches the client.
"""

from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.tasks.task_seeding import (
    SeededTemplate,
    create_list_task,
    seed_task_list_id,
    seed_template,
)

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def template(async_connection: AsyncConnection) -> SeededTemplate:
    return await seed_template(async_connection)


def _body(resource_type: str, **attributes: object) -> dict[str, Any]:
    return {"data": {"type": resource_type, "attributes": attributes}}


def _assert_refused(response: Response, status: int, code: str) -> None:
    assert response.status_code == status
    (error,) = response.json()["errors"]
    assert error["code"] == code


class TestReadingATemplateAsAWorkingList:
    @pytest.mark.parametrize("path", ["", "/tasks", "/tasks/completed"])
    async def test_it_is_not_found(
        self, authenticated_client: AsyncClient, template: SeededTemplate, path: str
    ) -> None:
        response = await authenticated_client.get(
            f"/api/task-lists/{template.task_list_id}{path}"
        )

        _assert_refused(response, 404, "TASK_LIST_NOT_FOUND")


class TestPuttingWorkOnATemplate:
    async def test_creating_a_task_on_it_is_refused(
        self, authenticated_client: AsyncClient, template: SeededTemplate
    ) -> None:
        response = await authenticated_client.post(
            f"/api/task-lists/{template.task_list_id}/tasks",
            json=_body("tasks", text="pack the stove"),
        )

        _assert_refused(response, 409, "TASK_LIST_IS_TEMPLATE")

    async def test_moving_a_task_onto_it_is_refused(
        self,
        authenticated_client: AsyncClient,
        async_connection: AsyncConnection,
        template: SeededTemplate,
    ) -> None:
        list_id = await seed_task_list_id(async_connection)
        task_id = await create_list_task(async_connection, task_list_id=list_id)

        response = await authenticated_client.post(
            f"/api/tasks/{task_id}/move",
            json=_body("task-moves", task_list_id=template.task_list_id),
        )

        _assert_refused(response, 409, "TASK_LIST_IS_TEMPLATE")
