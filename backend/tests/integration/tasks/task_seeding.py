"""Shared seeding helpers and fixtures for the task integration tests.

Every file that exercises task *creation* — the service, the endpoint and the
MCP tool — needs the same starting position: a journal to anchor to, a
future-dated journal to be due in, a contact to link, and a row count to assert
against. They live here rather than being copied per file.

Journals are created through ``SqlJournalRepository`` so the anchors are real
journal rows; contacts are inserted directly because the contact domain's own
creation path is irrelevant to what these tests assert.

The matching *fixtures* — ``journal_repository``, ``user_settings_repository``
and ``task_anchors`` — live in ``tests/integration/conftest.py`` instead. Their
consumers sit in three different directories (``tasks/``, ``api/``, ``mcp/``)
whose only shared conftest is that one, and pytest discovers fixtures by
inheritance; importing them into each module instead trips ruff's F811 at every
test that names one as a parameter.
"""

import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from core_shared.models.history import Provenance
from core_shared.models.journals import EventDateRange, Journal
from core_shared.models.journals.event_state import EventState
from core_shared.models.tasks import (
    SeriesAttachment,
    TaskIcon,
    TaskList,
    TaskListKind,
    TaskRecurrence,
    TaskStatus,
)
from dishka import AsyncContainer, Provider, Scope, make_async_container, provide
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.contacts.adapters.sql.contact_repository import SqlContactRepository
from app.core.history.adapters.sql.field_history_repository import (
    SqlFieldHistoryRepository,
)
from app.core.history.models import FieldHistoryEntry
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import (
    SqlTaskRepository,
    recurrence_columns,
)
from app.core.tasks.adapters.sql.waiting_task_repository import SqlWaitingTaskRepository
from app.core.tasks.models.task_list_events import TASK_LIST_EVENT_TYPES
from app.core.tasks.services.recurring_task_copier import RecurringTaskCopier
from app.core.tasks.services.task_event_cancellation_service import (
    TaskEventCancellationService,
    task_event_cancellation_on,
)
from app.core.tasks.services.task_service import TaskService
from app.infrastructure.di.contacts import ContactProvider
from app.infrastructure.di.infrastructure import InfrastructureProvider
from app.infrastructure.di.integrations import IntegrationProvider
from app.infrastructure.di.journal import JournalProvider
from app.infrastructure.di.settings import SettingsProvider
from app.infrastructure.di.tasks import TaskProvider
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from tests.integration.contact_seeding import TEST_USER_ID, seed_contact
from tests.task_event_inventory import task_event_types

USER_ID = TEST_USER_ID
# A second, unrelated owner. Owner scoping is only worth asserting against real
# rows belonging to someone else, never against a merely absent id.
OTHER_USER_ID = "other-user-456"

COUNT_TASKS = "SELECT COUNT(*) FROM tasks WHERE user_id = :user_id"
COUNT_CONTACT_LINKS = "SELECT COUNT(*) FROM task_contacts"
COUNT_CONTACT_LINKS_FOR_TASK = (
    "SELECT COUNT(*) FROM task_contacts WHERE task_id = :task_id"
)
COUNT_INTERMEDIATE_JOURNALS = "SELECT COUNT(*) FROM task_intermediate_journals"

# Built here rather than inside the seeding functions, whose ``text`` keyword
# argument — the task's own text — would otherwise shadow ``sqlalchemy.text``.
#
# Both inserts stamp ``closed_at`` from the status, as ``SqlTaskRepository.save``
# does: ``ck_tasks_closed_at_matches_status`` refuses a closed task without one.
_CLOSED_AT_FROM_STATUS = (
    "CASE WHEN CAST(:status AS VARCHAR) = 'not_done' THEN NULL ELSE now() END"
)
_INSERT_TASK = text(f"""
    INSERT INTO tasks (
        user_id, text, status, creating_journal_id, due_journal_id, closed_at
    )
    VALUES (
        :user_id, :text, :status, :creating_journal_id, :due_journal_id,
        {_CLOSED_AT_FROM_STATUS}
    )
    RETURNING id
""")
# A list task is seeded as a row for the reason ``create_task`` gives, and so
# a test can choose its position, anchors and status directly.
_INSERT_LIST_TASK = text(f"""
    INSERT INTO tasks (
        user_id, text, status, task_list_id, position,
        creating_journal_id, due_journal_id, due_date, flagged, icon, closed_at,
        recurrence_mode, recurrence_interval_count, recurrence_interval_unit,
        recurrence_series_id, recurrence_of_task_id
    )
    VALUES (
        :user_id, :text, :status, :task_list_id, :position,
        :creating_journal_id, :due_journal_id, :due_date, :flagged, :icon,
        {_CLOSED_AT_FROM_STATUS},
        :recurrence_mode, :recurrence_interval_count, :recurrence_interval_unit,
        :recurrence_series_id, :recurrence_of_task_id
    )
    RETURNING id
""")
_INSERT_SERIES = text("""
    INSERT INTO journal_series (user_id, name)
    VALUES (:user_id, :name)
    RETURNING id
""")
_INSERT_INTERMEDIATE = text("""
    INSERT INTO task_intermediate_journals (task_id, journal_id)
    VALUES (:task_id, :journal_id)
""")
_INSERT_CONTACT_LINK = text("""
    INSERT INTO task_contacts (task_id, contact_id, created_at)
    VALUES (:task_id, :contact_id, COALESCE(:linked_at, now()))
""")
_INSERT_CALENDAR = text("""
    INSERT INTO calendars (user_id, name, color)
    VALUES (:user_id, 'Task fixtures', '#FF5733')
    RETURNING id
""")
_INSERT_CALENDAR_INFO = text("""
    INSERT INTO journal_calendar_info (journal_id, calendar_id, is_all_day, event_state)
    VALUES (:journal_id, :calendar_id, false, :event_state)
""")
_DELETE_CONTACT = text("DELETE FROM contacts WHERE id = :contact_id")
_DELETE_JOURNAL = text("DELETE FROM journals WHERE id = :journal_id")
_SELECT_CONTACT_LINKS = text(
    "SELECT contact_id FROM task_contacts WHERE task_id = :task_id ORDER BY contact_id"
)

