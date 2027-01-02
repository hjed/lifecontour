"""Every task-list-by-id and task-template-by-id route refuses another user's
list, and the table of those routes is checked against the app itself.

The same guard ``test_journal_ownership.py`` keeps for ``{journal_id}`` routes,
which cannot see these. A template's id is a list id, so both share one table.
Each route is driven against a second
user's *real* list — an absent id would pass a query that forgot its owner
filter — and must answer 404, leak nothing of the list, and leave its row
exactly as it was, so a write that happened and *then* answered 404 cannot pass
either.

Adding such a route fails :class:`TestTaskListOwnershipCoverageIsComplete`
until it is listed in ``CROSS_USER_REQUESTS`` (or in ``COVERED_ELSEWHERE`` with
its reason).
"""

import json
from dataclasses import dataclass
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.infrastructure.config import Settings
from app.main import create_app
from tests.integration.tasks.task_seeding import (
    OTHER_USER_ID,
    create_journal,
    seed_task_list,
    seed_template_list,
)

pytestmark = pytest.mark.integration

OTHER_NAME = "Their Private List"
LIST_ROUTE = "/api/task-lists/{list_id}"
TEMPLATE_ROUTE = "/api/task-templates/{template_id}"


@dataclass(frozen=True)
class CrossUserRequest:
    """One request made against another user's list.

    ``route`` is the mounted path template verbatim, so the coverage tests can
    compare this table against the app's own routes.
    """

    method: str
    route: str
    body: dict[str, Any] | None = None

    @property
    def names_a_template(self) -> bool:
        return self.route.startswith(TEMPLATE_ROUTE)

    def path(self, list_id: int) -> str:
        return self.route.format(list_id=list_id, template_id=list_id)

    def filled_body(self, list_id: int) -> dict[str, Any] | None:
        if self.body is None:
            return None
        filled: dict[str, Any] = json.loads(
            json.dumps(self.body).replace("{list_id}", str(list_id))
        )
        return filled


CROSS_USER_REQUESTS: tuple[CrossUserRequest, ...] = (
    CrossUserRequest("GET", LIST_ROUTE),
    CrossUserRequest(
        "PATCH",
        LIST_ROUTE,
        {
            "data": {
                "type": "task-lists",
                "id": "{list_id}",
                "attributes": {"name": "Hijacked", "icon": None},
            }
        },
    ),
    # A valid index, so the refusal can only come from the ownership check.
    CrossUserRequest(
        "POST",
        LIST_ROUTE + "/move",
        body={"data": {"type": "task-list-moves", "attributes": {"index": 0}}},
    ),
    # The foreign list is active, so an unarchive that skipped the ownership
    # check would answer 200 as a no-op rather than 404: still caught.
    CrossUserRequest("POST", LIST_ROUTE + "/archive"),
    CrossUserRequest("POST", LIST_ROUTE + "/unarchive"),
    # A delete that skipped the ownership check would remove the row; the row
    # is asserted unchanged below, so a 404 *after* deleting cannot pass.
    CrossUserRequest("DELETE", LIST_ROUTE),
    # The foreign list has no history rows, so this exercises the live-row
    # fallback; the owner-on-the-rows branch is driven in
    # ``test_task_list_history_endpoints.py``.
    CrossUserRequest("GET", LIST_ROUTE + "/history"),
    # A valid body, so the refusal can only come from the ownership check. That
    # no task was written on the foreign list is asserted in
    # ``test_list_task_create_endpoints.py``.
    CrossUserRequest(
        "POST",
        LIST_ROUTE + "/tasks",
        body={"data": {"type": "tasks", "attributes": {"text": "Hijacked"}}},
    ),
    # The reads of a list's tasks. The repository answers an unowned list as an
    # empty one, so without the service's list check these would be 200s;
    # ``test_task_list_tasks_endpoints.py`` also seeds the foreign list's tasks
    # and asserts none of them leaks.
    CrossUserRequest("GET", LIST_ROUTE + "/tasks"),
    CrossUserRequest("GET", LIST_ROUTE + "/tasks/completed"),
    CrossUserRequest("GET", TEMPLATE_ROUTE),
)

# ``(method, route)`` -> why its ownership is asserted somewhere else instead.
COVERED_ELSEWHERE: dict[tuple[str, str], str] = {}


def _mounted_list_id_routes(app: Any) -> set[tuple[str, str]]:
    """Every ``(method, path)`` the app serves that names a list or a template."""
    return {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if "{list_id}" in path or path.startswith(TEMPLATE_ROUTE)
        for method in operations
        if method.upper() not in {"HEAD", "OPTIONS"}
    }


