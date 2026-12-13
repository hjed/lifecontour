"""Unit tests for reading the lists associated with a journal, with their tasks.

The journal's page shows every list it holds at once, so the read is batched:
one read of the lists, one of every list's open tasks, one of the closed
counts, and one assembly over all the tasks — mentions and contacts read once
across every list. The journal is checked through the assembly's owner-scoped
journal fetch, so an unknown journal and another user's are the same 404.
"""

from __future__ import annotations

import datetime
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from core_shared.models.journals import JournalNotFoundError
from core_shared.models.tasks import AssociatedListTasks, Task, TaskList

from app.core.tasks.services.task_read_service import TaskReadService
from tests.unit.tasks.read_service_doubles import journal_repo_knowing, make_journal
from tests.unit.tasks.task_doubles import USER_ID, make_list_task

pytestmark = pytest.mark.unit

JOURNAL_ID = 7
PACKING_ID = 11
SHOPPING_ID = 12
OLD_KIT_ID = 13


def a_list(list_id: int, name: str, *, archived: bool = False) -> TaskList:
    return TaskList(
        id=list_id,
        user_id=USER_ID,
        name=name,
        position=0,
        associated_journal_id=JOURNAL_ID,
        archived_at=datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
        if archived
        else None,
    )


PACKING = a_list(PACKING_ID, "Packing")
SHOPPING = a_list(SHOPPING_ID, "Shopping")
OLD_KIT = a_list(OLD_KIT_ID, "Old kit", archived=True)


def on_list(task_id: int, list_id: int) -> Task:
    return replace(make_list_task(task_id=task_id), task_list_id=list_id)


@pytest.fixture
def task_repo() -> AsyncMock:
    repo = AsyncMock()
    repo.find_open_tasks_on_lists.return_value = {
        PACKING_ID: [on_list(3, PACKING_ID), on_list(1, PACKING_ID)],
        SHOPPING_ID: [on_list(2, SHOPPING_ID)],
    }
    repo.count_closed_tasks_by_list.return_value = {PACKING_ID: 4, OLD_KIT_ID: 5}
    repo.list_intermediate_journal_ids_for_tasks.return_value = {}
    repo.list_contact_ids_for_tasks.return_value = {}
    return repo


@pytest.fixture
def journal_repo() -> AsyncMock:
    return journal_repo_knowing({JOURNAL_ID: make_journal(JOURNAL_ID)})


@pytest.fixture(autouse=True)
def task_list_repo(mock_task_list_repo: AsyncMock) -> AsyncMock:
    mock_task_list_repo.find_associated_with_journal.return_value = [
        PACKING,
        SHOPPING,
        OLD_KIT,
    ]
    return mock_task_list_repo


async def read(read_service: TaskReadService) -> list[AssociatedListTasks]:
    return await read_service.read_lists_for_journal(USER_ID, JOURNAL_ID)


class TestEachListComesWithItsTasks:
    async def test_lists_keep_the_repository_order_with_their_tasks_in_order(
        self, read_service: TaskReadService, task_list_repo: AsyncMock
    ) -> None:
        found = await read(read_service)

        assert [entry.view.task_list for entry in found] == [PACKING, SHOPPING, OLD_KIT]
        assert [
            entry.view.associated_journal and entry.view.associated_journal.id
            for entry in found
        ] == [JOURNAL_ID] * 3
        assert [[m.task.id for m in entry.open_tasks] for entry in found] == [
            [3, 1],
            [2],
            [],
        ]
        assert found[0].open_tasks[0].task_list is not None
        assert found[0].open_tasks[0].task_list.name == "Packing"
        task_list_repo.find_associated_with_journal.assert_awaited_once_with(
            JOURNAL_ID, USER_ID
        )

    async def test_completed_counts_come_from_the_batch_and_default_to_zero(
        self, read_service: TaskReadService
    ) -> None:
        found = await read(read_service)

        assert [entry.completed_count for entry in found] == [4, 0, 5]


class TestTheReadIsBatched:
    async def test_every_collection_is_read_once_across_every_list(
        self,
        read_service: TaskReadService,
        task_repo: AsyncMock,
        task_list_repo: AsyncMock,
        settings_repo: AsyncMock,
    ) -> None:
        await read(read_service)

        list_ids = [PACKING_ID, SHOPPING_ID, OLD_KIT_ID]
        task_repo.find_open_tasks_on_lists.assert_awaited_once_with(list_ids, USER_ID)
        task_repo.count_closed_tasks_by_list.assert_awaited_once_with(list_ids, USER_ID)
        task_repo.list_intermediate_journal_ids_for_tasks.assert_awaited_once_with(
            [3, 1, 2], USER_ID
        )
        task_repo.list_contact_ids_for_tasks.assert_awaited_once_with(
            [3, 1, 2], USER_ID
        )
        task_list_repo.find_by_ids.assert_not_awaited()
        settings_repo.get_timezone.assert_awaited_once()

    async def test_a_journal_without_lists_reads_no_tasks_yet_is_still_checked(
        self,
        read_service: TaskReadService,
        task_repo: AsyncMock,
        task_list_repo: AsyncMock,
        journal_repo: AsyncMock,
    ) -> None:
        task_list_repo.find_associated_with_journal.return_value = []

        assert await read(read_service) == []

        task_repo.find_open_tasks_on_lists.assert_not_awaited()
        task_repo.count_closed_tasks_by_list.assert_not_awaited()
        task_repo.list_intermediate_journal_ids_for_tasks.assert_not_awaited()
        task_repo.list_contact_ids_for_tasks.assert_not_awaited()
        journal_repo.find_by_ids_for_user.assert_awaited_once_with(
            USER_ID, [JOURNAL_ID]
        )


class TestTheJournalMustBeTheCallers:
    async def test_an_unknown_or_foreign_journal_raises_journal_not_found(
        self, read_service: TaskReadService, task_list_repo: AsyncMock
    ) -> None:
        task_list_repo.find_associated_with_journal.return_value = []

        with pytest.raises(JournalNotFoundError):
            await read_service.read_lists_for_journal(USER_ID, JOURNAL_ID + 1)