# Midday UTC on 1 January 2020 — long past in every timezone, and a *different
# local date* in the two zones the surface tests use: 02:00 on the 2nd in
# Kiritimati (+14), 01:00 on the 1st in Midway (-11). The pair is 25 hours
# apart, so no instant is ever the same date in both, which is what lets a
# timezone assertion be made without reading a clock.
FIXED_PAST_INSTANT = datetime(2020, 1, 1, 12, 0, tzinfo=UTC)


async def create_journal(
    journal_repository: SqlJournalRepository,
    *,
    title: str = "Anchor Journal",
    days_offset: int = 0,
    start: datetime | None = None,
    end: datetime | None = None,
    user_id: str = USER_ID,
) -> int:
    """Create a journal and return its id.

    ``days_offset`` places the journal relative to the real clock, which is what
    a test asserting "a future journal is accepted" wants. Pass ``start``
    instead when the assertion is about a *date*: a date cannot be anchored on a
    moving instant, so the timezone-boundary tests fix theirs.

    ``end`` defaults to an hour after the start, which is what nearly every
    fixture wants. Pass it only for a **multi-day** journal, where the gap
    between the two is the point: the daily summary matches a day's journals by
    *overlap*, so a trip that began before the day and ends after it is one of
    that day's journals though it starts on neither.
    """
    start = (
        start if start is not None else datetime.now(UTC) + timedelta(days=days_offset)
    )
    journal = await journal_repository.save(
        Journal(
            user_id=user_id,
            title=title,
            content="content",
            event_date_range=EventDateRange(
                start=start, end=end if end is not None else start + timedelta(hours=1)
            ),
        )
    )
    assert journal.id is not None
    return journal.id


async def create_task(
    conn: AsyncConnection,
    *,
    creating_journal_id: int,
    due_journal_id: int,
    text: str = "print the permit",
    status: TaskStatus = TaskStatus.NOT_DONE,
    user_id: str = USER_ID,
) -> int:
    """Insert a task directly and return its id.

    Deliberately not routed through ``TaskService``: the creation path can only
    produce a *not-done* task due in a *future* journal, and the anchor-integrity
    tests need the states a task reaches later in its life — done, cancelled, or
    due in a journal that has since passed. Those are legitimate rows the guard
    must still refuse to delete around, so they are seeded as rows.
    """
    task_id = (
        await conn.execute(
            _INSERT_TASK,
            {
                "user_id": user_id,
                "text": text,
                "status": status.value,
                "creating_journal_id": creating_journal_id,
                "due_journal_id": due_journal_id,
            },
        )
    ).scalar_one()
    return int(task_id)


async def create_list_task(
    conn: AsyncConnection,
    *,
    task_list_id: int,
    position: int = 0,
    creating_journal_id: int | None = None,
    due_journal_id: int | None = None,
    due_date: date | None = None,
    flagged: bool = False,
    icon: TaskIcon | None = None,
    text: str = "pack the head torch",
    status: TaskStatus = TaskStatus.NOT_DONE,
    user_id: str = USER_ID,
    recurrence: TaskRecurrence | None = None,
    recurrence_of_task_id: int | None = None,
) -> int:
    """Insert a task on a list directly and return its id.

    A row rather than a service call, so a test can seed any shape the table
    allows — a chosen position, either anchor, a closed task — without driving
    the writes that would produce it. The table's CHECKs still apply, so only a
    shape the product allows can be seeded.
    """
    task_id = (
        await conn.execute(
            _INSERT_LIST_TASK,
            {
                "user_id": user_id,
                "text": text,
                "status": status.value,
                "task_list_id": task_list_id,
                "position": position,
                "creating_journal_id": creating_journal_id,
                "due_journal_id": due_journal_id,
                "due_date": due_date,
                "flagged": flagged,
                "icon": None if icon is None else icon.value,
                **recurrence_columns(recurrence),
                "recurrence_of_task_id": recurrence_of_task_id,
            },
        )
    ).scalar_one()
    return int(task_id)


async def seed_series(
    conn: AsyncConnection, name: str = "Weekly review", *, user_id: str = USER_ID
) -> UUID:
    """Insert a journal series directly and return its id.

    Only a task's recurrence refers to it here, so its journals do not matter.
    """
    series_id: UUID = (
        await conn.execute(_INSERT_SERIES, {"user_id": user_id, "name": name})
    ).scalar_one()
    return series_id


