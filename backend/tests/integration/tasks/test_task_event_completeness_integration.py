"""The completeness rule: every task write path announces what it did.

With contact links published, the specification's full event set is in place —
created, text updated, status changed, due journal retargeted, journal
linked/unlinked, contact linked/unlinked, deleted. This file is what stops that
being a claim made once and left to rot.

**The rule, as the journal-link phase restated it and the due-journal phase
widened it:** *every task write path publishes at least one event, and a write
that leaves a due journal — a retarget, or a plain edit replacing or clearing
it — publishes exactly two when it retains that journal: the link, then its own
event, in that order.* The "at least one" is not a licence for two elsewhere:
**no other write path may publish more than one for a task** (completing a
recurring task writes two tasks, and publishes one for each), and that half is
what stops the exception spreading, so it is asserted per path rather than in
aggregate.

**Written against the write paths, not against** ``TaskService``\\ **'s method
list**, which is the requirement the iteration document is explicit about and the
reason this file exists rather than a class in the events file. A test that
enumerated service methods would have passed for years while a **journal merge**
re-pointed task anchors from another domain entirely and published nothing — the
gap that went unnoticed until a later phase's review, and that this file carried
as a named exclusion until the phase that closed it. So the inventory below is
anchored to the **repository ports**: every mutating method on
``TaskRepository`` and ``TaskAnchorRepository`` must be classified, either as
reached by a covered path or as a **named exclusion**. Adding a write method to
either port fails :class:`TestEveryPortWriteIsAccountedFor` until somebody says
which it is.

**One path is driven from another domain**, and it is the one that vindicates
the paragraph above: the merge write path calls ``JournalMergeService``, because
that is where the write is reached from. Every other path goes through
``TaskService``.

**A separate file from** ``test_task_events_integration.py`` deliberately: that
file asks "what did *this* operation publish?" one operation at a time, and this
one asks "is anything unaccounted for?" across all of them. The inventory is the
subject here, and burying it in a 2,000-line file is how it would stop being
read.

**Facts, not type names.** Contact membership travels as a ``TaskUpdated``
carrying ``changed_fields``, the same type a reword uses, so an inventory
comparing event *types* would call a contact link and a text change the same
thing and would still pass if the service published the wrong one. Each path
therefore declares the **fact** it announces, derived from the payload by
:func:`_fact`.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

import pytest
from core_shared.models.history import Provenance
from core_shared.models.journals import EventState
from core_shared.models.tasks import NoDateRecurrence, Task, TaskIcon, TaskStatus
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.adapters.sql.contact_relationship_repository import (
    SqlContactRelationshipRepository,
)
from app.core.contacts.adapters.sql.contact_repository import SqlContactRepository
from app.core.contacts.services.contact_merge_service import ContactMergeService
from app.core.history.adapters.sql.field_history_repository import (
    SqlFieldHistoryRepository,
)
from app.core.history.services.history_service import _HANDLERS
from app.core.integrations.adapters.sql.sync_metadata_repository import (
    SyncMetadataRepository,
)
from app.core.journal.adapters.sql.journal_contact_relationship_repository import (
    SqlJournalContactRelationshipRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.models.series_merge import SeriesMergePolicies
from app.core.journal.services.journal_merge_service import JournalMergeService
from app.core.tasks.adapters.sql.task_contact_repository import (
    SqlTaskContactRepository,
)
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.models.events import contact_field_name
from app.core.tasks.models.repositories import (
    TaskAnchorRepository,
    TaskContactRepository,
    TaskRecurrenceRepository,
    TaskRepository,
    WaitingTaskRepository,
)
from app.core.tasks.services.task_contact_merge_service import (
    TaskContactMergeService,
)
from app.core.tasks.services.task_service import TaskService
from app.infrastructure.events.history_projection_consumer import (
    TASK_HISTORY_EVENT_TYPES,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from tests.integration.contact_seeding import TEST_USER_ID
from tests.integration.tasks.task_seeding import (
    FIXED_PAST_INSTANT,
    USER_ID,
    TaskEventRow,
    cancellation_service_on,
    create_contact,
    create_journal,
    create_list_task,
    seed_series,
    seed_task_list,
    seed_task_list_id,
    stored_anchors,
    task_events,
)
from tests.integration.tasks.weekly_series_seeding import (
    open_tasks,
    seed_weekly,
    set_event_state,
)
from tests.journal_service_factory import (
    build_journal_series_merge_service,
    build_journal_series_service,
    build_journal_service,
    build_task_journal_merge_service,
)
from tests.task_list_service_factory import build_task_list_service

TASK_TEXT = "book the belay course"
UPDATED_TEXT = "book the belay course and the refresher"


# --------------------------------------------------------------------------
# What a stored event says happened
# --------------------------------------------------------------------------


def _fact(event: TaskEventRow) -> str:
    """The thing an event announces, as a consumer would have to work it out.

    ``TaskUpdated`` covers three different facts, so the type alone is not an
    answer for it — the key inside ``changed_fields`` is. Deriving the fact the
    way a projection would is what makes the inventory below an assertion about
    behaviour rather than about class names.
    """
    if event.event_type != "TaskUpdated":
        return {
            "TaskCreated": "created",
            "TaskDueJournalRetargeted": "retargeted",
            "TaskJournalLinked": "journal-linked",
            "TaskJournalUnlinked": "journal-unlinked",
            # A merge announces one fact however many of the task's links moved:
            # what happened to the task is that a journal it was on became
            # another journal. Which links moved is in ``changed_fields``, and
            # the payload tests are where that belongs.
            "TaskJournalLinksRepointed": "journals-repointed",
            # A journal delete announces one fact per list task however many of
            # its links to the journal went, for the merge's reason.
            "TaskJournalLinksRemoved": "journal-links-removed",
            # Joining, leaving and moving between lists are one fact: the
            # task's list changed.
            "TaskListMembershipChanged": "list-membership-changed",
            "TaskDeleted": "deleted",
        }[event.event_type]

    changed = sorted(event.payload["changed_fields"])
    facts = [
        "contact-changed" if key.startswith("contact:") else key for key in changed
    ]
    return f"updated:{'+'.join(facts)}"


async def _facts(connection: AsyncConnection, task_id: int) -> list[str]:
    """Everything published about one task, oldest first, as facts."""
    return [_fact(event) for event in await task_events(connection, task_id=task_id)]


# --------------------------------------------------------------------------
# The inventory
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Seeded:
    """What a scenario's arrangement leaves for its action to act on.

    A dataclass rather than a bare task id because most paths need something
    else too — a journal to link, a contact to remove — and threading those
    through a tuple would make the inventory below unreadable.
    """

    task_id: int
    journal_id: int = 0
    contact_id: int = 0
    # The contact a merge absorbs ``contact_id`` into. A second field rather
    # than reusing ``journal_id``'s trick of "the other one", because a contact
    # merge names both people and reading it back off a journal-shaped field is
    # how the two would eventually be passed the wrong way round.
    survivor_contact_id: int = 0
    # The list a list delete removes.
    task_list_id: int = 0
    # The series the task recurs in.
    series_id: UUID | None = None
    # The series a merge moves them to; one is made when this is unset.
    survivor_series_id: UUID | None = None


@dataclass(frozen=True)
class WritePath:
    """One way a task row or a task link row can change.

    **Split into ``seed`` and ``act`` deliberately.** An earlier draft ran the
    whole scenario in one callable and compared every event the task had ever
    published, and the mutation check found what that cost: almost every
    scenario has to *create* a task before it can act on one, so "this path
    published something" was true of all eleven the moment ``create_task``
    worked — an assertion that could not fail for ten of them. Recording the
    facts between the two halves makes ``expects`` the **operation's own**
    output, so removing a publish call fails the path that lost it rather than
    being absorbed by the create's event sitting in front of it.

    ``ports`` names the repository methods the path reaches. It is not
    decoration: it is the join between this inventory and
    :class:`TestEveryPortWriteIsAccountedFor`, which is what makes "we listed
    every write path" checkable rather than asserted.
    """

    name: str
    ports: frozenset[str]
    seed: Callable[[_Fixtures], Awaitable[Seeded]]
    act: Callable[[_Fixtures, Seeded], Awaitable[None]]
    expects: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Fixtures:
    """What every scenario below needs, gathered so a callable takes one argument."""

    service: TaskService
    connection: AsyncConnection
    journals: SqlJournalRepository
    anchors: tuple[int, int]
    # The journal domain's merge, because one write path is reached from there
    # rather than from ``TaskService`` — which is the whole reason this
    # inventory keys on repository methods rather than on service methods.
    merges: JournalMergeService
    # The contacts domain's merge, for the same reason and from a third domain:
    # it moves a task's contact links before deleting the absorbed person.
    contact_merges: ContactMergeService


async def _seed_task(
    fixtures: _Fixtures, *, contact_ids: list[int] | None = None
) -> int:
    """A task to act on, created through the service so its anchors are real."""
    creating_id, due_id = fixtures.anchors
    created = await fixtures.service.create_task(
        user_id=USER_ID,
        creating_journal_id=creating_id,
        due_journal_id=due_id,
        text=TASK_TEXT,
        transaction=fixtures.connection,
        contact_ids=contact_ids,
    )
    assert created.id is not None
    return created.id


async def _seed_nothing(fixtures: _Fixtures) -> Seeded:
    """For the two paths whose *action* is the create itself."""
    return Seeded(task_id=0)


async def _seed_bare_task(fixtures: _Fixtures) -> Seeded:
    return Seeded(task_id=await _seed_task(fixtures))


async def _seed_task_and_journal(fixtures: _Fixtures) -> Seeded:
    task_id = await _seed_task(fixtures)
    journal_id = await create_journal(
        fixtures.journals, title="Where it came up", days_offset=3
    )
    return Seeded(task_id=task_id, journal_id=journal_id)


async def _seed_task_and_contact(fixtures: _Fixtures) -> Seeded:
    task_id = await _seed_task(fixtures)
    return Seeded(task_id=task_id, contact_id=await create_contact(fixtures.connection))


async def _act_create(fixtures: _Fixtures, seeded: Seeded) -> None:
    await _seed_task(fixtures)


async def _act_create_with_contacts(fixtures: _Fixtures, seeded: Seeded) -> None:
    contact_id = await create_contact(fixtures.connection)
    await _seed_task(fixtures, contact_ids=[contact_id])


async def _act_create_on_a_list(
    fixtures: _Fixtures, seeded: Seeded, *, contact_ids: list[int] | None = None
) -> None:
    task_list = await seed_task_list(fixtures.connection, "Packing")
    assert task_list.id is not None
    await fixtures.service.create_list_task(
        user_id=USER_ID,
        task_list_id=task_list.id,
        text="pack the tent",
        contact_ids=contact_ids,
        transaction=fixtures.connection,
    )


async def _act_create_on_a_list_due_in_a_journal(
    fixtures: _Fixtures, seeded: Seeded
) -> None:
    task_list = await seed_task_list(fixtures.connection, "Packing")
    assert task_list.id is not None
    due_journal_id = await create_journal(
        fixtures.journals, title="Beach weekend", days_offset=3
    )
    await fixtures.service.create_list_task(
        user_id=USER_ID,
        task_list_id=task_list.id,
        text="pack the tent",
        due_journal_id=due_journal_id,
        transaction=fixtures.connection,
    )


async def _act_create_on_a_list_with_contacts(
    fixtures: _Fixtures, seeded: Seeded
) -> None:
    contact_id = await create_contact(fixtures.connection)
    await _act_create_on_a_list(fixtures, seeded, contact_ids=[contact_id])


async def _seed_list_task(fixtures: _Fixtures) -> Seeded:
    task_list = await seed_task_list(fixtures.connection, "Groceries")
    assert task_list.id is not None
    created = await fixtures.service.create_list_task(
        user_id=USER_ID,
        task_list_id=task_list.id,
        text="buy the milk",
        transaction=fixtures.connection,
    )
    assert created.id is not None
    return Seeded(task_id=created.id)


async def _act_move_to_a_new_list(fixtures: _Fixtures, seeded: Seeded) -> None:
    task_list = await seed_task_list(fixtures.connection, "Hardware")
    assert task_list.id is not None
    await fixtures.service.move_to_list(
        user_id=USER_ID,
        task_id=seeded.task_id,
        task_list_id=task_list.id,
        transaction=fixtures.connection,
    )


async def _seed_anchored_list_task(fixtures: _Fixtures) -> Seeded:
    """A task on a list holding both journals: the one shape that may leave."""
    task_list = await seed_task_list(fixtures.connection, "Groceries")
    assert task_list.id is not None
    creating_id, due_id = fixtures.anchors
    task_id = await create_list_task(
        fixtures.connection,
        task_list_id=task_list.id,
        creating_journal_id=creating_id,
        due_journal_id=due_id,
    )
    return Seeded(task_id=task_id)


async def _act_remove_from_its_list(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.remove_from_list(
        user_id=USER_ID, task_id=seeded.task_id, transaction=fixtures.connection
    )


async def _act_update_text(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.update_task(
        user_id=USER_ID,
        task_id=seeded.task_id,
        text=UPDATED_TEXT,
        transaction=fixtures.connection,
    )


async def _act_flag_and_icon(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.update_task(
        user_id=USER_ID,
        task_id=seeded.task_id,
        flagged=True,
        icon=TaskIcon.TENT,
        transaction=fixtures.connection,
    )


async def _seed_undated_list_task(fixtures: _Fixtures) -> Seeded:
    """A task on a list with no date and no journal: one a due date can reach."""
    task_list = await seed_task_list(fixtures.connection)
    assert task_list.id is not None
    return Seeded(
        task_id=await create_list_task(fixtures.connection, task_list_id=task_list.id)
    )


async def _seed_recurring_task(fixtures: _Fixtures) -> Seeded:
    task_list = await seed_task_list(fixtures.connection)
    assert task_list.id is not None
    return Seeded(
        task_id=await create_list_task(
            fixtures.connection,
            task_list_id=task_list.id,
            recurrence=NoDateRecurrence(),
        )
    )


async def _act_set_due_date(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.update_task(
        user_id=USER_ID,
        task_id=seeded.task_id,
        due_date=date(2099, 12, 31),
        transaction=fixtures.connection,
    )


async def _act_change_the_due_journal(fixtures: _Fixtures, seeded: Seeded) -> None:
    later_id = await create_journal(
        fixtures.journals, title="Where it matters now", days_offset=21
    )
    await fixtures.service.update_task(
        user_id=USER_ID,
        task_id=seeded.task_id,
        due_journal_id=later_id,
        transaction=fixtures.connection,
    )


async def _act_set_status(
    fixtures: _Fixtures, seeded: Seeded, status: TaskStatus = TaskStatus.DONE
) -> None:
    await fixtures.service.set_status(
        user_id=USER_ID,
        task_id=seeded.task_id,
        status=status,
        transaction=fixtures.connection,
    )


async def _seed_completed_recurring_task(fixtures: _Fixtures) -> Seeded:
    seeded = await _seed_recurring_task(fixtures)
    await _act_set_status(fixtures, seeded)
    return seeded


async def _act_reopen(fixtures: _Fixtures, seeded: Seeded) -> None:
    await _act_set_status(fixtures, seeded, TaskStatus.NOT_DONE)


async def _act_retarget(fixtures: _Fixtures, seeded: Seeded) -> None:
    later_id = await create_journal(
        fixtures.journals, title="Where it matters now", days_offset=21
    )
    await fixtures.service.retarget_due_journal(
        user_id=USER_ID,
        task_id=seeded.task_id,
        due_journal_id=later_id,
        transaction=fixtures.connection,
    )


async def _seed_task_already_back_where_it_started(fixtures: _Fixtures) -> Seeded:
    """A task that has left its due journal and returned to it.

    The arrangement for the A→B→A case: after these two moves the original due
    journal is *both* the anchor again and an intermediate link left over from
    the first departure.
    """
    _, due_id = fixtures.anchors
    task_id = await _seed_task(fixtures)
    second_id = await create_journal(
        fixtures.journals, title="The second stop", days_offset=21
    )
    await fixtures.service.retarget_due_journal(
        user_id=USER_ID,
        task_id=task_id,
        due_journal_id=second_id,
        transaction=fixtures.connection,
    )
    await fixtures.service.retarget_due_journal(
        user_id=USER_ID,
        task_id=task_id,
        due_journal_id=due_id,
        transaction=fixtures.connection,
    )
    return Seeded(task_id=task_id)


async def _act_retarget_away_again(fixtures: _Fixtures, seeded: Seeded) -> None:
    """The third move, whose retained journal is already linked.

    A retarget only ever *adds* an intermediate link, so leaving a journal the
    task has already left finds it still attached, writes no row, and publishes
    only the anchor move. This is why the rule is "exactly two **when a link row
    was written**" rather than "always two", and why the inventory carries the
    case rather than a sentence about it.
    """
    third_id = await create_journal(
        fixtures.journals, title="The third stop", days_offset=28
    )
    await fixtures.service.retarget_due_journal(
        user_id=USER_ID,
        task_id=seeded.task_id,
        due_journal_id=third_id,
        transaction=fixtures.connection,
    )


async def _act_attach_journal(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.attach_intermediate_journal(
        user_id=USER_ID,
        task_id=seeded.task_id,
        journal_id=seeded.journal_id,
        transaction=fixtures.connection,
    )


async def _seed_task_with_an_attached_journal(fixtures: _Fixtures) -> Seeded:
    seeded = await _seed_task_and_journal(fixtures)
    await _act_attach_journal(fixtures, seeded)
    return seeded


async def _act_detach_journal(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.detach_intermediate_journal(
        user_id=USER_ID,
        task_id=seeded.task_id,
        journal_id=seeded.journal_id,
        transaction=fixtures.connection,
    )


async def _act_link_contact(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.link_contact(
        user_id=USER_ID,
        task_id=seeded.task_id,
        contact_id=seeded.contact_id,
        transaction=fixtures.connection,
    )


async def _seed_task_with_a_linked_contact(fixtures: _Fixtures) -> Seeded:
    contact_id = await create_contact(fixtures.connection)
    task_id = await _seed_task(fixtures, contact_ids=[contact_id])
    return Seeded(task_id=task_id, contact_id=contact_id)


async def _act_unlink_contact(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.unlink_contact(
        user_id=USER_ID,
        task_id=seeded.task_id,
        contact_id=seeded.contact_id,
        transaction=fixtures.connection,
    )


async def _act_delete(fixtures: _Fixtures, seeded: Seeded) -> None:
    await fixtures.service.delete_task(
        user_id=USER_ID, task_id=seeded.task_id, transaction=fixtures.connection
    )


async def _seed_task_and_a_journal_to_merge_into(fixtures: _Fixtures) -> Seeded:
    """A task, and a survivor for the journal it is due in to be absorbed into.

    ``journal_id`` carries the survivor here rather than something to link,
    because the merge names the journal the task is *not* on.
    """
    task_id = await _seed_task(fixtures)
    survivor_id = await create_journal(
        fixtures.journals, title="The surviving journal", days_offset=30
    )
    return Seeded(task_id=task_id, journal_id=survivor_id)


async def _act_merge_the_due_journal_away(fixtures: _Fixtures, seeded: Seeded) -> None:
    """The one action in this inventory performed by another domain.

    A journal merge moves the task's due anchor onto the survivor. It goes
    through the *journal* service rather than the tasks domain's own merge
    service, because what this inventory is about is that every write reaching
    the task tables announces itself — and the write is reached from here.
    """
    _, due_id = fixtures.anchors
    await fixtures.merges.merge_journals(
        target_id=seeded.journal_id,
        source_id=due_id,
        transaction=fixtures.connection,
        source=Provenance.UI,
        changed_by="ui",
    )


async def _seed_list_task_due_in_a_journal(fixtures: _Fixtures) -> Seeded:
    """A task on a list, due in a journal of its own that is about to be deleted.

    Seeded as a row, so the arrangement publishes nothing of its own.
    ``journal_id`` is the journal the delete removes, and the one a due-journal
    change leaves.
    """
    doomed_id = await create_journal(
        fixtures.journals, title="The journal being deleted", days_offset=5
    )
    task_list = await seed_task_list(fixtures.connection)
    assert task_list.id is not None
    task_id = await create_list_task(
        fixtures.connection, task_list_id=task_list.id, due_journal_id=doomed_id
    )
    return Seeded(task_id=task_id, journal_id=doomed_id)


async def _act_delete_the_due_journal(fixtures: _Fixtures, seeded: Seeded) -> None:
    """The second action performed by another domain: a journal delete.

    A list task never blocks it; the delete detaches the task first, and the
    write is reached through the journal service, as the merge's is.
    """
    await build_journal_service(fixtures.connection).delete_journal(
        seeded.journal_id,
        fixtures.connection,
        source=Provenance.UI,
        changed_by="ui",
    )


async def _seed_task_and_a_contact_to_merge_into(fixtures: _Fixtures) -> Seeded:
    """A task naming one person, and the person they are about to be merged into."""
    absorbed_id = await create_contact(fixtures.connection, first_name="Sarah")
    task_id = await _seed_task(fixtures, contact_ids=[absorbed_id])
    survivor_id = await create_contact(fixtures.connection, first_name="Sara")
    return Seeded(
        task_id=task_id, contact_id=absorbed_id, survivor_contact_id=survivor_id
    )


async def _act_merge_the_contact_away(fixtures: _Fixtures, seeded: Seeded) -> None:
    """The second action in this inventory performed by another domain.

    A contact merge moves the task's links onto the survivor before deleting
    the absorbed person — whose ``ON DELETE CASCADE`` would otherwise take them.
    It goes through the *contacts* service rather than the tasks domain's own
    merge service for the reason the journal merge above does: the write is
    reached from there, and this inventory is about every write that reaches the
    task tables announcing itself.
    """
    await fixtures.contact_merges.merge_contacts(
        seeded.survivor_contact_id,
        seeded.contact_id,
        transaction=fixtures.connection,
        source=Provenance.UI,
        changed_by="ui",
        user_id=TEST_USER_ID,
    )


async def _seed_weekly_task(fixtures: _Fixtures) -> Seeded:
    weekly = await seed_weekly(
        fixtures.connection, await seed_task_list_id(fixtures.connection)
    )
    return Seeded(task_id=weekly.task_id, series_id=weekly.series_id)


async def _act_delete_the_series(fixtures: _Fixtures, seeded: Seeded) -> None:
    assert seeded.series_id is not None
    await build_journal_series_service(fixtures.connection).delete_series(
        seeded.series_id, USER_ID, fixtures.connection
    )


async def _seed_identical_tasks_in_two_series(fixtures: _Fixtures) -> Seeded:
    """Due in no journal, so the merge needs no journal pair to match them."""
    list_id = await seed_task_list_id(fixtures.connection)
    survivor, absorbed = [
        await seed_weekly(fixtures.connection, list_id, due_week=None) for _ in range(2)
    ]
    return Seeded(
        task_id=absorbed.task_id,
        series_id=absorbed.series_id,
        survivor_series_id=survivor.series_id,
    )


async def _act_merge_the_series_away(fixtures: _Fixtures, seeded: Seeded) -> None:
    assert seeded.series_id is not None
    survivor_id = seeded.survivor_series_id or await seed_series(
        fixtures.connection, "Survivor"
    )
    await build_journal_series_merge_service(fixtures.connection).merge_series(
        destination_series_id=survivor_id,
        source_series_id=seeded.series_id,
        user_id=USER_ID,
        policies=SeriesMergePolicies(),
        pairs=[],
        transaction=fixtures.connection,
    )


async def _act_cancel_its_event(fixtures: _Fixtures, seeded: Seeded) -> None:
    journal_id = (await _stored(fixtures, seeded)).require_anchor("due")
    await set_event_state(fixtures.connection, journal_id, EventState.CANCELLED)
    await _settle(fixtures, [journal_id], cancelled=[journal_id])


async def _act_restore_its_event(fixtures: _Fixtures, seeded: Seeded) -> None:
    journal_id = (await _stored(fixtures, seeded)).require_anchor("due")
    await set_event_state(fixtures.connection, journal_id, EventState.CONFIRMED)
    await _settle(fixtures, [journal_id], cancelled=[])


async def _stored(fixtures: _Fixtures, seeded: Seeded) -> Task:
    stored = await SqlTaskRepository(fixtures.connection).find_by_id(
        seeded.task_id, USER_ID
    )
    assert stored is not None
    return stored


async def _settle(
    fixtures: _Fixtures, journal_ids: list[int], *, cancelled: list[int]
) -> None:
    cancellation = cancellation_service_on(fixtures.connection)
    await cancellation.settle(
        await cancellation.hold_series(journal_ids, USER_ID),
        user_id=USER_ID,
        cancelled_journal_ids=cancelled,
        transaction=fixtures.connection,
        source=Provenance.UI,
        changed_by="ui",
    )


async def _seed_waiting_task(fixtures: _Fixtures) -> Seeded:
    """In the last journal of its series, so it waits without a copy."""
    weekly = await seed_weekly(
        fixtures.connection, await seed_task_list_id(fixtures.connection), due_week=3
    )
    seeded = Seeded(task_id=weekly.task_id, series_id=weekly.series_id)
    await _act_cancel_its_event(fixtures, seeded)
    return seeded


async def _seed_waiting_tasks_copy(fixtures: _Fixtures) -> Seeded:
    weekly = await seed_weekly(
        fixtures.connection, await seed_task_list_id(fixtures.connection)
    )
    await _act_cancel_its_event(fixtures, Seeded(task_id=weekly.task_id))
    (copy,) = await open_tasks(fixtures.connection, weekly.list_id)
    assert copy.id is not None
    return Seeded(task_id=copy.id, series_id=weekly.series_id)


async def _seed_list_with_one_task(
    fixtures: _Fixtures, *, both_journals: bool
) -> Seeded:
    """A list holding one task, seeded as a row: with both journals it is the
    kind a list delete keeps, without them the kind it deletes."""
    task_list = await seed_task_list(fixtures.connection)
    assert task_list.id is not None
    creating_id, due_id = fixtures.anchors
    task_id = await create_list_task(
        fixtures.connection,
        task_list_id=task_list.id,
        creating_journal_id=creating_id if both_journals else None,
        due_journal_id=due_id if both_journals else None,
    )
    return Seeded(task_id=task_id, task_list_id=task_list.id)


async def _seed_list_with_a_task_it_deletes(fixtures: _Fixtures) -> Seeded:
    return await _seed_list_with_one_task(fixtures, both_journals=False)


async def _seed_list_with_a_task_it_keeps(fixtures: _Fixtures) -> Seeded:
    return await _seed_list_with_one_task(fixtures, both_journals=True)


async def _act_delete_the_list(fixtures: _Fixtures, seeded: Seeded) -> None:
    """A write reached from the list service rather than ``TaskService``."""
    await build_task_list_service(fixtures.connection).delete_task_list(
        user_id=USER_ID,
        task_list_id=seeded.task_list_id,
        transaction=fixtures.connection,
    )


# The paths that write two tasks, a routine's original and its copy, so publish
# one event for each.
RECURRING_COMPLETION = "completing a recurring task"
EVENT_CANCELLATION = "its event is cancelled, and the routine carries on"
COPY_DELETION = "deleting a waiting task's copy ends the wait"
TWO_TASK_PATHS = {RECURRING_COMPLETION, EVENT_CANCELLATION, COPY_DELETION}

# Duplicates are only known once the absorbed tasks have moved and settled.
IDENTICAL_TASK_MERGE = "series merge drops an identical task"

WRITE_PATHS: list[WritePath] = [
    WritePath(
        name="create",
        ports=frozenset({"save"}),
        seed=_seed_nothing,
        act=_act_create,
        expects=["created"],
    ),
    WritePath(
        name="create naming contacts",
        ports=frozenset({"save", "add_contacts"}),
        seed=_seed_nothing,
        act=_act_create_with_contacts,
        # One event, not one plus a link each. The people are a field of the
        # task the create announces, which is this phase's decision.
        expects=["created"],
    ),
    WritePath(
        name="create on a list",
        ports=frozenset({"save"}),
        seed=_seed_nothing,
        act=_act_create_on_a_list,
        expects=["created"],
    ),
    WritePath(
        name="create on a list due in a journal",
        ports=frozenset({"save"}),
        seed=_seed_nothing,
        act=_act_create_on_a_list_due_in_a_journal,
        expects=["created"],
    ),
    WritePath(
        name="create on a list naming contacts",
        ports=frozenset({"save", "add_contacts"}),
        seed=_seed_nothing,
        act=_act_create_on_a_list_with_contacts,
        expects=["created"],
    ),
    WritePath(
        name="reword",
        ports=frozenset({"save"}),
        seed=_seed_bare_task,
        act=_act_update_text,
        expects=["updated:text"],
    ),
    WritePath(
        name="flag and icon",
        ports=frozenset({"save"}),
        seed=_seed_bare_task,
        act=_act_flag_and_icon,
        # One event carrying both, as a reword and a completion share one.
        expects=["updated:flagged+icon"],
    ),
    WritePath(
        name="due date",
        ports=frozenset({"save"}),
        seed=_seed_undated_list_task,
        act=_act_set_due_date,
        expects=["updated:due_date"],
    ),
    WritePath(
        name="due date replacing a due journal",
        ports=frozenset({"save", "add_intermediate_journal"}),
        seed=_seed_list_task_due_in_a_journal,
        act=_act_set_due_date,
        # The journal left is retained first, then one edit names both anchors.
        expects=["journal-linked", "updated:due_date+due_journal_id"],
    ),
    WritePath(
        name="due journal change on a list task",
        ports=frozenset({"save", "add_intermediate_journal"}),
        seed=_seed_list_task_due_in_a_journal,
        act=_act_change_the_due_journal,
        expects=["journal-linked", "updated:due_journal_id"],
    ),
    WritePath(
        name="due journal change on a journal-only task",
        ports=frozenset({"save", "add_intermediate_journal"}),
        seed=_seed_bare_task,
        act=_act_change_the_due_journal,
        # A retarget by another door, announced as one.
        expects=["journal-linked", "retargeted"],
    ),
    WritePath(
        name="retarget of a list task",
        ports=frozenset({"save", "add_intermediate_journal"}),
        seed=_seed_list_task_due_in_a_journal,
        act=_act_retarget,
        # The list rules: a plain edit, not a reopen.
        expects=["journal-linked", "updated:due_journal_id"],
    ),
    WritePath(
        name="status change",
        ports=frozenset({"save"}),
        seed=_seed_bare_task,
        act=_act_set_status,
        expects=["updated:status"],
    ),
    WritePath(
        name=RECURRING_COMPLETION,
        ports=frozenset({"save", "insert_recurring_copy"}),
        seed=_seed_recurring_task,
        act=_act_set_status,
        # Two tasks, one event each: the one completed, then its copy.
        expects=["updated:status", "created"],
    ),
    WritePath(
        name="reopening a recurring task",
        ports=frozenset({"save"}),
        seed=_seed_completed_recurring_task,
        act=_act_reopen,
        # One event for both changes, and none for the copy it leaves alone.
        expects=["updated:recurrence+status"],
    ),
    WritePath(
        name="retarget",
        ports=frozenset({"save", "add_intermediate_journal"}),
        seed=_seed_bare_task,
        act=_act_retarget,
        # The link it retains, then the move.
        expects=["journal-linked", "retargeted"],
    ),
    WritePath(
        name="retarget whose retained journal is already linked",
        ports=frozenset({"save", "add_intermediate_journal"}),
        seed=_seed_task_already_back_where_it_started,
        act=_act_retarget_away_again,
        # No link row is written, so the exception does not apply and the move
        # publishes alone.
        expects=["retargeted"],
    ),
    WritePath(
        name="attach an intermediate journal",
        ports=frozenset({"save", "add_intermediate_journal"}),
        seed=_seed_task_and_journal,
        act=_act_attach_journal,
        expects=["journal-linked"],
    ),
    WritePath(
        name="detach an intermediate journal",
        ports=frozenset({"remove_intermediate_journal"}),
        seed=_seed_task_with_an_attached_journal,
        act=_act_detach_journal,
        expects=["journal-unlinked"],
    ),
    WritePath(
        name="link a contact",
        ports=frozenset({"add_contacts"}),
        seed=_seed_task_and_contact,
        act=_act_link_contact,
        expects=["updated:contact-changed"],
    ),
    WritePath(
        name="unlink a contact",
        ports=frozenset({"remove_contact"}),
        seed=_seed_task_with_a_linked_contact,
        act=_act_unlink_contact,
        expects=["updated:contact-changed"],
    ),
    WritePath(
        name="add a journal-only task to a list",
        ports=frozenset({"add_to_list"}),
        seed=_seed_bare_task,
        act=_act_move_to_a_new_list,
        expects=["list-membership-changed"],
    ),
    WritePath(
        name="remove a task from its list",
        ports=frozenset({"remove_from_list"}),
        seed=_seed_anchored_list_task,
        act=_act_remove_from_its_list,
        expects=["list-membership-changed"],
    ),
    WritePath(
        name="move a task to another list",
        ports=frozenset({"add_to_list"}),
        seed=_seed_list_task,
        act=_act_move_to_a_new_list,
        expects=["list-membership-changed"],
    ),
    WritePath(
        name="delete",
        ports=frozenset({"delete"}),
        seed=_seed_bare_task,
        act=_act_delete,
        expects=["deleted"],
    ),
    WritePath(
        name="journal merge",
        ports=frozenset({"repoint_journal_links"}),
        seed=_seed_task_and_a_journal_to_merge_into,
        act=_act_merge_the_due_journal_away,
        # One fact, not a retarget's two: a merge moves the anchor and forces
        # nothing about the status. It is the only entry in this inventory whose
        # action is performed by another domain.
        expects=["journals-repointed"],
    ),
    WritePath(
        name="journal delete detaches a list task",
        ports=frozenset({"detach_list_tasks_from_journal"}),
        seed=_seed_list_task_due_in_a_journal,
        act=_act_delete_the_due_journal,
        expects=["journal-links-removed"],
    ),
    WritePath(
        name="contact merge",
        ports=frozenset({"repoint_contact_links"}),
        seed=_seed_task_and_a_contact_to_merge_into,
        act=_act_merge_the_contact_away,
        # Two contact keys in one ``TaskUpdated``: the absorbed person leaves
        # and the survivor arrives. One event, because one thing happened to the
        # task — the person it names became somebody else.
        expects=["updated:contact-changed+contact-changed"],
    ),
    WritePath(
        name="series delete stops its tasks recurring",
        ports=frozenset({"replace_series_recurrence"}),
        seed=_seed_weekly_task,
        act=_act_delete_the_series,
        expects=["updated:recurrence"],
    ),
    WritePath(
        name="series merge moves its tasks to the survivor",
        ports=frozenset({"replace_series_recurrence"}),
        seed=_seed_weekly_task,
        act=_act_merge_the_series_away,
        expects=["updated:recurrence"],
    ),
    WritePath(
        name=IDENTICAL_TASK_MERGE,
        ports=frozenset({"remove_duplicate_routines"}),
        seed=_seed_identical_tasks_in_two_series,
        act=_act_merge_the_series_away,
        expects=["updated:recurrence", "deleted"],
    ),
    WritePath(
        name=EVENT_CANCELLATION,
        ports=frozenset({"save", "insert_recurring_copy"}),
        seed=_seed_weekly_task,
        act=_act_cancel_its_event,
        expects=["updated:status", "created"],
    ),
    WritePath(
        name="its event is restored",
        ports=frozenset({"save"}),
        seed=_seed_waiting_task,
        act=_act_restore_its_event,
        expects=["updated:status"],
    ),
    WritePath(
        name=COPY_DELETION,
        ports=frozenset({"end_wait_of_original", "delete"}),
        seed=_seed_waiting_tasks_copy,
        act=_act_delete,
        expects=["updated:recurrence", "deleted"],
    ),
    # A list delete reaches each of its tasks through one port, and each task
    # announces one fact: it went, or it left the list as a journal-only task.
    WritePath(
        name="list delete deletes a task",
        ports=frozenset({"release_list_tasks"}),
        seed=_seed_list_with_a_task_it_deletes,
        act=_act_delete_the_list,
        expects=["deleted"],
    ),
    WritePath(
        name="list delete keeps a task with both journals",
        ports=frozenset({"release_list_tasks"}),
        seed=_seed_list_with_a_task_it_keeps,
        act=_act_delete_the_list,
        expects=["list-membership-changed"],
    ),
]


# The writes that leave a due journal and retain it: the only ones allowed two
# events, the link and then their own.
RETAINING_PATHS = frozenset(
    {
        "retarget",
        "due date replacing a due journal",
        "due journal change on a list task",
        "due journal change on a journal-only task",
        "retarget of a list task",
    }
)


# Reads are listed rather than inferred from the name, so a method called
# ``find_and_touch`` cannot classify itself as harmless.
PORT_READ_METHODS = frozenset(
    {
        "find_by_id",
        "find_by_id_for_update",
        # The link writes' share-locked read of their task: holds the row
        # against a move, writes nothing.
        "find_by_id_for_share",
        # Asked when a recurring task is reopened: is its next copy still there?
        "has_copy_from_completion",
        # A cancelled event's questions about the tasks waiting for it.
        "find_series_of_journals",
        "find_places",
        "lock_affected",
        "is_placed_copy",
        "find_copy",
        "find_live_journals",
        "is_member",
        "list_intermediate_journal_ids",
        "list_contact_ids",
        "find_tasks_for_journal",
        "list_intermediate_journal_ids_for_tasks",
        "list_contact_ids_for_tasks",
        "find_tasks_anchored_to_journal",
        # The upcoming-window query (ITER18-001 Phase 14). It landed on a branch
        # parallel to the one that added this inventory, so the merge left it
        # unclassified and the suite red — which is the guard working: a new port
        # method fails this test until somebody says which kind it is.
        "find_upcoming_tasks",
        # The journal list's tasks-due count (ITER18-001 Phase 21). Counts the
        # not-done tasks due in each of a page of journals; writes nothing and
        # publishes nothing, so there is no event to owe. The guard did its job
        # again here — this test was the phase's first failure.
        "count_not_done_tasks_by_due_journal",
        # The daily summary's past-day read (ITER18-005 Phase 5). Returns the
        # tasks due in a day's journals or on its date in every status, so that a summary of a
        # day gone by can say how each commitment resolved. It reads the current
        # rows and nothing else — no history replay, no write, no event — and the
        # guard caught it too, on the phase's first full integration run.
        "find_tasks_due_on_day",
        # A list's reads: its open tasks in order, a page of its closed tasks,
        # and open-task counts per list. Current rows only, no write, no event.
        "find_open_tasks_on_list",
        "find_closed_tasks_on_list",
        "count_open_tasks_by_list",
        # The daily summary's invalidation reads a list's dated tasks when the
        # list is archived, unarchived or renamed (ITER21-004 Phase 6).
        "find_dated_tasks_on_list",
        # The journal delete preview's count (ITER21-001 Phase 16): how many
        # list tasks a delete would detach. A count, so nothing to announce.
        "count_list_tasks_linked_to_journal",
        # A journal page's lists: every list's open tasks and closed counts in
        # one statement each. Current rows only, no write, no event.
        "find_open_tasks_on_lists",
        "count_closed_tasks_by_list",
    }
)

# A write nobody announces, named so it is visible rather than merely absent.
#
# **Empty from ITER18-003 Phase 10 to ITER21-001 Phase 14.** Its first
# entry was ``repoint_journal_links`` — the merge write the journal domain
# performs on tasks — which now has a write path of its own below and an event
# per task it moves. What the mechanism is for outlives that entry: a write with
# no event should be *visible* rather than merely absent, and the test below
# refuses to let the list grow again without somebody choosing to add to it.
#
# It holds the list-membership writes now (a user decision): the two reorders
# for good (their callers, ``TaskService.reorder_task`` and
# ``reorder_list_tasks``, publish nothing). Joining a list and leaving one left
# it when their service paths gained their events (ITER21-001 Phases 26, 27):
NAMED_EXCLUSIONS: dict[str, str] = {
    # Never announced, by specification: "reordering does not" emit an event or
    # appear in task history. This entry is permanent.
    "move_within_list": "reordering emits no event (spec: Contacts, events and history)",
    # The agent's block arrangement (ITER21-001 Phase 25): a reorder too, so
    # never announced either. Also permanent.
    "arrange_open_tasks": "reordering emits no event (spec: Contacts, events and history)",
}


@pytest.fixture
def fixtures(
    service: TaskService,
    async_connection: AsyncConnection,
    journal_repository: SqlJournalRepository,
    task_anchors: tuple[int, int],
) -> _Fixtures:
    """Everything a scenario needs, so ``WritePath.run`` takes one argument."""
    return _Fixtures(
        service=service,
        connection=async_connection,
        journals=journal_repository,
        anchors=task_anchors,
        merges=JournalMergeService(
            journal_repo=journal_repository,
            event_publisher=OutboxEventPublisher(async_connection),
            task_merge_service=build_task_journal_merge_service(async_connection),
        ),
        contact_merges=ContactMergeService(
            contact_repo=SqlContactRepository(async_connection),
            relationship_repo=SqlContactRelationshipRepository(async_connection),
            journal_relationship_repo=SqlJournalContactRelationshipRepository(
                async_connection
            ),
            event_publisher=OutboxEventPublisher(async_connection),
            history_repo=SqlFieldHistoryRepository(async_connection),
            sync_metadata_repo=SyncMetadataRepository(async_connection),
            task_merge_service=TaskContactMergeService(
                task_contact_repo=SqlTaskContactRepository(async_connection),
                event_publisher=OutboxEventPublisher(async_connection),
            ),
        ),
    )


async def _run(
    path: WritePath, fixtures: _Fixtures, connection: AsyncConnection
) -> list[str]:
    """Arrange, record, act — and return only what the *action* announced.

    The recording between the two halves is the point: almost every action needs
    a task to act on, and a task cannot exist without a ``TaskCreated`` in front
    of it. Subtracting the arrangement is what makes the assertions below about
    the operation under test rather than about ``create_task`` still working.
    """
    seeded = await path.seed(fixtures)
    before = [_fact(event) for event in await task_events(connection)]

    await path.act(fixtures, seeded)

    after = [_fact(event) for event in await task_events(connection)]
    assert after[: len(before)] == before, (
        "the action rewrote history that was already there, which no task write "
        "should be able to do"
    )
    return after[len(before) :]


async def _published_types(
    path: WritePath, fixtures: _Fixtures, connection: AsyncConnection
) -> set[str]:
    """The ``event_type`` strings the *action* announced, arrangement subtracted.

    The sibling of :func:`_run`, which returns facts. Facts are the right unit for
    "did the path announce the right thing"; the projection is keyed on the type,
    so the projection questions need the type.
    """
    seeded = await path.seed(fixtures)
    before = len(await task_events(connection))

    await path.act(fixtures, seeded)

    return {event.event_type for event in (await task_events(connection))[before:]}


@pytest.mark.integration
class TestEveryWritePathPublishes:
    """Each path, run for real, against the events its action left behind."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("path", WRITE_PATHS, ids=lambda path: path.name)
    async def test_the_path_announces_exactly_what_it_did(
        self,
        fixtures: _Fixtures,
        async_connection: AsyncConnection,
        path: WritePath,
    ) -> None:
        """The facts, in order, with nothing extra and nothing missing.

        An equality rather than a subset check: "at least one event" would pass
        for a path that published five, and the half of the rule worth asserting
        is that only a write retaining a journal publishes more than one.
        """
        assert await _run(path, fixtures, async_connection) == path.expects

    @pytest.mark.asyncio
    @pytest.mark.parametrize("path", WRITE_PATHS, ids=lambda path: path.name)
    async def test_no_path_is_silent(
        self,
        fixtures: _Fixtures,
        async_connection: AsyncConnection,
        path: WritePath,
    ) -> None:
        """The rule's own words — *at least one event* — stated on its own.

        Implied by the equality above, and worth its own failure message: this is
        the assertion whose name a future reader meets when they add a write path
        and publish nothing from it.
        """
        assert await _run(path, fixtures, async_connection) != []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "path",
        [
            path
            for path in WRITE_PATHS
            if path.name
            not in RETAINING_PATHS | TWO_TASK_PATHS | {IDENTICAL_TASK_MERGE}
        ],
        ids=lambda path: path.name,
    )
    async def test_only_a_write_that_retains_a_journal_publishes_two_events(
        self,
        fixtures: _Fixtures,
        async_connection: AsyncConnection,
        path: WritePath,
    ) -> None:
        """The exception is the retained link, and this is what keeps it that way.

        A write that leaves a due journal — a retarget, or a plain edit that
        replaces or clears one — publishes the link it retains and then its
        own event. Nothing else may publish more than one event for a task
        (a path that writes two tasks publishes one for each), except a series
        merge, which moves every task before it can tell which are duplicates.
        Asserted against what each path **actually published** rather than against its declared
        ``expects``, because a change that made a second path publish twice
        would ordinarily arrive with its expectation updated to match — and
        would sail past a test that only read the list.
        """
        published = await _run(path, fixtures, async_connection)

        assert len(published) == 1, (
            f"{path.name} published {published}; only a write that retains a "
            "journal may publish more than one event"
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "path",
        [path for path in WRITE_PATHS if path.name in RETAINING_PATHS],
        ids=lambda path: path.name,
    )
    async def test_a_write_that_retains_a_journal_publishes_the_link_first(
        self,
        fixtures: _Fixtures,
        async_connection: AsyncConnection,
        path: WritePath,
    ) -> None:
        """The exception itself, including its order.

        The journal it retains goes out **before** the anchor move, because each
        event is published directly behind the write it announces. A consumer
        reading the pair renders the trail in the order it happened.
        """
        published = await _run(path, fixtures, async_connection)

        assert len(published) == 2
        assert published[0] == "journal-linked"


