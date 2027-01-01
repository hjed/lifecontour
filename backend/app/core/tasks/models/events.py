"""Domain events for the tasks domain.

The specification makes tasks first-class domain entities: they "emit domain
events through the same transactional outbox and stream that contacts and
journals use, and those events project into field history exactly as contact and
journal events do", each carrying provenance and the actor.

This module holds creation, every change to the task's own fields — text, status
and contact membership — due-journal retargeting, list membership, intermediate
journal links,
the re-point a journal merge performs, and hard deletion. That is the full event
set the specification names plus the ones it did not anticipate: writes on task
rows performed from **another domain**. There are two, and they are announced
differently on purpose — a journal merge gets :class:`TaskJournalLinksRepointed`
because it moves *anchors*, which no other write does, while a contact merge
reuses :class:`TaskUpdated` because what it changes is contact membership, which
is an ordinary field of the task. Everything here is projected into
``field_history`` by ``HistoryService``.

**A task's text, status and contact changes share one event**, ``TaskUpdated``,
carrying ``changed_fields`` — not one event type per field. The phases that added
them were each worded as though there would be two classes, and this is the
deliberate divergence: a single ``PATCH`` may reword a task *and* complete it,
which is one write in one unit of work, and two events would announce two things
where one happened. ``JournalUpdated``, ``ContactUpdated``, ``RouteUpdated`` and
``GearItemUpdated`` all take this shape, and
``HistoryService._rows_from_changed_fields`` fans a ``changed_fields`` dict out
into one ``field_history`` row per field — so the user still reads a distinct
"text" line, a distinct "status" line and a distinct line per person in their
history, which is the whole of what per-field event types would have bought.

**Contact membership is a field, and journal links are not** — an asymmetry
worth stating, because the two look alike from a distance. A journal link has
structure to carry: :class:`TaskJournalLinked` has an ``origin``, because two
different writes cause the same fact, and it is half of the ordered pair a
retarget publishes. A contact link has neither. The specification calls it *"a
plain reference"* carrying no relationship type, role or attendance status, and
it has exactly one cause — somebody asking for it — since a create announces its
own contacts here and a contact delete cascades without anyone acting on the
task. There is nothing a dedicated type would carry that a ``changed_fields``
entry does not.

**Payloads are plain dictionaries, deliberately.** There are typed payload
models in :mod:`core_shared.models.outbox_events`, but that dispatch map exists
so *integration workers* can parse **inbound sync** payloads (``contact.``,
``journal_event.*``, ``immich_album.``, ``journal_review.``). No core domain
event is in it — ``JournalCreated``, ``JournalTagAssigned`` and
``ContactCreated`` are all absent — and no worker consumes task events. Adding a
model here would advertise a consumer that does not exist. What guards the shape
instead is a whole-key assertion in ``tests/unit/tasks/test_task_events.py``.

**The** ``DomainEvent`` **base below is a third copy**, matching the identical
ones in :mod:`app.core.journal.models.events` and
:mod:`app.core.contacts.models.events`. Nothing forces it: the publisher types
against the structural ``DomainEventProtocol``. Extracting one shared base is a
real improvement, but it would edit three domains in a single change — the shape
of diff this iteration's calibration rules single out as the expensive kind — so
it is recorded here as known duplication rather than repeated silently.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any, assert_never

from core_shared.models.history import Provenance
from core_shared.models.tasks import (
    IntervalRecurrence,
    NoDateRecurrence,
    SeriesRecurrence,
    TaskContactRepointing,
    TaskIcon,
    TaskJournalDetachment,
    TaskJournalRepointing,
    TaskRecurrence,
    TaskStatus,
)
from sqlalchemy.ext.asyncio import AsyncConnection

#: The prefix every contact-membership key carries.
#:
#: Named rather than inlined because a *third* place now has to agree about the
#: format: the contact history aggregation predicate
#: (``app.core.history.models``) selects a person's task records by matching
#: this key exactly, so a task reaches their activity feed. The service builds
#: the key, the projection recognises it, and that predicate reads it — one
#: definition, three readers.
CONTACT_FIELD_PREFIX = "contact:"


def contact_field_name(contact_id: int) -> str:
    """The ``changed_fields`` key a contact's membership is recorded under.

    One key **per contact** rather than a shared ``"contacts"`` field, following
    the collection prefixes ``journal_write_service`` already uses for nested
    rows (``plan:doc``, ``abseil:pitch``). The reason is the projection's dedup:
    history rows are written ``ON CONFLICT (event_id, entity_type, entity_id,
    field_name) DO NOTHING``, so two people sharing a field name would collide on
    all four columns and the second would be discarded as a redelivery of the
    first — one of them silently missing from the user's own history.

    A function rather than an f-string at the two call sites, because the
    service builds these keys and the projection will later have to recognise
    them, and a format that lives in two places is one that can drift.
    """
    return f"{CONTACT_FIELD_PREFIX}{contact_id}"


def journal_field_name(journal_id: int) -> str:
    """The ``field_history`` key an intermediate-journal link is recorded under.

    The same shape and the same reason as :func:`contact_field_name`: one key per
    journal, because a task can gain several and history rows dedup on
    ``(event_id, entity_type, entity_id, field_name)``. Two journals sharing a
    ``"journals"`` field would collide on all four columns and the second would be
    discarded as a redelivery of the first.

    **``origin`` is deliberately not in the key.** :class:`TaskJournalLinked`
    carries it — a link a person made and one a retarget retained are different
    facts — but a link and the :class:`TaskJournalUnlinked` that later removes it
    have to land under the *same* name to read as a pair, and an unlink has no
    origin to spell. ``journal:retarget:{id}`` followed by ``journal:{id}`` would
    show the user a removal with nothing added before it.

    Built by the projection for the link pair, whose journal id is a payload key
    rather than a ``changed_fields`` entry — and by
    :class:`TaskJournalLinksRepointed`, which does spell it, because a merge
    reports several link movements at once and carries them as fields. Two
    builders, one definition, which is the reason this is a function.
    """
    return f"journal:{journal_id}"


def recurrence_event_value(recurrence: TaskRecurrence | None) -> str | None:
    """A recurrence setting as events carry it: one string, ``None`` for none.

    ``no_date``, ``interval:2:week`` or ``series:{uuid}``. A string rather than
    an object because history keeps each side of a change as text.
    """
    match recurrence:
        case None:
            return None
        case NoDateRecurrence():
            return recurrence.mode.value
        case IntervalRecurrence(interval=interval):
            return f"{recurrence.mode.value}:{interval.count}:{interval.unit.value}"
        case SeriesRecurrence(series_id=series_id):
            return f"{recurrence.mode.value}:{series_id}"
        case _:
            assert_never(recurrence)


@dataclass(frozen=True)
class DomainEvent:
    """Base domain event with transaction support.

    ``transaction`` is part of the shape ``DomainEventProtocol`` requires and is
    carried for that conformance. It does **not** route the write:
    ``OutboxEventPublisher`` inserts on the connection it was constructed with
    and never reads this field. What actually puts an event in the same
    transaction as its write is that the DI container hands the publisher and
    the repositories the same request connection.
    """

    event_id: str
    occurred_at: datetime
    aggregate_id: int
    event_type: str
    event_data: dict[str, Any]
    transaction: AsyncConnection | None = None


@dataclass(frozen=True)
class TaskCreated(DomainEvent):
    """Event raised when a task is created.

    The aggregate is the **task**, keyed by its integer id. The history
    projection writes rows under that id into ``field_history.entity_id``, an
    ``Integer`` column, so aggregating under anything else — the due journal,
    say — would file a task's history against another entity.

    The payload carries the task as it was persisted: its text, its status, its
    list and due date, both anchors and **the people it was created with**. A
    task created in journals has no list and no due date; one created on a list
    has no creating journal and at most one of a due date and a due journal, so
    any of them may be ``None``. The due date travels as its ISO string, the
    form a subscriber reading it back through Redis sees.

    ``task_list_id`` and ``due_date`` have **no default**, for the reason
    ``contact_ids`` below has none: ``None`` is right for a journal-only create
    and a silent lie for a task made on a list. ``flagged`` and ``icon`` have
    none either, for the same reason: a create may set both, and a default of
    unflagged with no icon would misreport the one that did. The icon travels
    as its key, ``None`` for no icon.

    ``recurrence`` (in :func:`recurrence_event_value`'s form) and
    ``recurrence_of_task_id`` have no default for that reason too. The second is
    set on a recurring task's copy, and this event is the lasting record of it:
    the column forgets an original that is deleted.

    ``contact_ids`` answers the question the phase that wrote this class left
    open — whether a create naming contacts publishes one event or two. It
    publishes **one**, because a create is one write and because contact
    membership is a field of the task rather than an aggregate of its own (see
    the module docstring). Leaving it out was the alternative, and it would put a
    later unlink's "removed Sarah" line in a history with no "added Sarah" line
    anywhere before it.

    The value is the ids a link row was actually **written** for, in the order
    the caller named them — ``TaskCreationRecorder.link_contacts``' return, not the
    request's list. On a create the two coincide, since a new task has no links
    to collide with; taking the written set anyway keeps this event saying what
    happened rather than what was asked for, which is what every other payload
    here does.

    **It has no default**, unlike every other optional argument on these events.
    There is no safe one: ``[]`` is correct for the ordinary create and a lie for
    the one that named people, and the failure would be silent — a task with
    three people on it whose own creation event says nobody was involved.
    :class:`TaskJournalLinked`'s ``origin`` has no default for the same reason.
    """

    def __init__(
        self,
        *,
        task_id: int,
        user_id: str,
        text: str,
        status: TaskStatus,
        task_list_id: int | None,
        due_date: date | None,
        flagged: bool,
        icon: TaskIcon | None,
        creating_journal_id: int | None,
        due_journal_id: int | None,
        recurrence: TaskRecurrence | None,
        recurrence_of_task_id: int | None,
        contact_ids: Sequence[int],
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        super().__init__(
            event_id=f"task_created_{task_id}_{now.isoformat()}",
            occurred_at=now,
            aggregate_id=task_id,
            event_type="TaskCreated",
            event_data={
                "task_id": task_id,
                "user_id": user_id,
                "text": text,
                "status": status.value,
                "task_list_id": task_list_id,
                "due_date": None if due_date is None else due_date.isoformat(),
                "flagged": flagged,
                "icon": None if icon is None else icon.value,
                "creating_journal_id": creating_journal_id,
                "due_journal_id": due_journal_id,
                "recurrence": recurrence_event_value(recurrence),
                "recurrence_of_task_id": recurrence_of_task_id,
                # Copied into a ``list`` rather than stored as handed over: the
                # payload is a wire format, and a caller's tuple would serialise
                # to the same JSON while handing an in-process subscriber a type
                # a reader coming back through Redis never sees.
                "contact_ids": list(contact_ids),
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )


@dataclass(frozen=True)
class TaskUpdated(DomainEvent):
    """Event raised when a field of the task changes.

    Eight kinds of change reach this one type: a reword, a status move, a flag or
    icon change, a list task's due-date change, a recurrence ended by cancelling,
    a completion that found no next journal in the task's series (and its undoing),
    a contact being linked or unlinked, and a **contact merge** moving a task's
    people onto the survivor.
    They arrive from different write paths — :meth:`TaskService.update_task`
    owns text, status, flag, icon, due date and recurrence,
    :meth:`TaskService.link_contact` / :meth:`~TaskService.unlink_contact` own
    membership, and ``TaskContactMergeService`` owns the merge — but each is one
    write announcing one event.

    **The merge is here rather than in a type of its own**, unlike the journal
    merge's :class:`TaskJournalLinksRepointed`, and the difference is what the
    two merges change. A journal merge moves *anchors*, which nothing else
    moves, and can delete links; a contact merge only changes which people a
    task references, which is what a link and an unlink already change. Its
    payload is :func:`contact_repointing_changed_fields` — the absorbed person
    leaving and the survivor arriving, in the same ``contact:{id}`` vocabulary a
    manual link and unlink land under, so that a merge's removal and a person's
    removal of the same contact read as the same kind of line. The cost, stated
    because it is real: this payload does not say *which* merge moved the task,
    where ``TaskJournalLinksRepointed`` names both journals.

    **One event for one write**, carrying ``changed_fields`` in the
    ``{field: (old, new)}`` shape every other updated-event in this codebase
    uses. ``TaskService.update_task`` owns text and status precisely because a
    ``PATCH`` may carry both and JSON:API says a request is one change; the
    event follows that, rather than splitting a single unit of work into two
    announcements. See the module docstring for why this diverges from the
    phases' "event classes" wording, twice.

    **Contact membership is written as** ``{contact_field_name(id): (None, id)}``
    for a link and ``{...: (id, None)}`` for an unlink — the shape
    ``JournalTagAssigned`` already projects, where the absent side is the state
    the link did not have. The direction is carried by *position* alone, since
    ``_rows_from_changed_fields`` never reads the key, so a pair built the wrong
    way round renders a link as a removal in somebody's own history with nothing
    downstream able to notice. No contact name travels: the service holds an id,
    and reading a name would add a query to a method that performs none — and
    would fail on exactly the contact a user had just deleted, which is the one
    :meth:`~TaskService.unlink_contact` is most likely to be called about.

    **The flag and the icon** are ``flagged: (old_bool, new_bool)`` and
    ``icon: (old_key, new_key)``, where a key is the ``TaskIcon`` value and
    ``None`` is "no icon" — so a cleared icon is ``(key, None)``. The field names
    are the history labels; the web app words them.

    **A series that ran out** is ``stopped_series_name: (None, name)`` beside the
    status that completed the task, and ``(name, None)`` beside the one that
    reopens or cancels it. A retarget that reopens the task carries it on its own
    :class:`TaskDueJournalRetargeted` instead.

    **Only what actually moved is named.** Setting a task's text to the text it
    already has puts no ``text`` key here, so a subscriber never has to tell a
    real change from a resent value, and "every write publishes exactly one
    event" stays true without "…except when nothing changed" attached to it.

    **The pairs are ``(old, new)``, positionally.**
    ``HistoryService._rows_from_changed_fields`` guards
    ``len(change) == 2`` and then reads ``change[0]`` as the old value and
    ``change[1]`` as the new one — it never looks at a key name — so the order
    is the contract. Values must be JSON-serialisable scalars, because they
    reach that projection through ``outbox_events.event_data`` and a Redis
    stream: the caller passes ``TaskStatus.value``, not the enum member. **Not
    because ``json.dumps`` would refuse the member** — ``TaskStatus`` is a
    ``StrEnum`` and serialises identically, a correction to what this paragraph
    said before — but because the payload is a wire format, and a member in it
    hands an in-process subscriber a domain type where one reading the event
    back out of Redis gets a bare string. The tuples arrive there as lists,
    which is what the guard already expects.
    """

    def __init__(
        self,
        task_id: int,
        user_id: str,
        changed_fields: dict[str, Any],
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        super().__init__(
            event_id=f"task_updated_{task_id}_{now.isoformat()}",
            occurred_at=now,
            aggregate_id=task_id,
            event_type="TaskUpdated",
            event_data={
                "task_id": task_id,
                "user_id": user_id,
                "changed_fields": changed_fields,
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )


@dataclass(frozen=True)
class TaskDueJournalRetargeted(DomainEvent):
    """Event raised when a task's due journal moves to a different journal.

    **One of the two events a retarget publishes.** A retarget does two things —
    it moves the due anchor and retains the journal being left as an
    *intermediate* journal, the model's one automatic link — and this announces
    only the anchor move. The link is a :class:`TaskJournalLinked` of its own,
    the same type a manual attach publishes, carrying
    ``origin=TaskJournalLinkOrigin.RETARGET``.

    **The link goes out first, and this event second**, because
    :meth:`TaskService.retarget_due_journal` writes the link before it moves the
    anchor and each event is published directly after the write it announces. A
    consumer reading the pair therefore renders the trail in the order it
    happened. Pinned by
    ``test_the_link_and_the_move_are_published_in_that_order`` and, over the
    stored rows a consumer actually reads, by
    ``test_the_link_and_the_move_are_appended_in_that_order``.

    **The two keys that used to stand in for that link are gone.** While the link
    type did not exist, this payload carried ``auto_linked_journal_id`` (the
    journal retained) and ``auto_link_created`` (whether a row was written for
    it). The first is now the link event's ``journal_id``. The second is now the
    difference between publishing a link event and publishing none — which is the
    same fact expressed where a consumer can act on it, since a retarget only
    ever *adds* an intermediate link and never removes one, so a task retargeted
    A→B→A→C finds A still attached when it leaves it the second time and must not
    have "linked A" written into its history twice.

    **``changed_fields`` is built here, unlike** ``TaskUpdated``\\ **'s.** That
    event is handed a dict because its caller decides, field by field, what
    moved. Retargeting decides nothing of the sort: it always lands the task
    *not done*, so whether that is a *change* follows from the status it started
    in. Putting the rule here keeps one definition of it, and keeps a
    "not done → not done" line out of the user's history on every ordinary
    deferral — while a reopen, which the specification singles out as rarely
    what the user meant, reaches the stream rather than only the task row.
    """

    def __init__(
        self,
        task_id: int,
        user_id: str,
        previous_due_journal_id: int,
        due_journal_id: int,
        previous_status: TaskStatus,
        previous_stopped_series_name: str | None = None,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        changed_fields: dict[str, Any] = {
            "due_journal_id": (previous_due_journal_id, due_journal_id)
        }
        if previous_stopped_series_name is not None:
            changed_fields["stopped_series_name"] = (previous_stopped_series_name, None)
        if previous_status is not TaskStatus.NOT_DONE:
            # ``.value`` puts a plain ``str`` in the payload rather than a
            # ``TaskStatus``. **Not to keep ``json.dumps`` happy** — ``TaskStatus``
            # is a ``StrEnum``, so it serialises to the same ``"done"`` either
            # way, and the claim written the other way round elsewhere in this
            # module is wrong. The reason is that the payload is a wire format: a
            # member reaching it would hand an in-process subscriber a domain type
            # where one reading the same event back out of Redis gets a bare
            # string, which is exactly the difference this module exists to keep
            # invisible.
            changed_fields["status"] = (
                previous_status.value,
                TaskStatus.NOT_DONE.value,
            )
        super().__init__(
            event_id=f"task_due_journal_retargeted_{task_id}_{now.isoformat()}",
            occurred_at=now,
            aggregate_id=task_id,
            event_type="TaskDueJournalRetargeted",
            event_data={
                "task_id": task_id,
                "user_id": user_id,
                "changed_fields": changed_fields,
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )


@dataclass(frozen=True)
class TaskListMembershipChanged(DomainEvent):
    """Event raised when a task joins, leaves or moves between task lists.

    **One type for every membership change.** A journal-only task joining a
    list announces ``(None, list)``, a move between lists ``(old, new)`` and a
    removal ``(old, None)``: the same fact — ``task_list_id`` moved — so the
    history projection reads it as any other field change, through the handler
    :class:`TaskUpdated` uses.

    **The aggregate is the task, not either list.** The history this projects is
    the task's; a list's own history records its name, icon and archive state,
    never which tasks it holds.

    **Position is never carried.** A move lands the task at the bottom of its
    new list, but reordering is not history, so where it landed is not part of
    the announcement.

    **Leaving also announces the recurrence it cleared**, as ``recurrence`` from
    the setting to ``None``: only a list task may recur. A task that did not
    recur has no such entry.

    **``changed_fields`` is built here**, as :class:`TaskDueJournalRetargeted`
    builds its own, so the pair cannot be handed over the wrong way round.
    """

    def __init__(
        self,
        task_id: int,
        user_id: str,
        previous_task_list_id: int | None,
        task_list_id: int | None,
        cleared_recurrence: TaskRecurrence | None = None,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        changed_fields: dict[str, tuple[int | str | None, int | str | None]] = {
            "task_list_id": (previous_task_list_id, task_list_id)
        }
        if cleared_recurrence is not None:
            changed_fields["recurrence"] = (
                recurrence_event_value(cleared_recurrence),
                None,
            )
        super().__init__(
            event_id=f"task_list_membership_changed_{task_id}_{now.isoformat()}",
            occurred_at=now,
            aggregate_id=task_id,
            event_type="TaskListMembershipChanged",
            event_data={
                "task_id": task_id,
                "user_id": user_id,
                "changed_fields": changed_fields,
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )


class TaskJournalLinkOrigin(StrEnum):
    """Why an intermediate-journal link exists.

    Two writes produce the same fact about a task — a person attached a journal
    it was discussed in, or a retarget retained the journal it has just left, the
    model's one automatic link — so both publish :class:`TaskJournalLinked` and
    this says which happened.

    **This is not provenance, and the difference is the point.** ``source``
    records *who acted*; a retarget is something the user did, so a link derived
    from one performed in the browser is ``Provenance.UI``. ``SYSTEM`` is for a
    write no person triggered, such as an integration sync. What is derived is
    the link's *cause*, and naming it here lets a consumer separate the two
    without being told the wrong thing about the actor.

    ``RETARGET`` covers every automatic retain, not only the retarget call: a
    list task whose due journal is replaced or cleared by a plain edit — by
    another journal, a due date or nothing — retains the journal it left for
    the same reason, and a second value would only make every consumer learn a
    synonym.

    Lives beside the events rather than in ``core_shared.models.tasks``: it is
    payload vocabulary, not part of the task model, and nothing outside this
    backend reads it.
    """

    MANUAL = "manual"
    RETARGET = "retarget"


@dataclass(frozen=True)
class TaskJournalLinked(DomainEvent):
    """Event raised when a journal becomes one of a task's intermediate links.

    The specification's *"journal linked or unlinked"*. Only *intermediate*
    journals are linked this way, so the name needs no qualifier: the creating
    anchor is set once and never changes, and the due anchor moves by retargeting
    — which publishes :class:`TaskDueJournalRetargeted` for the move and this for
    the journal it retains.

    **Published only when a row was actually written.**
    ``add_intermediate_journal`` is idempotent, and a retarget only ever adds a
    link, so a task retargeted A→B→A→C leaves A a second time while A is still
    linked from the first departure. Announcing that would write the same link
    into the user's history twice, so the service publishes nothing when the
    repository reports no row was created. This is where the previous phase's
    ``auto_link_created`` flag went: the same fact, expressed as whether the
    event exists.

    **No journal title travels.** The service holds an id, and reading a title
    would add a query to a method that deliberately performs none.
    ``JournalTagAssigned`` projects as ``old_value=None, new_value=<the thing
    linked>``, a shape an id satisfies.

    **``event_id`` names the journal as well as the task**, unlike every other
    event here. Those are about the task, so two of a kind are separated by the
    clock; two links are not, because one task can gain several journals — and
    the history projection writes ``ON CONFLICT DO NOTHING`` over ``event_id``,
    so a collision would drop one link as a redelivery of the other.
    """

    def __init__(
        self,
        task_id: int,
        user_id: str,
        journal_id: int,
        origin: TaskJournalLinkOrigin,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        super().__init__(
            event_id=f"task_journal_linked_{task_id}_{journal_id}_{now.isoformat()}",
            occurred_at=now,
            aggregate_id=task_id,
            event_type="TaskJournalLinked",
            event_data={
                "task_id": task_id,
                "user_id": user_id,
                "journal_id": journal_id,
                # ``.value`` for the reason the status pairs carry it: the
                # payload is a wire format, and a ``StrEnum`` member in it hands
                # an in-process subscriber a domain type where a reader coming
                # back through Redis gets a bare string.
                "origin": origin.value,
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )


@dataclass(frozen=True)
class TaskJournalUnlinked(DomainEvent):
    """Event raised when an intermediate-journal link is removed from a task.

    **No ``origin``**, unlike its counterpart. That event has two causes and has
    to name one; this has exactly one — a user asking for the link to go. Of the
    other two ways a link row disappears, a journal **merge** announces itself as
    :class:`TaskJournalLinksRepointed` rather than as an unlink, because what
    happened to the task is that one journal became another; and a journal delete
    either cascades — for a journal-only task, removing the row without anybody
    acting on the task and publishing nothing — or, for a task on a list, is
    part of the :class:`TaskJournalLinksRemoved` that also reports its anchors.
    A key with one possible value would advertise a second case that does not
    exist.

    **Published only when a row was actually removed**, so a detach of a link
    that was not there is silent, as is the refusal a detach of an anchor raises.
    """

    def __init__(
        self,
        task_id: int,
        user_id: str,
        journal_id: int,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        super().__init__(
            event_id=f"task_journal_unlinked_{task_id}_{journal_id}_{now.isoformat()}",
            occurred_at=now,
            aggregate_id=task_id,
            event_type="TaskJournalUnlinked",
            event_data={
                "task_id": task_id,
                "user_id": user_id,
                "journal_id": journal_id,
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )


@dataclass(frozen=True)
class TaskJournalLinksRepointed(DomainEvent):
    """Event raised when a journal merge moves a task's links onto the survivor.

    One of the two events in this module a **task write path does not
    publish** (the other is :class:`TaskJournalLinksRemoved`, a journal
    delete's). The write lives in the journal domain — ``JournalMergeService`` re-points every
    link a task holds on the journal it is absorbing, because the anchors are
    ``ON DELETE RESTRICT`` and the intermediate links cascade — and the tasks
    domain publishes this so the affected tasks' own histories say what happened
    to them. Until it existed, a merged task's history read
    ``due_journal_id: A → B`` from an earlier retarget while the row said C, and
    nothing in between explained the jump.

    **It is deliberately not** :class:`TaskDueJournalRetargeted`. A merge is not
    a retarget: it does not force the status to *not done*, it can move the
    **creating** anchor, and it can *delete* links. Reusing that type would make
    a user's history claim they deferred a task they never touched.

    **The payload is** ``changed_fields``\\ **, like the retarget's**, and for
    the same reason: ``HistoryService._project_task_updated`` already turns one
    into a row per field, so this type needs a dispatch entry rather than a
    parallel projection shape. The vocabulary is the merge's own — the anchors
    carry ``(absorbed, survivor)``, and each intermediate link is a
    :func:`journal_field_name` row in the direction it moved, the same key a
    manual attach and detach land under so that a merge's removal and a person's
    removal of the same journal read as the same kind of line.

    **A link that moved is two rows, not one**, because the key names the
    journal: the absorbed journal leaves and the survivor arrives. A link
    collapsed as a duplicate, or moved and then dropped as redundant with an
    anchor, is the departure alone — in neither case did the task *gain* a link
    on the survivor, and announcing an arrival would claim it did. The two
    differ in where they leave the task and agree on what changed: a collapse
    keeps the survivor's link because the task already had one, a drop leaves it
    with none, and both lost the absorbed journal's link and gained nothing.
    History records the change rather than the state, which is why one summary
    serves both; see :class:`~core_shared.models.tasks.TaskJournalRepointing`.

    **Provenance is the merging user's**, not ``SYSTEM``. The merge is something
    a person did — in the browser or over MCP — and the tasks it moved are
    consequences of that action, so filing them under the system would tell that
    user's own history that part of what they did was not theirs. Same reasoning
    as the intermediate link a retarget retains.

    **``event_id`` names the absorbed journal as well as the task.** One merge
    publishes at most one of these per task, so the clock would do — but
    ``ReviewItemService.auto_merge_review_items`` performs several merges in one
    unit of work, and a task caught in two of them publishes two. Each merge
    absorbs a different journal, and the history projection writes
    ``ON CONFLICT DO NOTHING`` over ``event_id``, so naming it removes a
    collision that would otherwise drop one merge from the task's history.
    """

    def __init__(
        self,
        repointing: TaskJournalRepointing,
        source_journal_id: int,
        target_journal_id: int,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        super().__init__(
            event_id=(
                f"task_journal_links_repointed_{repointing.task_id}_"
                f"{source_journal_id}_{now.isoformat()}"
            ),
            occurred_at=now,
            aggregate_id=repointing.task_id,
            event_type="TaskJournalLinksRepointed",
            event_data={
                "task_id": repointing.task_id,
                "user_id": repointing.user_id,
                # The two journals are here as well as inside the pairs below
                # because they say *why* the fields moved — this task was caught
                # in a merge of these two journals — which no ``(old, new)`` pair
                # carries on its own.
                "source_journal_id": source_journal_id,
                "target_journal_id": target_journal_id,
                "changed_fields": _repointing_changed_fields(
                    repointing, source_journal_id, target_journal_id
                ),
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )


def _repointing_changed_fields(
    repointing: TaskJournalRepointing,
    source_journal_id: int,
    target_journal_id: int,
) -> dict[str, Any]:
    """The merge's outcome for one task, as field changes.

    Built here rather than by the caller for the reason
    :class:`TaskDueJournalRetargeted` builds its own: the mapping from "what the
    merge did" to "what a history row says" is a rule, and a rule spelt at the
    call site is one each future caller can spell differently.

    Every pair is ``(old, new)`` **positionally** —
    ``HistoryService._rows_from_changed_fields`` reads ``change[0]`` as the old
    value and never looks at the key — so a pair built the wrong way round would
    render the merge as having moved the task *out of* the surviving journal,
    with nothing downstream able to notice.

    The value object refuses a summary that records nothing, so this never
    returns an empty dict for a task the repository reported.
    """
    changed_fields: dict[str, Any] = {}
    if repointing.creating_anchor_moved:
        changed_fields["creating_journal_id"] = (source_journal_id, target_journal_id)
    if repointing.due_anchor_moved:
        changed_fields["due_journal_id"] = (source_journal_id, target_journal_id)
    if repointing.source_link_removed:
        changed_fields[journal_field_name(source_journal_id)] = (
            source_journal_id,
            None,
        )
    if repointing.target_link_added:
        changed_fields[journal_field_name(target_journal_id)] = (
            None,
            target_journal_id,
        )
    if repointing.target_link_removed:
        changed_fields[journal_field_name(target_journal_id)] = (
            target_journal_id,
            None,
        )
    return changed_fields


@dataclass(frozen=True)
class TaskJournalLinksRemoved(DomainEvent):
    """Event raised when a journal delete takes a list task's links with it.

    The second event a task write path does not publish, beside
    :class:`TaskJournalLinksRepointed`. A list task never blocks a journal
    delete: ``JournalService.delete_journal`` detaches it instead — nulling an
    anchor on the deleted journal and removing an intermediate link to it — and
    the tasks domain announces what that did to each task, so the task's own
    history says why its due journal went.

    **Not a retarget and not an edit.** Nothing moved *to* anything, the status
    is untouched and nobody acted on the task itself, so
    :class:`TaskDueJournalRetargeted` and :class:`TaskUpdated` would each tell a
    user's history something that did not happen.

    **The payload is** ``changed_fields`` **in the merge's vocabulary**, so the
    projection reuses ``_project_task_updated``: each lost anchor is
    ``(deleted, None)``, and a lost intermediate link is a
    :func:`journal_field_name` row ``(deleted, None)`` — the key a manual detach
    lands under, so the two read as the same kind of line. ``journal_id`` names
    the deleted journal beside the pairs, because it says *why* they moved.

    **Provenance is the deleting user's**, for the reason a merge's is: the
    delete is something a person (or their agent) did, and the tasks it changed
    are consequences of that action.

    **``event_id`` names the deleted journal as well as the task.** One delete
    publishes at most one of these per task, but a clean-up deleting several
    journals in one unit of work can detach one task from two of them, and the
    projection writes ``ON CONFLICT DO NOTHING`` over ``event_id``.
    """

    def __init__(
        self,
        detachment: TaskJournalDetachment,
        journal_id: int,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        super().__init__(
            event_id=(
                f"task_journal_links_removed_{detachment.task_id}_"
                f"{journal_id}_{now.isoformat()}"
            ),
            occurred_at=now,
            aggregate_id=detachment.task_id,
            event_type="TaskJournalLinksRemoved",
            event_data={
                "task_id": detachment.task_id,
                "user_id": detachment.user_id,
                "journal_id": journal_id,
                "changed_fields": _detachment_changed_fields(detachment, journal_id),
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )


def _detachment_changed_fields(
    detachment: TaskJournalDetachment, journal_id: int
) -> dict[str, Any]:
    """A journal delete's outcome for one list task, as field changes.

    Built here rather than by the caller for the reason
    :func:`_repointing_changed_fields` is. Every pair is ``(old, new)``
    positionally, and ``new`` is always ``None``: the journal is gone. The value
    object refuses a detachment that records nothing, so this never returns an
    empty dict for a task the repository reported.
    """
    changed_fields: dict[str, Any] = {}
    if detachment.creating_anchor_removed:
        changed_fields["creating_journal_id"] = (journal_id, None)
    if detachment.due_anchor_removed:
        changed_fields["due_journal_id"] = (journal_id, None)
    if detachment.link_removed:
        changed_fields[journal_field_name(journal_id)] = (journal_id, None)
    return changed_fields


def contact_repointing_changed_fields(
    repointing: TaskContactRepointing,
    source_contact_id: int,
    survivor_contact_id: int,
) -> dict[str, Any]:
    """A contact merge's outcome for one task, as field changes.

    Built here rather than by the caller for the reason
    :func:`_repointing_changed_fields` is: the mapping from "what the merge did"
    to "what a history row says" is a rule, and a rule spelt at the call site is
    one each future caller can spell differently. It is public where that one is
    private because the event it feeds is :class:`TaskUpdated` — reused rather
    than given a type of its own (see that class) — so the builder has no
    ``__init__`` to hide inside.

    **Two rows for a link that moved, one for a link that was collapsed.** The
    key names the person, so the absorbed contact leaves and the survivor
    arrives. A task that already referenced the survivor gained nothing, and
    claiming an arrival would tell that person's own history they were added to
    a task they were already on.

    Every pair is ``(old, new)`` **positionally** —
    ``HistoryService._rows_from_changed_fields`` reads ``change[0]`` as the old
    value and never looks at the key — so a pair built the wrong way round would
    render the merge as having taken the survivor *off* the task, with nothing
    downstream able to notice.
    """
    changed_fields: dict[str, Any] = {
        contact_field_name(source_contact_id): (source_contact_id, None)
    }
    if repointing.survivor_link_added:
        changed_fields[contact_field_name(survivor_contact_id)] = (
            None,
            survivor_contact_id,
        )
    return changed_fields


@dataclass(frozen=True)
class TaskDeleted(DomainEvent):
    """Event raised when a task is hard-deleted.

    **Deliberately minimal.** ``TaskService.delete_task`` reads nothing before
    deleting — one owner-scoped statement either removes a row or reports it
    absent — and that is a standing decision of this domain, because a read
    would add a round trip and a second way for the two to disagree. Enriching
    this payload with the task's text or anchors would undo it for the sake of a
    nicer history line, so the event says only that the task is gone.
    ``JournalDeleted`` carries no title either, for the same reason its
    projection needs a marker rather than a value.

    ``user_id`` is here because the task row is not: a task-scoped history read
    must resolve a hard-deleted task's history without it, so ownership has to
    travel on the event.
    """

    def __init__(
        self,
        task_id: int,
        user_id: str,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
        transaction: AsyncConnection | None = None,
    ):
        now = datetime.now(tz=UTC)
        super().__init__(
            event_id=f"task_deleted_{task_id}_{now.isoformat()}",
            occurred_at=now,
            aggregate_id=task_id,
            event_type="TaskDeleted",
            event_data={
                "task_id": task_id,
                "user_id": user_id,
                "source": source.value,
                "changed_by": changed_by,
            },
            transaction=transaction,
        )