async def link_intermediate_journal(
    conn: AsyncConnection, *, task_id: int, journal_id: int
) -> None:
    """Link a journal to a task as an intermediate journal."""
    await conn.execute(
        _INSERT_INTERMEDIATE, {"task_id": task_id, "journal_id": journal_id}
    )


async def link_contact(
    conn: AsyncConnection,
    *,
    task_id: int,
    contact_id: int,
    linked_at: datetime | None = None,
) -> None:
    """Link a contact to a task by inserting the row directly.

    Used to establish a *starting position* — a task that already has a link —
    without driving the surface under test through it, which would make the
    arrangement part of what is being asserted.
    """
    await conn.execute(
        _INSERT_CONTACT_LINK,
        {"task_id": task_id, "contact_id": contact_id, "linked_at": linked_at},
    )


async def linked_contact_ids(conn: AsyncConnection, task_id: int) -> list[int]:
    """The contact ids linked to ``task_id``, read straight from the table."""
    result = await conn.execute(_SELECT_CONTACT_LINKS, {"task_id": task_id})
    return [int(row[0]) for row in result.fetchall()]


async def delete_contact(conn: AsyncConnection, contact_id: int) -> None:
    """Delete a contact row, letting the schema's cascades do whatever they do."""
    await conn.execute(_DELETE_CONTACT, {"contact_id": contact_id})


async def delete_journal(conn: AsyncConnection, journal_id: int) -> None:
    """Delete a journal row, letting the schema's constraints do whatever they do.

    Deliberately not routed through ``JournalService``, which runs the anchor
    delete guard: the tests that use this are about what the *schema* does to a
    task's links — the ``ON DELETE CASCADE`` on an intermediate link against the
    ``ON DELETE RESTRICT`` on an anchor — so the guard would answer before the
    constraint could.
    """
    await conn.execute(_DELETE_JOURNAL, {"journal_id": journal_id})


async def mark_journal_as_event(
    conn: AsyncConnection,
    journal_id: int,
    *,
    event_state: EventState = EventState.CONFIRMED,
    user_id: str = USER_ID,
) -> None:
    """Give a journal the EVENT type in ``event_state``.

    A journal is an event because a ``journal_calendar_info`` row exists for it,
    and that row needs a real calendar to point at — so one is created here per
    call rather than shared, which keeps each test's rows its own.

    Inserted directly rather than through ``SqlCalendarInfoRepository.save``
    because that path also seeds an external-event link and its sync metadata,
    none of which the lapse rule reads. What is being arranged is a journal in a
    given event state, and the shortest arrangement is the clearest one.
    """
    calendar_id = (
        await conn.execute(_INSERT_CALENDAR, {"user_id": user_id})
    ).scalar_one()
    await conn.execute(
        _INSERT_CALENDAR_INFO,
        {
            "journal_id": journal_id,
            "calendar_id": calendar_id,
            "event_state": event_state.value,
        },
    )


async def create_contact(
    conn: AsyncConnection, *, first_name: str = "Sarah", user_id: str = USER_ID
) -> int:
    """Create a contact owned by ``user_id`` and return its id."""
    return await seed_contact(conn, first_name=first_name, user_id=user_id)


async def count(conn: AsyncConnection, sql: str, params: dict[str, int | str]) -> int:
    """Run a counting query and return the count."""
    return int((await conn.execute(text(sql), params)).scalar_one())


@dataclass(frozen=True)
class TaskEventRow:
    """One ``outbox_events`` row published by the tasks domain, decoded."""

    event_id: str
    event_type: str
    aggregate_id: int
    payload: dict[str, Any]
    occurred_at: datetime


# Matched against the inventory of the tasks events module rather than a type
# prefix: list events (``TaskListCreated``) also begin "Task", and a list's id
# can equal a task's, so a prefix match would hand task assertions list rows.
_SELECT_TASK_EVENTS = text("""
    SELECT event_id, event_type, aggregate_id, event_data, occurred_at
    FROM outbox_events
    WHERE event_type = ANY(:event_types)
    ORDER BY occurred_at, id
""")


def _decode_events(rows: Any) -> list[TaskEventRow]:
    return [
        TaskEventRow(
            event_id=str(row.event_id),
            event_type=str(row.event_type),
            aggregate_id=int(row.aggregate_id),
            payload=json.loads(row.event_data),
            occurred_at=row.occurred_at,
        )
        for row in rows
    ]


async def task_events(
    conn: AsyncConnection, *, task_id: int | None = None
) -> list[TaskEventRow]:
    """Every task domain event in the outbox, oldest first.

    Read straight from the table rather than through the publisher, for the same
    reason the link helpers bypass the repository: a test asserting the service
    wrote a row should not read it back through the port it wrote through.

    ``event_data`` is decoded here because the column is ``TEXT`` — the payload
    reaches its consumers as JSON, and a test that compared Python objects would
    not be testing what the projection will actually see.
    """
    rows = await conn.execute(
        _SELECT_TASK_EVENTS, {"event_types": sorted(task_event_types())}
    )
    events = _decode_events(rows)
    if task_id is None:
        return events
    return [event for event in events if event.aggregate_id == task_id]


