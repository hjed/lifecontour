"""Integration tests: the task template endpoints, as a client meets them.

The rules are proved in ``test_task_template_read_service_integration.py``, and
another user's template in ``test_task_list_ownership.py``; this file is about
the shape of each answer and refusal.
"""

from typing import Any

import pytest
from core_shared.models.tasks import (
    RegenerationMode,
    SeriesAttachment,
    TaskIcon,
    TaskListArchiveFilter,
)
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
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

TEMPLATES = "/api/task-templates"


class TestReadingOneTemplate:
    async def test_it_answers_the_template_its_series_and_its_tasks(
        self, authenticated_client: AsyncClient, async_connection: AsyncConnection
    ) -> None:
        series_id = await seed_series(async_connection, "Club meetings")
        template = await seed_template_list(
            async_connection,
            "Meeting prep",
            icon=TaskIcon.LUGGAGE,
            archived_at=ARCHIVED_AT,
            series_attachment=SeriesAttachment(
                series_id=series_id, mode=RegenerationMode.EACH_JOURNAL
            ),
        )
        assert template.id is not None
        task_id = await create_list_task(
            async_connection,
            task_list_id=template.id,
            text="Book the room",
            flagged=True,
            icon=TaskIcon.LUGGAGE,
        )
        await seed_task_list(async_connection, copied_from_template_id=template.id)
        contact_id = await create_contact(async_connection, first_name="Sarah")
        await link_contact(async_connection, task_id=task_id, contact_id=contact_id)

        response = await authenticated_client.get(f"{TEMPLATES}/{template.id}")

        assert response.status_code == 200
        data = response.json()["data"]
        assert (data["type"], data["id"]) == ("task-templates", str(template.id))
        assert data["links"]["self"].endswith(f"{TEMPLATES}/{template.id}")
        attributes = data["attributes"]
        assert attributes.pop("created_at") is not None
        assert attributes.pop("updated_at") is not None
        assert attributes == {
            "name": "Meeting prep",
            "icon": "luggage",
            "archived": True,
            "archived_at": ARCHIVED_AT.isoformat().replace("+00:00", "Z"),
            "task_count": 1,
            "copy_count": 1,
            "attached_series": {
                "id": str(series_id),
                "name": "Club meetings",
                "regeneration_mode": "each_journal",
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

    async def test_a_working_list_is_not_found(
        self, authenticated_client: AsyncClient, async_connection: AsyncConnection
    ) -> None:
        list_id = await seed_task_list_id(async_connection)

        response = await authenticated_client.get(f"{TEMPLATES}/{list_id}")

        assert response.status_code == 404
        (error,) = response.json()["errors"]
        assert error["code"] == "TASK_TEMPLATE_NOT_FOUND"

    @pytest.mark.parametrize("template_id", ["0", "2147483648", "packing"])
    async def test_an_id_out_of_range_is_refused(
        self, authenticated_client: AsyncClient, template_id: str
    ) -> None:
        response = await authenticated_client.get(f"{TEMPLATES}/{template_id}")

        assert response.status_code == 400


class TestListingTemplates:
    async def test_it_answers_your_active_templates_without_their_tasks(
        self, authenticated_client: AsyncClient, async_connection: AsyncConnection
    ) -> None:
        template = await seed_template(async_connection)
        await seed_template_list(async_connection, archived_at=ARCHIVED_AT)
        await seed_template_list(async_connection, user_id=OTHER_USER_ID)
        await seed_task_list_id(async_connection)

        response = await authenticated_client.get(TEMPLATES)

        assert response.status_code == 200
        (listed,) = response.json()["data"]
        assert listed["type"] == "task-templates"
        assert listed["id"] == str(template.task_list_id)
        assert listed["links"]["self"].endswith(f"{TEMPLATES}/{listed['id']}")
        assert set(listed["attributes"]) == {
            "name",
            "icon",
            "archived",
            "archived_at",
            "task_count",
            "copy_count",
            "attached_series",
            "created_at",
            "updated_at",
        }
        assert listed["attributes"]["task_count"] == 1

    async def test_archived_ones_are_listed_on_request(
        self, authenticated_client: AsyncClient, async_connection: AsyncConnection
    ) -> None:
        await seed_template_list(async_connection, "Trip")
        await seed_template_list(async_connection, "Retired", archived_at=ARCHIVED_AT)

        response = await authenticated_client.get(f"{TEMPLATES}?archived=archived")

        assert [each["attributes"]["name"] for each in response.json()["data"]] == [
            "Retired"
        ]

    async def test_none_is_an_empty_answer(
        self, authenticated_client: AsyncClient
    ) -> None:
        response = await authenticated_client.get(TEMPLATES)

        assert response.status_code == 200
        assert response.json()["data"] == []

    async def test_an_unknown_filter_is_refused(
        self, authenticated_client: AsyncClient
    ) -> None:
        response = await authenticated_client.get(f"{TEMPLATES}?archived=sometimes")

        assert response.status_code == 400
        assert response.json()["errors"][0]["code"] == "VALIDATION_ERROR"


def _create_body(**attributes: object) -> dict[str, Any]:
    return {"data": {"type": "task-templates", "attributes": attributes}}


class TestCreatingATemplate:
    async def test_it_answers_an_empty_template_that_only_the_template_listing_has(
        self, authenticated_client: AsyncClient, async_connection: AsyncConnection
    ) -> None:
        response = await authenticated_client.post(
            TEMPLATES, json=_create_body(name="Trip checklist", icon="luggage")
        )

        assert response.status_code == 201
        created = response.json()["data"]
        assert created["attributes"]["name"] == "Trip checklist"
        assert created["attributes"]["icon"] == "luggage"
        assert created["attributes"]["task_count"] == 0
        assert created["attributes"]["copy_count"] == 0
        assert created["attributes"]["attached_series"] is None
        listed = (await authenticated_client.get(TEMPLATES)).json()["data"]
        assert listed == [created]
        working = await authenticated_client.get("/api/task-lists?archived=all")
        assert working.json()["data"] == []
        (event,) = await task_list_events(async_connection)
        assert event.payload["source"] == "ui"
        others = await SqlTaskListRepository(async_connection).list_templates(
            OTHER_USER_ID, TaskListArchiveFilter.ALL
        )
        assert others == []

    @pytest.mark.parametrize(
        ("attributes", "code"),
        [
            ({"name": "   "}, "TASK_VALIDATION_ERROR"),
            ({"name": "x" * 201}, "TASK_VALIDATION_ERROR"),
            ({}, "VALIDATION_ERROR"),
            ({"name": "Trip", "icon": "spaceship"}, "VALIDATION_ERROR"),
            ({"name": "Trip", "kind": "ordinary"}, "VALIDATION_ERROR"),
        ],
        ids=["blank name", "long name", "no name", "unknown icon", "extra attribute"],
    )
    async def test_a_bad_body_is_refused_and_creates_nothing(
        self,
        authenticated_client: AsyncClient,
        attributes: dict[str, str],
        code: str,
    ) -> None:
        response = await authenticated_client.post(
            TEMPLATES, json=_create_body(**attributes)
        )

        assert response.status_code == 400
        assert response.json()["errors"][0]["code"] == code
        listed = await authenticated_client.get(f"{TEMPLATES}?archived=all")
        assert listed.json()["data"] == []

    async def test_another_resource_type_is_refused(
        self, authenticated_client: AsyncClient
    ) -> None:
        response = await authenticated_client.post(
            TEMPLATES,
            json={"data": {"type": "task-lists", "attributes": {"name": "Trip"}}},
        )

        assert response.status_code == 400
