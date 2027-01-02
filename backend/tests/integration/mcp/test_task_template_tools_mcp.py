"""Integration tests: the task template tools over HTTP.

The MCP half of ``tests/integration/api/test_task_template_endpoints.py``.
"""

from typing import Any

import pytest
from core_shared.models.tasks import (
    RegenerationMode,
    SeriesAttachment,
    TaskIcon,
    TaskListArchiveFilter,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from tests.integration.mcp.http_helpers import (
    extract_mcp_json_payload,
    extract_mcp_tool_error,
    sessionless_mcp_headers,
    sessionless_mcp_request,
)
from tests.integration.tasks.task_seeding import (
    ARCHIVED_AT,
    OTHER_USER_ID,
    create_contact,
    create_list_task,
    link_contact,
    seed_series,
    seed_task_list,
    seed_task_list_id,
    seed_template,
    seed_template_list,
    task_list_events,
)

pytestmark = pytest.mark.integration


async def _call(client: Any, tool: str, **arguments: Any) -> str:
    response = await client.post(
        "/mcp-server/mcp",
        json=sessionless_mcp_request(
            "tools/call", {"name": tool, "arguments": arguments}
        ),
        headers=sessionless_mcp_headers("tools/call", tool),
    )
    assert response.status_code == 200
    body: str = response.text
    return body


async def _refused(client: Any, tool: str, **arguments: Any) -> dict[str, Any]:
    return extract_mcp_tool_error(await _call(client, tool, **arguments))


async def _answered(client: Any, tool: str, **arguments: Any) -> dict[str, Any]:
    return extract_mcp_json_payload(await _call(client, tool, **arguments))


class TestGetTaskTemplate:
    async def test_it_answers_the_template_its_series_and_its_tasks(
        self, authenticated_lifespan_client: Any, clean_database: AsyncConnection
    ) -> None:
        series_id = await seed_series(clean_database, "Club meetings")
        template = await seed_template_list(
            clean_database,
            "Meeting prep",
            archived_at=ARCHIVED_AT,
            series_attachment=SeriesAttachment(
                series_id=series_id, mode=RegenerationMode.AFTER_PREVIOUS
            ),
        )
        assert template.id is not None
        task_id = await create_list_task(
            clean_database,
            task_list_id=template.id,
            text="Book the room",
            flagged=True,
            icon=TaskIcon.LUGGAGE,
        )
        await seed_task_list(clean_database, copied_from_template_id=template.id)
        contact_id = await create_contact(clean_database, first_name="Sarah")
        await link_contact(clean_database, task_id=task_id, contact_id=contact_id)

        async with authenticated_lifespan_client() as client:
            answer = await _answered(
                client, "get_task_template", template_id=template.id
            )

        assert answer.pop("created_at") is not None
        assert answer.pop("updated_at") is not None
        assert answer == {
            "id": template.id,
            "name": "Meeting prep",
            "icon": None,
            "archived": True,
            "archived_at": ARCHIVED_AT.isoformat(),
            "task_count": 1,
            "copy_count": 1,
            "attached_series": {
                "id": str(series_id),
                "name": "Club meetings",
                "regeneration_mode": "after_previous",
            },
            "tasks": [
                {
                    "id": task_id,
                    "text": "Book the room",
                    "flagged": True,
                    "icon": "luggage",
                    "contacts": [
                        {"id": contact_id, "display_name": "Sarah", "photo_url": None}
                    ],
                }
            ],
        }

    async def test_a_working_list_and_another_users_template_read_as_missing(
        self, authenticated_lifespan_client: Any, clean_database: AsyncConnection
    ) -> None:
        working_id = await seed_task_list_id(clean_database)
        theirs = await seed_template(clean_database, user_id=OTHER_USER_ID)
        missing_id = theirs.task_list_id + 1000

        async with authenticated_lifespan_client() as client:
            working, foreign, missing = [
                {
                    **refusal,
                    "message": refusal["message"].replace(str(template_id), "<id>"),
                }
                for template_id in (working_id, theirs.task_list_id, missing_id)
                for refusal in [
                    await _refused(client, "get_task_template", template_id=template_id)
                ]
            ]

        assert missing["error"] == "Not found"
        assert missing["message"] == "Task template with ID <id> not found"
        assert working == foreign == missing

    @pytest.mark.parametrize("value", [True, "1", 1.0], ids=repr)
    async def test_an_id_that_is_not_a_json_integer_is_refused(
        self, authenticated_lifespan_client: Any, value: object
    ) -> None:
        async with authenticated_lifespan_client() as client:
            response = await _call(client, "get_task_template", template_id=value)

        assert "must be a JSON integer" in response


class TestListTaskTemplates:
    async def test_it_answers_the_users_templates_for_the_filter(
        self, authenticated_lifespan_client: Any, clean_database: AsyncConnection
    ) -> None:
        trip = await seed_template(clean_database)
        retired = await seed_template_list(
            clean_database, "Retired", archived_at=ARCHIVED_AT
        )
        await seed_template_list(clean_database, user_id=OTHER_USER_ID)
        await seed_task_list_id(clean_database)

        async with authenticated_lifespan_client() as client:
            active = await _answered(client, "list_task_templates")
            archived = await _answered(
                client, "list_task_templates", archived="archived"
            )

        assert [(each["id"], each["task_count"]) for each in active["templates"]] == [
            (trip.task_list_id, 1)
        ]
        assert "tasks" not in active["templates"][0]
        assert [each["id"] for each in archived["templates"]] == [retired.id]

    async def test_none_is_an_empty_answer(
        self, authenticated_lifespan_client: Any
    ) -> None:
        async with authenticated_lifespan_client() as client:
            answer = await _answered(client, "list_task_templates")

        assert answer["templates"] == []

    async def test_an_unknown_filter_is_refused(
        self, authenticated_lifespan_client: Any
    ) -> None:
        async with authenticated_lifespan_client() as client:
            response = await _call(client, "list_task_templates", archived="sometimes")

        assert '"isError":true' in response.replace(" ", "")


class TestCreateTaskTemplate:
    async def test_it_answers_an_empty_template_that_only_the_template_listing_has(
        self, authenticated_lifespan_client: Any, clean_database: AsyncConnection
    ) -> None:
        async with authenticated_lifespan_client() as client:
            created = await _answered(
                client, "create_task_template", name="Trip checklist", icon="luggage"
            )
            listed = await _answered(client, "list_task_templates")
            working = await _answered(client, "list_task_lists", archived="all")

        assert (created["name"], created["icon"]) == ("Trip checklist", "luggage")
        assert (created["task_count"], created["copy_count"]) == (0, 0)
        assert created["attached_series"] is None
        assert listed["templates"] == [created]
        assert working["lists"] == []
        (event,) = await task_list_events(clean_database)
        assert event.payload["source"] == "mcp"
        others = await SqlTaskListRepository(clean_database).list_templates(
            OTHER_USER_ID, TaskListArchiveFilter.ALL
        )
        assert others == []

    async def test_a_blank_name_is_refused_and_creates_nothing(
        self, authenticated_lifespan_client: Any
    ) -> None:
        async with authenticated_lifespan_client() as client:
            refusal = await _refused(client, "create_task_template", name="  ")
            listed = await _answered(client, "list_task_templates", archived="all")

        assert refusal["error"] == "Task error"
        assert "name" in refusal["message"].lower()
        assert listed["templates"] == []