async def task_list_events(
    conn: AsyncConnection, *, task_list_id: int | None = None
) -> list[TaskEventRow]:
    """Every task list domain event in the outbox, oldest first.

    The list counterpart of :func:`task_events`, read the same way and for the
    same reasons.
    """
    rows = await conn.execute(
        _SELECT_TASK_EVENTS, {"event_types": sorted(TASK_LIST_EVENT_TYPES)}
    )
    events = _decode_events(rows)
    if task_list_id is None:
        return events
    return [event for event in events if event.aggregate_id == task_list_id]


async def stored_positions(conn: AsyncConnection, ids: list[int]) -> list[int | None]:
    """Each task's stored list position, in the order the ids are given.

    For the reorder tests, which assert where every task sits and that a
    refused reorder moved none of them.
    """
    rows = (
        await conn.execute(
            text("SELECT id, position FROM tasks WHERE id = ANY(:ids)"), {"ids": ids}
        )
    ).all()
    by_id = {int(row.id): row.position for row in rows}
    return [by_id[task_id] for task_id in ids]


async def stored_status(conn: AsyncConnection, task_id: int) -> str:
    """The status column as the database holds it, bypassing every layer above."""
    return str(
        (
            await conn.execute(
                text("SELECT status FROM tasks WHERE id = :task_id"),
                {"task_id": task_id},
            )
        ).scalar_one()
    )


async def stored_updated_at(conn: AsyncConnection, task_id: int) -> datetime:
    """The ``updated_at`` column as the database holds it.

    **Only meaningful after ``backdate_updated_at``.** Comparing this against a
    value the same transaction produced proves nothing — see that function for
    why. Read it to check a backdated timestamp either survived a no-op or was
    overwritten by a real write; do not use it to compare two readings taken
    inside one test without backdating between them.
    """
    stored: datetime = (
        await conn.execute(
            text("SELECT updated_at FROM tasks WHERE id = :task_id"),
            {"task_id": task_id},
        )
    ).scalar_one()
    return stored


async def stored_closed_at(conn: AsyncConnection, task_id: int) -> datetime | None:
    """The ``closed_at`` column as the database holds it.

    Not on the entity: it only orders a list's closed tasks. Like
    ``stored_updated_at`` it is only meaningful after ``backdate_closed_at``,
    because ``now()`` is the same value for the whole test transaction.
    """
    stored: datetime | None = (
        await conn.execute(
            text("SELECT closed_at FROM tasks WHERE id = :task_id"),
            {"task_id": task_id},
        )
    ).scalar_one()
    return stored


async def backdate_closed_at(
    conn: AsyncConnection, task_id: int, moved_to: datetime = FIXED_PAST_INSTANT
) -> datetime:
    """Move a closed task's ``closed_at`` to ``moved_to`` and return it.

    The close-order counterpart of ``backdate_updated_at``: it gives each closed
    task a close time ``now()`` cannot produce, so an order or a re-stamp is
    observable inside one transaction.
    """
    await conn.execute(
        text("UPDATE tasks SET closed_at = :moved_to WHERE id = :task_id"),
        {"moved_to": moved_to, "task_id": task_id},
    )
    return moved_to


async def stored_text(conn: AsyncConnection, task_id: int) -> str:
    """The text column as the database holds it, bypassing every layer above."""
    return str(
        (
            await conn.execute(
                text("SELECT text FROM tasks WHERE id = :task_id"),
                {"task_id": task_id},
            )
        ).scalar_one()
    )


async def stored_marks(conn: AsyncConnection, task_id: int) -> tuple[bool, str | None]:
    """The ``flagged`` and ``icon`` columns as the database holds them."""
    row = (
        await conn.execute(
            text("SELECT flagged, icon FROM tasks WHERE id = :task_id"),
            {"task_id": task_id},
        )
    ).one()
    return bool(row.flagged), row.icon


async def stored_due_date(conn: AsyncConnection, task_id: int) -> date | None:
    """The ``due_date`` column as the database holds it."""
    due_date: date | None = (
        await conn.execute(
            text("SELECT due_date FROM tasks WHERE id = :task_id"),
            {"task_id": task_id},
        )
    ).scalar_one()
    return due_date


async def stored_membership(
    conn: AsyncConnection, task_id: int
) -> tuple[int | None, int | None]:
    """The ``task_list_id`` and ``position`` columns as the database holds them."""
    row = (
        await conn.execute(
            text("SELECT task_list_id, position FROM tasks WHERE id = :task_id"),
            {"task_id": task_id},
        )
    ).one()
    return row.task_list_id, row.position


async def mark_task(
    conn: AsyncConnection, task_id: int, *, flagged: bool, icon: str | None
) -> None:
    """Give a seeded task a flag and an icon directly, below every layer."""
    await conn.execute(
        text("UPDATE tasks SET flagged = :flagged, icon = :icon WHERE id = :task_id"),
        {"task_id": task_id, "flagged": flagged, "icon": icon},
    )