_SNAPSHOT = text("SELECT * FROM task_lists WHERE id = :list_id")


async def _snapshot(connection: AsyncConnection, list_id: int) -> dict[str, Any]:
    row = (await connection.execute(_SNAPSHOT, {"list_id": list_id})).one()
    return dict(row._mapping)


@pytest_asyncio.fixture
async def foreign_list_id(async_connection: AsyncConnection) -> int:
    foreign = await seed_task_list(async_connection, OTHER_NAME, user_id=OTHER_USER_ID)
    assert foreign.id is not None
    return foreign.id


@pytest_asyncio.fixture
async def foreign_template_id(async_connection: AsyncConnection) -> int:
    foreign = await seed_template_list(
        async_connection, OTHER_NAME, user_id=OTHER_USER_ID
    )
    assert foreign.id is not None
    return foreign.id


class TestTaskListOwnershipIsEnforced:
    @pytest.mark.parametrize(
        "request_spec",
        CROSS_USER_REQUESTS,
        ids=lambda spec: f"{spec.method} {spec.route}",
    )
    async def test_another_users_list_reads_as_an_absent_one(
        self,
        request_spec: CrossUserRequest,
        authenticated_client: AsyncClient,
        async_connection: AsyncConnection,
        foreign_list_id: int,
        foreign_template_id: int,
    ) -> None:
        foreign_id, code = (
            (foreign_template_id, "TASK_TEMPLATE_NOT_FOUND")
            if request_spec.names_a_template
            else (foreign_list_id, "TASK_LIST_NOT_FOUND")
        )
        before = await _snapshot(async_connection, foreign_id)

        response = await authenticated_client.request(
            request_spec.method,
            request_spec.path(foreign_id),
            json=request_spec.filled_body(foreign_id),
        )

        assert response.status_code == 404, (
            f"{request_spec.method} {request_spec.route} answered "
            f"{response.status_code} for another user's list: {response.text[:400]}"
        )
        assert response.json()["errors"][0]["code"] == code
        assert OTHER_NAME not in response.text
        assert await _snapshot(async_connection, foreign_id) == before

    async def test_your_journal_cannot_be_associated_with_their_list(
        self,
        authenticated_client: AsyncClient,
        async_connection: AsyncConnection,
        foreign_list_id: int,
    ) -> None:
        """A journal you own is no key to somebody else's list: the list is
        refused as absent before the journal is considered."""
        yours = await create_journal(SqlJournalRepository(async_connection))
        before = await _snapshot(async_connection, foreign_list_id)

        response = await authenticated_client.patch(
            LIST_ROUTE.format(list_id=foreign_list_id),
            json={
                "data": {
                    "type": "task-lists",
                    "id": str(foreign_list_id),
                    "attributes": {"associated_journal_id": yours},
                }
            },
        )

        assert response.status_code == 404
        assert response.json()["errors"][0]["code"] == "TASK_LIST_NOT_FOUND"
        assert await _snapshot(async_connection, foreign_list_id) == before


class TestTaskListOwnershipCoverageIsComplete:
    """The route table is checked against the app, not against memory."""

    def test_every_list_id_route_is_covered_by_an_ownership_test(
        self, test_settings: Settings
    ) -> None:
        mounted = _mounted_list_id_routes(create_app(settings=test_settings))
        tested = {(spec.method, spec.route) for spec in CROSS_USER_REQUESTS}
        uncovered = mounted - tested - set(COVERED_ELSEWHERE)

        assert not uncovered, (
            "these list-by-id operations have no ownership test: "
            f"{sorted(uncovered)}. Add each to CROSS_USER_REQUESTS, or to "
            "COVERED_ELSEWHERE with the reason it does not belong there."
        )

    def test_the_table_does_not_name_routes_the_app_does_not_serve(
        self, test_settings: Settings
    ) -> None:
        """A renamed or deleted route must not leave a test passing vacuously."""
        mounted = _mounted_list_id_routes(create_app(settings=test_settings))

        stale_requests = {
            (spec.method, spec.route)
            for spec in CROSS_USER_REQUESTS
            if (spec.method, spec.route) not in mounted
        }
        stale_exemptions = set(COVERED_ELSEWHERE) - mounted

        assert not stale_requests, f"no longer served: {sorted(stale_requests)}"
        assert not stale_exemptions, f"no longer served: {sorted(stale_exemptions)}"