@pytest.mark.integration
class TestEveryPublishedEventIsProjected:
    """Nothing a write path announces is written to the stream and never read.

    The invariant is written in the form that *fails* for an unhandled task type,
    so the next one to arrive cannot land unprojected. The set is not closed —
    a journal merge re-points a task's anchors and will publish an event of its
    own — so a list of names here would be a list to remember to extend.

    This is the strongest of the three places the invariant is asserted, because
    it is driven by what the write paths **actually publish** against a real
    outbox. The unit-level versions read the event classes out of the module,
    which would still pass for a class nobody publishes; the pair of them can
    disagree only if a class exists that no path reaches, which
    :class:`TestEveryPortWriteIsAccountedFor` is the test for.
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize("path", WRITE_PATHS, ids=lambda path: path.name)
    async def test_the_types_this_path_publishes_all_have_a_handler(
        self,
        fixtures: _Fixtures,
        async_connection: AsyncConnection,
        path: WritePath,
    ) -> None:
        """A published type with no handler is projected as zero rows.

        ``HistoryService.project_event`` returns an empty list for a type it does
        not know, so the consumer acknowledges the event and writes nothing —
        a change missing from the user's history with nothing in the logs.
        """
        published = await _published_types(path, fixtures, async_connection)

        assert published <= set(_HANDLERS), (
            f"{path.name} publishes {sorted(published - set(_HANDLERS))}, which "
            "HistoryService has no handler for"
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("path", WRITE_PATHS, ids=lambda path: path.name)
    async def test_the_types_this_path_publishes_are_all_subscribed(
        self,
        fixtures: _Fixtures,
        async_connection: AsyncConnection,
        path: WritePath,
    ) -> None:
        """The other half: a handler the consumer never delivers an event to.

        Both halves are needed and neither implies the other — a handler without
        a subscription writes history nobody reads, and a subscription without a
        handler reads an event nobody writes history for.
        """
        published = await _published_types(path, fixtures, async_connection)

        assert published <= set(TASK_HISTORY_EVENT_TYPES), (
            f"{path.name} publishes {sorted(published - set(TASK_HISTORY_EVENT_TYPES))}, "
            "which the history-projection group does not subscribe to"
        )


@pytest.mark.integration
class TestEveryPortWriteIsAccountedFor:
    """The structural half: a new write cannot land without being classified.

    This is what makes the inventory above a claim about the system rather than
    about the list somebody remembered to type. The ports are the narrowest place
    every task write must pass through — including one performed from another
    domain, which is what a service-method inventory would miss.
    """

    def test_every_port_method_is_a_read_or_a_classified_write(self) -> None:
        declared = (
            set(TaskRepository.__abstractmethods__)
            | set(TaskAnchorRepository.__abstractmethods__)
            | set(TaskContactRepository.__abstractmethods__)
            | set(TaskRecurrenceRepository.__abstractmethods__)
            | set(WaitingTaskRepository.__abstractmethods__)
        )
        covered = {port for path in WRITE_PATHS for port in path.ports}

        unclassified = declared - PORT_READ_METHODS - covered - set(NAMED_EXCLUSIONS)

        assert unclassified == set(), (
            "These repository methods are neither listed as reads nor reached by "
            "a write path nor named as an exclusion. If one of them writes, give "
            "it a WritePath and an event; if it reads, add it to "
            f"PORT_READ_METHODS: {sorted(unclassified)}"
        )

    def test_no_classification_names_a_method_that_no_longer_exists(self) -> None:
        """The other direction, so a rename leaves a stale entry rather than a hole.

        Without it, renaming ``add_contacts`` would leave the old name sitting in
        a ``WritePath.ports`` set, the new one would be unclassified, and only
        one of the two mistakes would be reported.
        """
        declared = (
            set(TaskRepository.__abstractmethods__)
            | set(TaskAnchorRepository.__abstractmethods__)
            | set(TaskContactRepository.__abstractmethods__)
            | set(TaskRecurrenceRepository.__abstractmethods__)
            | set(WaitingTaskRepository.__abstractmethods__)
        )
        claimed = (
            PORT_READ_METHODS
            | {port for path in WRITE_PATHS for port in path.ports}
            | set(NAMED_EXCLUSIONS)
        )

        assert claimed - declared == set()

    def test_no_write_goes_unannounced(self) -> None:
        """The exclusions are exactly these, by assertion rather than by habit.

        It held one entry for several phases: the merge re-point, the write the
        journal domain performs on task rows, until it published. It now holds
        only the two reorders, for good (the spec gives them no event); joining
        and leaving a list left once their services published. A test
        allowing "a few" exclusions would let the next one be added as easily as
        these were, so the set is pinned.
        """
        assert set(NAMED_EXCLUSIONS) == {"move_within_list", "arrange_open_tasks"}

    @pytest.mark.asyncio
    async def test_a_merge_repoints_a_task_and_says_so(
        self,
        fixtures: _Fixtures,
        async_connection: AsyncConnection,
    ) -> None:
        """The inverted test, and the reason the gap was written down positively.

        It used to assert the opposite — that the re-point moved a task's due
        anchor and its history did not know — so that the day the gap closed,
        this failed and said so. It did. What it asserts now is the same two
        halves in agreement: the row moved, **and** the task announced it.

        Driven through the repository directly rather than through the merge,
        exactly as the negative version was, so the comparison between the two
        versions of this test is like for like: what changed is the behaviour of
        the write, not the way it is reached.
        """
        _, due_id = fixtures.anchors
        task_id = await _seed_task(fixtures)
        target_id = await create_journal(
            fixtures.journals, title="The surviving journal", days_offset=30
        )
        before = await _facts(async_connection, task_id)

        await fixtures.merges.merge_journals(
            target_id=target_id,
            source_id=due_id,
            transaction=async_connection,
            source=Provenance.UI,
            changed_by="ui",
        )

        # The task really moved...
        _, moved_due_id = await stored_anchors(async_connection, task_id)
        assert moved_due_id == target_id
        # ...and its history now knows, in one line naming what moved.
        assert await _facts(async_connection, task_id) == [
            *before,
            "journals-repointed",
        ]


@pytest.mark.integration
class TestTheFactDerivationIsHonest:
    """``_fact`` is the inventory's only interpreter, so it needs its own tests.

    Every assertion above is filtered through it. If it read a contact change and
    a reword as the same string, the whole file would pass while the service
    published the wrong event — the failure mode a type-name comparison would
    have had, and the reason for deriving a fact at all.
    """

    def test_a_reword_and_a_contact_change_are_different_facts(self) -> None:
        reword = _make_update({"text": ["old", "new"]})
        contact = _make_update({contact_field_name(3): [None, 3]})

        assert _fact(reword) != _fact(contact)

    def test_two_contacts_read_as_the_same_kind_of_fact(self) -> None:
        """The fact is "a contact moved", not "contact 3 moved".

        Which person it was belongs to the payload assertions in the events file;
        here it would make every expectation depend on an id the seeding chose.
        """
        assert _fact(_make_update({contact_field_name(3): [None, 3]})) == _fact(
            _make_update({contact_field_name(9): [9, None]})
        )

    def test_a_combined_update_names_both_halves(self) -> None:
        combined = _make_update(
            {"text": ["old", "new"], "status": ["not_done", "done"]}
        )

        assert _fact(combined) == "updated:status+text"

    def test_an_unknown_event_type_raises_rather_than_being_ignored(self) -> None:
        """A silent default would let a new type join the stream unaccounted for.

        The inventory's whole purpose is that nothing arrives unnoticed, and a
        ``.get(type, "other")`` here would have quietly absorbed the next one.
        """
        with pytest.raises(KeyError):
            _fact(
                TaskEventRow(
                    event_id="x",
                    event_type="TaskSomethingNew",
                    aggregate_id=1,
                    payload={},
                    occurred_at=FIXED_PAST_INSTANT,
                )
            )


def _make_update(changed_fields: dict[str, list[object]]) -> TaskEventRow:
    """A stored ``TaskUpdated`` row, in the post-JSON form ``_fact`` receives."""
    return TaskEventRow(
        event_id="task_updated_1_x",
        event_type="TaskUpdated",
        aggregate_id=1,
        payload={"changed_fields": changed_fields},
        occurred_at=FIXED_PAST_INSTANT,
    )