async def backdate_updated_at(conn: AsyncConnection, task_id: int) -> datetime:
    """Move a task's ``updated_at`` into the past, and return where it was put.

    **A no-op test needs this to mean anything.** PostgreSQL's ``now()`` is
    ``transaction_timestamp()`` — constant for a whole transaction — and the
    integration fixture runs each test inside one. So the ``DEFAULT now()`` the
    seed row was inserted with and the ``updated_at = now()`` an update writes
    are the *identical* value, and "``updated_at`` did not move" holds whether
    or not a write happened. Review caught exactly that: the assertion passed
    against a service with the no-op short-circuit deleted.

    Backdating breaks the tie. The stored timestamp is now something ``now()``
    cannot produce, so a write that did happen is visible as a change and a
    write that did not is visible as this value surviving.
    """
    moved_to = FIXED_PAST_INSTANT
    await conn.execute(
        text("UPDATE tasks SET updated_at = :moved_to WHERE id = :task_id"),
        {"moved_to": moved_to, "task_id": task_id},
    )
    return moved_to


async def task_exists(conn: AsyncConnection, task_id: int) -> bool:
    """Whether a task row is still there at all.

    Distinct from ``stored_status`` and ``stored_text``, which both assume the
    row exists and raise if it does not: a deletion test needs to ask the
    question rather than trip over the answer.
    """
    return (
        await conn.execute(
            text("SELECT 1 FROM tasks WHERE id = :task_id"), {"task_id": task_id}
        )
    ).scalar_one_or_none() is not None


async def stored_anchors(conn: AsyncConnection, task_id: int) -> tuple[int, int]:
    """The task's two anchor columns as ``(creating, due)``, straight from the row.

    Read from the database rather than from a returned entity, so a test can
    tell a persisted anchor change from one that only exists in memory — and,
    for the creating anchor, prove that nothing wrote to it at all. The same
    read serves the other direction: an assertion that a task was *not* touched
    by somebody else's cascade covers the columns that cascade could plausibly
    have reached, rather than only the row's continued existence.
    """
    row = (
        await conn.execute(
            text(
                "SELECT creating_journal_id, due_journal_id "
                "FROM tasks WHERE id = :task_id"
            ),
            {"task_id": task_id},
        )
    ).one()
    return int(row.creating_journal_id), int(row.due_journal_id)


async def _stored_anchor_ids(
    conn: AsyncConnection, task_id: int
) -> tuple[int | None, int | None]:
    """The two anchor columns as ``(creating, due)``, either one absent.

    :func:`stored_anchors` narrows both to ``int`` for the journal-only suites;
    :func:`task_state` must also describe a task on a list, which may hold
    neither.
    """
    row = (
        await conn.execute(
            text(
                "SELECT creating_journal_id, due_journal_id "
                "FROM tasks WHERE id = :task_id"
            ),
            {"task_id": task_id},
        )
    ).one()
    return row.creating_journal_id, row.due_journal_id


async def intermediate_journal_ids(conn: AsyncConnection, task_id: int) -> list[int]:
    """The task's intermediate-journal links, oldest first, straight from the table.

    The repository has a method for this, but a test asserting that the *service*
    wrote a link should not read it back through the same port it wrote through.
    """
    rows = await conn.execute(
        text(
            "SELECT journal_id FROM task_intermediate_journals "
            "WHERE task_id = :task_id ORDER BY created_at, journal_id"
        ),
        {"task_id": task_id},
    )
    return [int(row.journal_id) for row in rows]


def recurring_copier_on(
    connection: AsyncConnection,
    *,
    task_repo: type[SqlTaskRepository] = SqlTaskRepository,
    journal_repo: type[SqlJournalRepository] = SqlJournalRepository,
) -> RecurringTaskCopier:
    """A ``RecurringTaskCopier`` over real adapters on ``connection``."""
    return RecurringTaskCopier(
        task_repo=task_repo(connection),
        journal_repo=journal_repo(connection),
        series_repo=SqlJournalSeriesRepository(connection),
        waiting_repo=SqlWaitingTaskRepository(connection),
        contact_repo=SqlContactRepository(connection),
        date_resolver=JournalDateResolver(SqlUserSettingsRepository(connection)),
        event_publisher=OutboxEventPublisher(connection),
    )


def cancellation_service_on(
    connection: AsyncConnection,
) -> TaskEventCancellationService:
    """A ``TaskEventCancellationService`` over real adapters on ``connection``."""
    return task_event_cancellation_on(connection, OutboxEventPublisher(connection))


def service_on(
    connection: AsyncConnection,
    user_settings_repository: SqlUserSettingsRepository,
    repo: type[SqlTaskRepository] = SqlTaskRepository,
    journal_repo: type[SqlJournalRepository] = SqlJournalRepository,
    task_list_repo: type[SqlTaskListRepository] = SqlTaskListRepository,
) -> TaskService:
    """A ``TaskService`` over real adapters on ``connection``.

    The ``service`` fixture is bound to the test's single savepoint connection;
    the concurrency tests need one service per real connection, which is the
    only way two units of work can overlap. ``repo`` and ``journal_repo`` let a
    test substitute a repository subclass that observes or signals from inside
    the call — the journal one because the retarget's *journal* locks are now
    what it takes first, so that is where a lock-ordering test has to listen.
    ``task_list_repo`` likewise, for a move, which takes its lists first.
    """
    return TaskService(
        task_repo=repo(connection),
        task_list_repo=task_list_repo(connection),
        journal_repo=journal_repo(connection),
        recurring_copier=recurring_copier_on(
            connection, task_repo=repo, journal_repo=journal_repo
        ),
        contact_repo=SqlContactRepository(connection),
        date_resolver=JournalDateResolver(user_settings_repo=user_settings_repository),
        event_publisher=OutboxEventPublisher(connection),
    )


