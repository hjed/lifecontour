"""Fixtures shared by the tasks domain's service integration tests.

Both service test files — creation and the status lifecycle — assemble the same
service over real adapters. It lives here rather than being copied per file.

This conftest is scoped to ``tests/integration/tasks/``, because only the
service tests construct a service. Fixtures whose consumers also sit under
``api/`` and ``mcp/`` (``task_repository``, ``task_anchors``,
``journal_repository``, ``user_settings_repository``) stay in the root
integration conftest, which is the only one those three directories share.
"""

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.adapters.sql.contact_repository import SqlContactRepository
from app.core.journal.adapters.sql.calendar_info_repository import (
    SqlCalendarInfoRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.services.task_read_service import TaskReadService
from app.core.tasks.services.task_service import TaskService
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher


@pytest_asyncio.fixture
async def service(
    async_connection: AsyncConnection,
    task_repository: SqlTaskRepository,
    journal_repository: SqlJournalRepository,
    user_settings_repository: SqlUserSettingsRepository,
) -> TaskService:
    """The service over real adapters on the test's single connection.

    The publisher is the **real** ``OutboxEventPublisher`` on that same
    connection, because that is the whole point of it here: the outbox row and
    the task row have to be written by one transaction, and a double would prove
    nothing about whether they are.
    """
    return TaskService(
        task_repo=task_repository,
        task_list_repo=SqlTaskListRepository(async_connection),
        journal_repo=journal_repository,
        series_repo=SqlJournalSeriesRepository(async_connection),
        contact_repo=SqlContactRepository(async_connection),
        date_resolver=JournalDateResolver(user_settings_repo=user_settings_repository),
        event_publisher=OutboxEventPublisher(async_connection),
    )


@pytest_asyncio.fixture
async def read_service(
    async_connection: AsyncConnection,
    task_repository: SqlTaskRepository,
    journal_repository: SqlJournalRepository,
    user_settings_repository: SqlUserSettingsRepository,
) -> TaskReadService:
    """The read service over real adapters on the test's single connection.

    No publisher and no transaction: this one reads, so there is nothing for
    either to do. It shares the ``task_repository`` fixture with ``service`` so
    a test can write through one and read back through the other on the same
    connection.
    """
    return TaskReadService(
        task_repo=task_repository,
        journal_repo=journal_repository,
        contact_repo=SqlContactRepository(async_connection),
        calendar_info_repo=SqlCalendarInfoRepository(async_connection),
        task_list_repo=SqlTaskListRepository(async_connection),
        date_resolver=JournalDateResolver(user_settings_repo=user_settings_repository),
    )
