"""What every new task needs once its row is stored: its people and its event."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError

from app.core.contacts.models.exceptions import ContactNotFoundError
from app.core.tasks.models.events import TaskCreated
from app.core.tasks.services.driver_message import driver_message
from app.infrastructure.unit_of_work import savepoint

if TYPE_CHECKING:
    from collections.abc import Sequence

    from core_shared.models.history import Provenance
    from core_shared.models.tasks import Task
    from sqlalchemy.ext.asyncio import AsyncConnection

    from app.core.contacts.models.repositories import ContactRepository
    from app.core.tasks.models.repositories import TaskRepository
    from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher


class TaskCreationRecorder:
    """Links a stored task's contacts and announces that it was created.

    Shared by the creates in ``TaskService`` and the copies a recurring task
    leaves. The caller owns the unit of work.
    """

    def __init__(
        self,
        task_repo: TaskRepository,
        contact_repo: ContactRepository,
        event_publisher: OutboxEventPublisher,
    ) -> None:
        self.task_repo = task_repo
        self.contact_repo = contact_repo
        self.event_publisher = event_publisher

    async def link_and_announce(
        self,
        created: Task,
        contacts: Sequence[int],
        *,
        transaction: AsyncConnection,
        source: Provenance,
        changed_by: str,
    ) -> None:
        """Link a new task's contacts, then publish its ``TaskCreated``.

        Last, and deliberately: the event announces a create that finished,
        links included, following the journal tag service's ordering. It reads
        the *persisted* task because the id it carries exists only after the
        save, and that id is what the history projection files rows under.

        ``linked`` rather than ``contacts``: the payload names the ids a row was
        actually written for, as every other event here names what happened
        rather than what was asked for. The two coincide on a create — a new
        task has no links to collide with — which is exactly why taking the
        written set costs nothing and stops mattering only if that ever changes.
        """
        assert created.id is not None, "Task ID must be set after save"
        linked = await self.link_contacts(
            created.id, contacts, created.user_id, transaction
        )
        await self.event_publisher.publish(
            TaskCreated(
                task_id=created.id,
                user_id=created.user_id,
                text=created.text,
                status=created.status,
                task_list_id=created.task_list_id,
                due_date=created.due_date,
                flagged=created.flagged,
                icon=created.icon,
                creating_journal_id=created.creating_journal_id,
                due_journal_id=created.due_journal_id,
                recurrence=created.recurrence,
                recurrence_of_task_id=created.recurrence_of_task_id,
                contact_ids=linked,
                source=source,
                changed_by=changed_by,
                transaction=transaction,
            )
        )

    async def link_contacts(
        self,
        task_id: int,
        contact_ids: Sequence[int],
        user_id: str,
        transaction: AsyncConnection,
    ) -> list[int]:
        """Link every contact in one write, keeping the promised error.

        The same race as ``TaskService._save``, one row over: the contacts were proved
        to exist a few statements ago, and a delete since then must still read
        as ``ContactNotFoundError`` rather than as a raw integrity error.

        With one insert per contact the vanished id was whichever one was being
        written. A batched insert has to work it out, and **the id is found by
        re-reading rather than by parsing the error.** PostgreSQL does put it in
        the violation's ``DETAIL`` (``Key (contact_id)=(999) is not present…``),
        but that is prose: it is localised by ``lc_messages``, it is a driver's
        choice whether to surface it separately from the primary message, and
        matching against the wrong
        rendering of an error passes every test built on a hand-written one. A
        second ``SELECT`` on the ids the caller named answers the same question
        from data.

        **That re-read is what the savepoint is for.** PostgreSQL puts the whole
        transaction into a failed state on a constraint violation, so the lookup
        would itself raise ``InFailedSQLTransactionError``; wrapping the insert
        in a ``SAVEPOINT`` rolls back only the failed statement and leaves the
        connection usable. The integration test was mutation-checked against
        exactly that.

        If the re-read finds every contact still present, the violation is about
        something else and is re-raised untouched: naming an arbitrary id would
        send the caller looking for a contact that exists.
        """
        if not contact_ids:
            # Nothing to link, so the repository is not called at all — not even
            # for its ownership guard, which would otherwise cost a locking read
            # on every create that names no contacts. The guard still runs
            # whenever the method *is* called, empty list included; this is a
            # caller declining to make the call.
            return []

        wanted = list(contact_ids)
        try:
            async with savepoint(transaction):
                return await self.task_repo.add_contacts(task_id, wanted, user_id)
        except IntegrityError as error:
            if "contact_id" not in driver_message(error):
                raise
            known = await self.contact_repo.find_names_by_ids(wanted, user_id=user_id)
            missing = [cid for cid in wanted if cid not in known]
            if not missing:
                raise
            raise ContactNotFoundError(missing[0]) from error