@asynccontextmanager
async def committed_task(
    async_engine: AsyncEngine,
    *,
    journal_offsets: Sequence[int] = (7,),
    status: TaskStatus = TaskStatus.NOT_DONE,
    creating_index: int = 0,
) -> AsyncIterator[tuple[str, int, list[int]]]:
    """A task that really is committed, under an owner nobody else will see.

    The concurrency tests need two connections to see the same row, which the
    savepoint fixture cannot give them: its outer transaction is invisible to
    everyone else and is rolled back at teardown. So these rows are committed
    for real, scoped to a one-off user id, and deleted again whatever happens.

    ``journal_offsets`` says how many journals to create and where to put them
    relative to now; the task is due in the first one, and the rest are there for
    a test that needs somewhere to retarget *to*. The creating anchor is the
    first one too unless ``creating_index`` moves it — which a test wants when it
    is about the **due** anchor alone and a shared creating anchor would drag a
    second re-point into the outcome.

    Yields:
        ``(user_id, task_id, journal_ids)``.
    """
    user_id = f"race-{uuid4()}"
    async with async_engine.connect() as setup:
        journal_ids = [
            await create_journal(
                SqlJournalRepository(setup),
                title=f"Journal at {offset:+d}d",
                days_offset=offset,
                user_id=user_id,
            )
            for offset in journal_offsets
        ]
        task_id = await create_task(
            setup,
            creating_journal_id=journal_ids[creating_index],
            due_journal_id=journal_ids[0],
            status=status,
            user_id=user_id,
        )
        await setup.commit()

    try:
        yield user_id, task_id, journal_ids
    finally:
        async with async_engine.connect() as cleanup:
            # The link rows cascade with the task, so the three deletes below are
            # the whole of the clean-up.
            #
            # **The outbox row does not cascade, and is not scoped by user.**
            # A test using this helper calls the real service on a real
            # connection, so the events those writes publish are *committed* —
            # unlike everything the savepoint fixture rolls back — and
            # ``outbox_events`` has no ``user_id`` to sweep them by. Left
            # behind, they are visible to every later test that reads the task
            # events without filtering, which is how a passing suite starts
            # failing on a test that touched nothing. ``aggregate_id`` is the
            # task id and task ids are globally unique, so this removes exactly
            # this task's events and no other domain's.
            await cleanup.execute(
                text(
                    "DELETE FROM outbox_events "
                    "WHERE event_type LIKE 'Task%' AND aggregate_id = :task_id"
                ),
                {"task_id": task_id},
            )
            # And the journal events, for the same reason. A test that overlaps a
            # real ``JournalMergeService`` with this task's journals publishes
            # ``JournalUpdated`` and ``JournalDeleted`` on a committed connection
            # too, and journal ids are globally unique, so these are exactly this
            # helper's journals and nobody else's.
            await cleanup.execute(
                text(
                    "DELETE FROM outbox_events "
                    "WHERE event_type LIKE 'Journal%' "
                    "AND aggregate_id = ANY(:journal_ids)"
                ),
                {"journal_ids": journal_ids},
            )
            await cleanup.execute(
                text("DELETE FROM tasks WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            await cleanup.execute(
                text("DELETE FROM journals WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            await cleanup.commit()


def make_task_container(connection: AsyncConnection) -> AsyncContainer:
    """A container that can resolve the whole tasks domain on ``connection``.

    ``TaskProvider`` no longer stands alone: ``TaskService`` reaches into the
    journal, contact and settings domains for the data its invariants need, and
    Dishka validates the *entire* graph at construction — so every provider those
    factories touch has to be present even when a test only asks for one object.
    ``InfrastructureProvider`` supplies ``Settings``, and ``IntegrationProvider``
    the sync-metadata repository ``ContactProvider``'s merge service wants.
    Neither is a dependency of anything the tasks domain resolves.
    """

    class _ConnectionProvider(Provider):
        def __init__(self, conn: AsyncConnection) -> None:
            super().__init__()
            self.conn = conn

        @provide(scope=Scope.REQUEST)
        def get_connection(self) -> AsyncConnection:
            return self.conn

    return make_async_container(
        _ConnectionProvider(connection),
        InfrastructureProvider(),
        ContactProvider(),
        IntegrationProvider(),
        JournalProvider(),
        SettingsProvider(),
        TaskProvider(),
    )


async def seed_task_list(
    conn: AsyncConnection,
    name: str = "Seeded list",
    *,
    user_id: str = USER_ID,
    icon: TaskIcon | None = None,
    archived_at: datetime | None = None,
    associated_journal_id: int | None = None,
    kind: TaskListKind = TaskListKind.ORDINARY,
    copied_from_template_id: int | None = None,
    series_attachment: SeriesAttachment | None = None,
) -> TaskList:
    """Insert a task list through the repository and return it as persisted.

    For tests whose subject is something *other* than creating a list — a read,
    a cross-user refusal — so they publish no event and owe nothing to the
    service under test. A second owner's list is seeded with ``user_id``, and
    a list associated with a journal with ``associated_journal_id``.
    """
    return await SqlTaskListRepository(conn).save(
        TaskList(
            user_id=user_id,
            name=name,
            icon=icon,
            archived_at=archived_at,
            associated_journal_id=associated_journal_id,
            kind=kind,
            copied_from_template_id=copied_from_template_id,
            series_attachment=series_attachment,
        )
    )


@dataclass(frozen=True)
class SeededTemplate:
    """A template with one task on it."""

    task_list_id: int
    task_id: int


async def seed_template_list(
    conn: AsyncConnection,
    name: str = "Packing template",
    *,
    user_id: str = USER_ID,
    icon: TaskIcon | None = None,
    archived_at: datetime | None = None,
    series_attachment: SeriesAttachment | None = None,
) -> TaskList:
    """Persist a template with no tasks."""
    return await seed_task_list(
        conn,
        name,
        user_id=user_id,
        icon=icon,
        archived_at=archived_at,
        kind=TaskListKind.TEMPLATE,
        series_attachment=series_attachment,
    )


async def seed_template(
    conn: AsyncConnection, *, user_id: str = USER_ID
) -> SeededTemplate:
    """Seed a template as rows: no product write can make one, nor add to it."""
    template = await seed_task_list(
        conn, "Trip checklist", user_id=user_id, kind=TaskListKind.TEMPLATE
    )
    assert template.id is not None
    task_id = await create_list_task(conn, task_list_id=template.id, user_id=user_id)
    return SeededTemplate(task_list_id=template.id, task_id=task_id)


@dataclass(frozen=True)
class SeededCopies:
    """Two instance lists, the one for a far-off journal first."""

    hidden_id: int
    hidden_journal_id: int
    timely_id: int


async def seed_copies(
    conn: AsyncConnection, journal_repository: SqlJournalRepository
) -> SeededCopies:
    """Seed one instance list for a journal in 60 days and one for tomorrow's.

    Each is its own template's copy, so each is its template's next one.
    """

    async def copy_for(days_offset: int) -> tuple[int, int]:
        journal_id = await create_journal(journal_repository, days_offset=days_offset)
        template = await seed_template(conn)
        copy = await seed_task_list(
            conn,
            "Weekly prep",
            copied_from_template_id=template.task_list_id,
            kind=TaskListKind.INSTANCE,
            associated_journal_id=journal_id,
        )
        assert copy.id is not None
        return copy.id, journal_id

    hidden_id, hidden_journal_id = await copy_for(60)
    timely_id, _ = await copy_for(1)
    return SeededCopies(
        hidden_id=hidden_id, hidden_journal_id=hidden_journal_id, timely_id=timely_id
    )


# An instant to archive seeded lists at; any fixed one will do.
ARCHIVED_AT = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


@dataclass(frozen=True)
class ArchivedListTask:
    """A task on an archived list, holding a link of every kind.

    Both anchors, an intermediate journal and a contact, so that every task
    write — retarget, unlink and detach included — has something real to act
    on, and a refusal can be checked against all of it. The ``unlinked_*`` ids
    and ``later_journal_id`` are valid targets the task does not yet hold.
    """

    task_id: int
    task_list_id: int
    later_journal_id: int
    intermediate_journal_id: int
    unlinked_journal_id: int
    contact_id: int
    unlinked_contact_id: int
    # An active list of the same owner's, for a move off the archived one.
    active_list_id: int


async def seed_archived_list_task(
    conn: AsyncConnection,
    journal_repository: SqlJournalRepository,
    task_anchors: tuple[int, int],
) -> ArchivedListTask:
    """Seed an :class:`ArchivedListTask` as rows, on the test's connection.

    Rows rather than service calls because the list has to be archived *with*
    its task already on it, which no product write can produce directly.
    """
    creating_id, due_id = task_anchors
    later_id = await create_journal(journal_repository, title="Later", days_offset=14)
    mentioned_id = await create_journal(journal_repository, title="Mentioned")
    unlinked_journal_id = await create_journal(journal_repository, title="Unlinked")
    contact_id = await create_contact(conn, first_name="Sarah")
    unlinked_contact_id = await create_contact(conn, first_name="Tom")
    task_list = await seed_task_list(conn, "Old trip", archived_at=ARCHIVED_AT)
    assert task_list.id is not None
    active_list = await seed_task_list(conn, "Next trip")
    assert active_list.id is not None
    task_id = await create_list_task(
        conn,
        task_list_id=task_list.id,
        creating_journal_id=creating_id,
        due_journal_id=due_id,
    )
    await link_intermediate_journal(conn, task_id=task_id, journal_id=mentioned_id)
    await link_contact(conn, task_id=task_id, contact_id=contact_id)
    return ArchivedListTask(
        task_id=task_id,
        task_list_id=task_list.id,
        later_journal_id=later_id,
        intermediate_journal_id=mentioned_id,
        unlinked_journal_id=unlinked_journal_id,
        contact_id=contact_id,
        unlinked_contact_id=unlinked_contact_id,
        active_list_id=active_list.id,
    )


async def task_state(conn: AsyncConnection, task_id: int) -> tuple[object, ...]:
    """Everything a task write could change, read straight from the tables.

    Existence, status, text, both anchors, both kinds of link, the flag and
    icon, the due date, and the list and position — so one equality says a
    refused write left the task exactly as it was.
    """
    if not await task_exists(conn, task_id):
        return (False,)
    return (
        True,
        await stored_status(conn, task_id),
        await stored_text(conn, task_id),
        await _stored_anchor_ids(conn, task_id),
        await intermediate_journal_ids(conn, task_id),
        await linked_contact_ids(conn, task_id),
        await stored_marks(conn, task_id),
        await stored_due_date(conn, task_id),
        await stored_membership(conn, task_id),
    )


LIST_HISTORY_START = datetime(2026, 11, 1, 8, 0, tzinfo=UTC)
ARCHIVED_AT_EXAMPLE = "2026-11-02T09:00:00+00:00"

# A list's life in the Phase 7 vocabulary, oldest first:
# ``(field_name, old_value, new_value, source)``. One of each shape the list
# events project — the created marker, a rename, an icon set, an archive and an
# unarchive — from two origins.
LIST_LIFE: tuple[tuple[str, str | None, str | None, Provenance], ...] = (
    ("__created__", None, "Packing", Provenance.UI),
    ("name", "Packing", "Packing for Bowral", Provenance.MCP),
    ("icon", None, "star", Provenance.UI),
    ("archived_at", None, ARCHIVED_AT_EXAMPLE, Provenance.UI),
    ("archived_at", ARCHIVED_AT_EXAMPLE, None, Provenance.MCP),
)


async def seed_task_list_history(
    conn: AsyncConnection,
    task_list_id: int,
    *,
    user_id: str = USER_ID,
    entity_type: str = "task_list",
) -> None:
    """Write :data:`LIST_LIFE` as the projection consumer would, a minute apart.

    ``user_id`` is the **list owner** the projection stamps on every row, not
    the actor. ``entity_type`` lets a test file the same rows under another type
    to prove the list read does not reach them.
    """
    repo = SqlFieldHistoryRepository(conn)
    for minutes, (field, old, new, source) in enumerate(LIST_LIFE):
        await repo.record_change(
            FieldHistoryEntry(
                entity_type=entity_type,
                entity_id=task_list_id,
                field_name=field,
                old_value=old,
                new_value=new,
                changed_by=source.value,
                source=source,
                event_id=f"evt-{entity_type}-{task_list_id}-{minutes}",
                created_at=LIST_HISTORY_START + timedelta(minutes=minutes),
                user_id=user_id,
            )
        )


async def delete_task_list_row(conn: AsyncConnection, task_list_id: int) -> None:
    """Remove a list row directly, standing in for the hard delete to come."""
    await conn.execute(
        text("DELETE FROM task_lists WHERE id = :id"), {"id": task_list_id}
    )


@asynccontextmanager
async def committed_task_list(
    async_engine: AsyncEngine, *, with_task: bool = False
) -> AsyncIterator[tuple[str, int]]:
    """An active list committed for real under a one-off owner, deleted after.

    For the concurrency tests, whose two connections can only overlap on rows
    both can see — which the savepoint fixture's rows are not. ``with_task``
    puts one task at the top of the list first. Everything the owner leaves
    behind is deleted afterwards, the outbox rows it published included.

    Yields:
        ``(owner, task_list_id)``.
    """
    owner = f"list-race-{uuid4()}"
    async with async_engine.begin() as setup:
        task_list = await seed_task_list(setup, "Packing", user_id=owner)
        assert task_list.id is not None
        if with_task:
            await create_list_task(setup, task_list_id=task_list.id, user_id=owner)
    try:
        yield owner, task_list.id
    finally:
        async with async_engine.begin() as cleanup:
            await cleanup.execute(
                text(
                    "DELETE FROM outbox_events "
                    "WHERE event_data::jsonb ->> 'user_id' = :user_id"
                ),
                {"user_id": owner},
            )
            # ``JournalUpdated`` carries no user id for the sweep above to find,
            # so the owner's journals' events go by journal id, while the
            # journals are still there to name them.
            await cleanup.execute(
                text(
                    "DELETE FROM outbox_events "
                    "WHERE event_type LIKE 'Journal%' AND aggregate_id IN "
                    "(SELECT id FROM journals WHERE user_id = :user_id)"
                ),
                {"user_id": owner},
            )
            await cleanup.execute(
                text("DELETE FROM tasks WHERE user_id = :user_id"), {"user_id": owner}
            )
            await cleanup.execute(
                text("DELETE FROM task_lists WHERE user_id = :user_id"),
                {"user_id": owner},
            )
            await cleanup.execute(
                text("DELETE FROM journal_series WHERE user_id = :user_id"),
                {"user_id": owner},
            )
            await cleanup.execute(
                text("DELETE FROM journals WHERE user_id = :user_id"),
                {"user_id": owner},
            )


async def seed_task_list_id(
    conn: AsyncConnection, *, user_id: str = USER_ID, archived: bool = False
) -> int:
    """:func:`seed_task_list` named "Packing", answering only its id.

    ``archived`` archives it at :data:`FIXED_PAST_INSTANT`, for the refusals.
    """
    task_list = await seed_task_list(
        conn,
        "Packing",
        user_id=user_id,
        archived_at=FIXED_PAST_INSTANT if archived else None,
    )
    assert task_list.id is not None
    return task_list.id
