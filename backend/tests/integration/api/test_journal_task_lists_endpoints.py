"""Integration tests for reading a journal's lists over REST.

``GET /api/journals/{journal_id}/task-lists`` answers every list associated
with the journal — active first, then archived — each with its open tasks in
manual order and its open and completed counts. Another user's journal is
refused exactly as a missing one. The journal's own task groups are unchanged.
"""

from datetime import date
from typing import Any

import pytest
from core_shared.models.tasks import TaskIcon, TaskStatus
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.common.identifiers import INT32_MAX
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from tests.integration.tasks.task_seeding import (
    ARCHIVED_AT,
    OTHER_USER_ID,
    create_journal,
    create_list_task,
    seed_task_list,
)

pytestmark = pytest.mark.integration

LONG_PAST = date(2000, 1, 1)


def _path(journal_id: int | str) -> str:
    return f"/api/journals/{journal_id}/task-lists"


def _error(response: Response) -> dict[str, Any]:
    (error,) = response.json()["errors"]
    first: dict[str, Any] = error
    return first


class TestAJournalsLists:
    async def test_answers_each_list_with_its_open_tasks_and_counts(
        self,
        authenticated_client: AsyncClient,
        async_connection: AsyncConnection,
        journal_repository: SqlJournalRepository,
    ) -> None:
        journal_id = await create_journal(journal_repository, title="The trip")
        old_kit = await seed_task_list(
            async_connection,
            "Old kit",
            archived_at=ARCHIVED_AT,
            associated_journal_id=journal_id,
        )
        packing = await seed_task_list(
            async_connection,
            "Packing",
            icon=TaskIcon.PACKAGE,
            associated_journal_id=journal_id,
        )
        await seed_task_list(async_connection, "Unassociated")
        assert old_kit.id is not None and packing.id is not None
        second = await create_list_task(
            async_connection, task_list_id=packing.id, position=2, text="tent"
        )
        first = await create_list_task(
            async_connection,
            task_list_id=packing.id,
            position=1,
            due_date=LONG_PAST,
            text="head torch",
        )
        for status in (TaskStatus.DONE, TaskStatus.CANCELLED):
            await create_list_task(
                async_connection, task_list_id=packing.id, status=status
            )
        await create_list_task(
            async_connection, task_list_id=old_kit.id, status=TaskStatus.DONE
        )

        response = await authenticated_client.get(_path(journal_id))

        assert response.status_code == 200
        body = response.json()
        assert body["meta"] == {"total": 2}
        assert [row["id"] for row in body["data"]] == [str(packing.id), str(old_kit.id)]
        packing_row, old_kit_row = body["data"]
        assert packing_row["type"] == "task-lists"
        assert packing_row["links"]["self"].endswith(f"/api/task-lists/{packing.id}")
        attributes = packing_row["attributes"]
        assert attributes["name"] == "Packing"
        assert attributes["icon"] == "package"
        assert attributes["archived"] is False
        assert attributes["associated_journal_id"] == journal_id
        assert attributes["associated_journal"]["title"] == "The trip"
        assert attributes["open_task_count"] == 2
        assert attributes["completed_task_count"] == 2
        assert [task["id"] for task in attributes["open_tasks"]] == [
            str(first),
            str(second),
        ]
        torch = attributes["open_tasks"][0]["attributes"]
        assert torch["text"] == "head torch"
        assert torch["overdue"] is True
        assert torch["task_list"]["name"] == "Packing"
        assert old_kit_row["attributes"]["archived"] is True
        assert old_kit_row["attributes"]["open_tasks"] == []
        assert old_kit_row["attributes"]["open_task_count"] == 0
        assert old_kit_row["attributes"]["completed_task_count"] == 1

    async def test_a_journal_without_lists_answers_none(
        self,
        authenticated_client: AsyncClient,
        journal_repository: SqlJournalRepository,
    ) -> None:
        journal_id = await create_journal(journal_repository)

        response = await authenticated_client.get(_path(journal_id))

        assert response.status_code == 200
        assert response.json() == {"data": [], "meta": {"total": 0}}

    async def test_the_journals_task_groups_still_hold_its_list_tasks(
        self,
        authenticated_client: AsyncClient,
        async_connection: AsyncConnection,
        journal_repository: SqlJournalRepository,
    ) -> None:
        """This read is additive: a list task due in the journal stays in the
        journal's ``due`` group."""
        journal_id = await create_journal(journal_repository, days_offset=5)
        packing = await seed_task_list(
            async_connection, "Packing", associated_journal_id=journal_id
        )
        assert packing.id is not None
        task_id = await create_list_task(
            async_connection, task_list_id=packing.id, due_journal_id=journal_id
        )

        lists = await authenticated_client.get(_path(journal_id))
        groups = await authenticated_client.get(f"/api/journals/{journal_id}/tasks")

        assert lists.json()["data"][0]["attributes"]["open_tasks"][0]["id"] == str(
            task_id
        )
        assert groups.json()["meta"]["groups"]["due"] == [task_id]


class TestRefusals:
    @pytest.mark.parametrize("journal_id", ["abc", "0", str(INT32_MAX + 1)])
    async def test_a_bad_journal_id_is_a_400(
        self, authenticated_client: AsyncClient, journal_id: str
    ) -> None:
        response = await authenticated_client.get(_path(journal_id))

        assert response.status_code == 400

    async def test_an_unknown_journal_is_a_404(
        self, authenticated_client: AsyncClient
    ) -> None:
        response = await authenticated_client.get(_path(999_999))

        assert response.status_code == 404
        assert _error(response)["code"] == "JOURNAL_NOT_FOUND"


class TestAnotherUsersJournal:
    async def test_reads_exactly_as_a_missing_journal_and_leaks_nothing(
        self,
        authenticated_client: AsyncClient,
        async_connection: AsyncConnection,
        journal_repository: SqlJournalRepository,
    ) -> None:
        """A real journal of theirs, holding a list of theirs with a task,
        answers the 404 an unknown id does, naming neither."""
        their_journal = await create_journal(
            journal_repository, title="Their trip", user_id=OTHER_USER_ID
        )
        their_list = await seed_task_list(
            async_connection,
            "Their packing",
            user_id=OTHER_USER_ID,
            associated_journal_id=their_journal,
        )
        assert their_list.id is not None
        await create_list_task(
            async_connection,
            task_list_id=their_list.id,
            user_id=OTHER_USER_ID,
            text="their secret errand",
        )

        foreign = await authenticated_client.get(_path(their_journal))
        absent = await authenticated_client.get(_path(999_999))

        assert foreign.status_code == absent.status_code == 404
        assert _error(foreign)["code"] == _error(absent)["code"]
        assert "secret errand" not in foreign.text
        assert "Their packing" not in foreign.text
