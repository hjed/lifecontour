"""Integration tests: reading templates back, against real PostgreSQL."""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from core_shared.models.tasks import (
    AttachedSeries,
    RegenerationMode,
    SeriesAttachment,
    TaskContactRef,
    TaskIcon,
    TaskListKind,
    TaskTemplateNotFoundError,
    TemplateTask,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.adapters.sql.contact_repository import SqlContactRepository
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.services.task_template_read_service import TaskTemplateReadService
from tests.integration.tasks.task_seeding import (
    ARCHIVED_AT,
    OTHER_USER_ID,
    USER_ID,
    create_contact,
    create_list_task,
    link_contact,
    seed_series,
    seed_task_list,
    seed_template,
)

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def templates(async_connection: AsyncConnection) -> TaskTemplateReadService:
    return TaskTemplateReadService(
        task_list_repo=SqlTaskListRepository(async_connection),
        task_repo=SqlTaskRepository(async_connection),
        contact_repo=SqlContactRepository(async_connection),
        series_repo=SqlJournalSeriesRepository(async_connection),
    )


async def _template_id(conn: AsyncConnection, **fields: object) -> int:
    template = await seed_task_list(
        conn,
        "Trip checklist",
        kind=TaskListKind.TEMPLATE,
        **fields,  # type: ignore[arg-type]
    )
    assert template.id is not None
    return template.id


class TestReadingATemplate:
    async def test_its_tasks_come_in_order_with_their_marks_and_contacts(
        self, templates: TaskTemplateReadService, async_connection: AsyncConnection
    ) -> None:
        template_id = await _template_id(async_connection)
        second = await create_list_task(
            async_connection, task_list_id=template_id, position=1, text="Book the hut"
        )
        first = await create_list_task(
            async_connection,
            task_list_id=template_id,
            position=0,
            text="Pack the stove",
            flagged=True,
            icon=TaskIcon.LUGGAGE,
        )
        sarah = await create_contact(async_connection, first_name="Sarah")
        ben = await create_contact(async_connection, first_name="Ben")
        linked_at = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)
        await link_contact(
            async_connection, task_id=second, contact_id=ben, linked_at=linked_at
        )
        await link_contact(
            async_connection,
            task_id=second,
            contact_id=sarah,
            linked_at=linked_at + timedelta(days=1),
        )

        read = await templates.read_template(USER_ID, template_id)

        assert read.view.template.id == template_id
        assert read.view.task_count == 2
        assert read.tasks == (
            TemplateTask(
                id=first,
                text="Pack the stove",
                flagged=True,
                icon=TaskIcon.LUGGAGE,
                contacts=(),
            ),
            TemplateTask(
                id=second,
                text="Book the hut",
                flagged=False,
                icon=None,
                contacts=(
                    TaskContactRef(id=ben, display_name="Ben", photo_url=None),
                    TaskContactRef(id=sarah, display_name="Sarah", photo_url=None),
                ),
            ),
        )

    async def test_it_names_the_series_it_is_attached_to(
        self, templates: TaskTemplateReadService, async_connection: AsyncConnection
    ) -> None:
        series_id = await seed_series(async_connection, "Club meetings")
        template_id = await _template_id(
            async_connection,
            series_attachment=SeriesAttachment(
                series_id=series_id, mode=RegenerationMode.AFTER_PREVIOUS
            ),
        )

        read = await templates.read_template(USER_ID, template_id)

        assert read.view.attached_series == AttachedSeries(
            id=series_id, name="Club meetings", mode=RegenerationMode.AFTER_PREVIOUS
        )

    async def test_it_counts_every_copy_made_of_it(
        self, templates: TaskTemplateReadService, async_connection: AsyncConnection
    ) -> None:
        template_id = await _template_id(async_connection)
        other_template_id = await _template_id(async_connection)
        for copied_from, kind, archived_at in (
            (template_id, TaskListKind.ORDINARY, None),
            (template_id, TaskListKind.INSTANCE, ARCHIVED_AT),
            (other_template_id, TaskListKind.INSTANCE, None),
        ):
            await seed_task_list(
                async_connection,
                kind=kind,
                copied_from_template_id=copied_from,
                archived_at=archived_at,
            )
        await seed_task_list(
            async_connection,
            user_id=OTHER_USER_ID,
            copied_from_template_id=template_id,
        )

        read = await templates.read_template(USER_ID, template_id)

        assert read.view.copy_count == 2

    async def test_an_archived_template_with_nothing_on_it_is_readable(
        self, templates: TaskTemplateReadService, async_connection: AsyncConnection
    ) -> None:
        template_id = await _template_id(async_connection, archived_at=ARCHIVED_AT)

        read = await templates.read_template(USER_ID, template_id)

        assert read.view.template.is_archived
        assert (read.view.task_count, read.view.copy_count) == (0, 0)
        assert read.view.attached_series is None
        assert read.tasks == ()


class TestWhatIsNotATemplateOfYours:
    @pytest.mark.parametrize("kind", [TaskListKind.ORDINARY, TaskListKind.INSTANCE])
    async def test_a_working_list_is_not_found(
        self,
        templates: TaskTemplateReadService,
        async_connection: AsyncConnection,
        kind: TaskListKind,
    ) -> None:
        working = await seed_task_list(async_connection, kind=kind)
        assert working.id is not None

        with pytest.raises(TaskTemplateNotFoundError):
            await templates.read_template(USER_ID, working.id)

    async def test_another_users_template_reads_as_a_missing_one(
        self, templates: TaskTemplateReadService, async_connection: AsyncConnection
    ) -> None:
        theirs = await seed_template(async_connection, user_id=OTHER_USER_ID)

        with pytest.raises(TaskTemplateNotFoundError) as foreign:
            await templates.read_template(USER_ID, theirs.task_list_id)
        with pytest.raises(TaskTemplateNotFoundError) as missing:
            await templates.read_template(USER_ID, theirs.task_list_id + 1000)

        assert str(foreign.value) == str(missing.value).replace(
            str(theirs.task_list_id + 1000), str(theirs.task_list_id)
        )
