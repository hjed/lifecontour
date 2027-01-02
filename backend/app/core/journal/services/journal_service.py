"""Main journal service with transaction management and type dependency resolution."""

from collections.abc import Awaitable, Callable, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import structlog
from core_shared.models.history import Provenance
from core_shared.models.journals import (
    MAX_HIERARCHY_DEPTH,
    Journal,
    JournalCycleError,
    JournalHasAnchoredTasksError,
    JournalMaxDepthExceededError,
    JournalNotFoundError,
    JournalType,
    JournalValidationError,
)
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.models.events import ContactSummaryRefreshRequested
from app.core.journal.models.events import (
    JournalCreated,
    JournalDeleted,
    JournalTypeAdded,
    JournalTypeRemoved,
    JournalUpdated,
    format_event_date_range,
)
from app.core.journal.models.repositories import (
    JournalContactRelationshipRepository,
    JournalRepository,
)
from app.core.journal.services.journal_patch import JournalMutation, JournalPatch
from app.core.journal.services.journal_tag_hierarchy_service import (
    JournalTagHierarchyService,
)
from app.core.journal.services.journal_write_guard import guard_journal_write
from app.core.tasks.models.repositories import TaskAnchorRepository
from app.core.tasks.services.task_journal_deletion_service import (
    TaskJournalDeletionService,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import savepoint, transactional

logger = structlog.get_logger()


@dataclass(frozen=True)
class JournalDeletePreview:
    """What a journal delete would do to tasks on a list.

    Attributes:
        list_tasks_losing_link: How many list tasks link to the journal — as
            its creating or due journal, or by mention — and would lose that
            link. A list task due there would become undated.
        lists_losing_association: How many of the owner's lists are associated
            with the journal and would be left unassociated.
    """

    list_tasks_losing_link: int
    lists_losing_association: int


class JournalService:
    """
    Service for managing journals with type dependency resolution.

    Handles:
    - Journal CRUD operations with validation
    - Type dependency resolution (automatic type addition)
    - Hierarchy validation (max depth 5, cycle prevention)
    - Domain event publishing via outbox pattern
    """

    def __init__(
        self,
        journal_repo: JournalRepository,
        event_publisher: OutboxEventPublisher,
        contact_relationship_repo: JournalContactRelationshipRepository | None = None,
        tag_hierarchy: JournalTagHierarchyService | None = None,
        *,
        task_anchor_repo: TaskAnchorRepository,
        task_journal_deletion: TaskJournalDeletionService,
    ):
        """
        Initialize the journal service.

        Args:
            journal_repo: Repository for journal persistence
            event_publisher: Publisher for domain events (outbox pattern)
            contact_relationship_repo: Repository for contact relationships
            tag_hierarchy: Tag hierarchy service used to expand tag filters to
                their descendants. Without it, tag filtering stays flat.
            task_anchor_repo: Reads which tasks anchor a journal, for the delete
                guard. Required, unlike the two collaborators above: they
                degrade a feature when absent, whereas a delete that skipped
                this check would leave the model in a state the specification
                says is impossible. Keyword-only so the existing positional
                call sites keep working while the type checker names every one
                that must supply it.
            task_journal_deletion: The tasks domain's half of a delete: it
                detaches the list tasks that link to the journal (which never
                block it) and announces each, and counts them for the preview.
                Required for the same reason as the guard: a delete without it
                would hit the anchors' RESTRICT on the first list task.
        """
        self.journal_repo = journal_repo
        self.event_publisher = event_publisher
        self.contact_relationship_repo = contact_relationship_repo
        self.tag_hierarchy = tag_hierarchy
        self.task_anchor_repo = task_anchor_repo
        self.task_journal_deletion = task_journal_deletion

    @transactional
    async def create_journal(
        self,
        journal: Journal,
        transaction: AsyncConnection,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> Journal:
        """
        Create a new journal with validation.

        Validates hierarchy depth and cycles before creating the journal.
        Publishes JournalCreated event via outbox pattern.

        Args:
            journal: The journal to create
            transaction: Database transaction
            changed_by: Who/what made the change (for history provenance)
            source: Provenance of the change (for history provenance)

        Returns:
            The created journal with ID and timestamps

        Raises:
            JournalValidationError: If validation fails
            JournalMaxDepthExceededError: If hierarchy depth exceeds maximum
            JournalCycleError: If parent relationship would create a cycle
        """
        # Validate hierarchy if journal has a parent
        if journal.parent_id is not None:
            await self._validate_hierarchy(
                journal.parent_id, transaction, journal.user_id
            )

        # Save the journal
        try:
            saved_journal = await self.journal_repo.save(journal)
        except IntegrityError as e:
            raise JournalValidationError(
                "database", f"Database constraint violation: {e}"
            ) from e

        # Ensure journal has ID after save
        if saved_journal.id is None:
            raise JournalValidationError(
                "id", "Journal ID is required after save operation"
            )

        # Publish creation event
        event = JournalCreated(
            saved_journal.id,
            saved_journal.user_id,
            saved_journal.title,
            source=source,
            changed_by=changed_by,
            transaction=transaction,
        )
        await self.event_publisher.publish(event)

        logger.info(
            "Journal created",
            journal_id=saved_journal.id,
            user_id=saved_journal.user_id,
            title=saved_journal.title,
        )

        return saved_journal

    @transactional
    async def update_journal(
        self,
        journal: Journal,
        transaction: AsyncConnection,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> Journal:
        """
        Replace a journal's own fields with the whole state the caller sends.

        For a caller that holds the whole resource - a REST ``PUT``, an
        integration sync. A caller changing some fields should name them in a
        :class:`JournalPatch` and use :meth:`patch_journal`, or a field it
        copied from an older read will overwrite a newer value. See
        :meth:`modify_journal` for the write itself.
        """
        if journal.id is None:
            raise JournalValidationError("id", "Journal ID is required for update")

        async def _replace(_stored: Journal) -> Journal:
            return journal

        return await self._modify_existing(
            journal.id,
            _replace,
            transaction,
            changed_by=changed_by,
            source=source,
            expected_etags=expected_etags,
        )

    @transactional
    async def patch_journal(
        self,
        journal_id: int,
        patch: JournalPatch,
        transaction: AsyncConnection,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> Journal:
        """Change the fields ``patch`` names, and nothing else.

        Applied to the journal as read under its row lock, so a change somebody
        else committed to a field the patch does not name is kept, whenever it
        landed. See :meth:`modify_journal`.
        """

        async def _apply(stored: Journal) -> Journal:
            return patch.applied_to(stored)

        return await self._modify_existing(
            journal_id,
            _apply,
            transaction,
            changed_by=changed_by,
            source=source,
            expected_etags=expected_etags,
        )

    async def _modify_existing(
        self,
        journal_id: int,
        mutate: Callable[[Journal], Awaitable[Journal]],
        transaction: AsyncConnection,
        *,
        changed_by: str,
        source: Provenance,
        expected_etags: Sequence[str] | None,
    ) -> Journal:
        """:meth:`modify_journal` for a mutation that always writes."""
        saved = await self.modify_journal(
            journal_id,
            mutate,
            transaction,
            changed_by=changed_by,
            source=source,
            expected_etags=expected_etags,
        )
        if saved is None:
            raise ValueError(f"The update of journal {journal_id} wrote nothing")
        return saved

    @transactional
    async def modify_journal(
        self,
        journal_id: int,
        mutate: JournalMutation,
        transaction: AsyncConnection,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
        expected_etags: Sequence[str] | None = None,
    ) -> Journal | None:
        """
        Read-modify-write a journal's own fields under its row lock.

        The one write path every update of the journal row goes through:
        lock it (refusing a stale ``expected_etags``), read it, have ``mutate``
        build the journal to save from that read, and save. Because the read
        happens under the lock, nothing ``mutate`` builds on can have moved by
        the time it is written. ``mutate`` is handed a copy, and may return
        ``None`` to write nothing at all - the decision to skip is then made
        against the locked read too.

        Computes field-level ``changed_fields`` as ``{field: (old, new)}`` pairs by
        diffing the persisted journal against ``journal`` (mirroring the contact
        ``_calculate_changed_fields`` pattern), validates hierarchy if ``parent_id``
        changed, and publishes a ``JournalUpdated`` event carrying those pairs via
        the outbox pattern. The history projection records one row per changed
        field; an update that changes nothing produces no history.

        Args:
            journal_id: The journal to update
            mutate: Builds the journal to save from the stored one
            transaction: Database transaction
            changed_by: Who/what made the change (for history provenance)
            source: Provenance of the change (for history provenance)
            expected_etags: Optional entity-tags the caller expects the journal
                to be at, from ``If-Match`` (REST) or ``expected_version``
                (MCP). ``None`` writes unconditionally, as every caller did
                before conditional writes existed.

        Returns:
            The updated journal, or ``None`` if ``mutate`` chose not to write

        Raises:
            JournalValidationError: If validation fails or journal has no ID
            JournalNotFoundError: If journal doesn't exist
            PreconditionFailedError: If ``expected_etags`` names a version the
                journal has already moved on from
            JournalMaxDepthExceededError: If hierarchy depth exceeds maximum
            JournalCycleError: If parent relationship would create a cycle
        """
        # Lock before anything is read, and refuse a stale write, holding the
        # row lock for the rest of this unit of work so the version cannot move
        # between the check and the save - or between the read below and the
        # save, which an unconditional write needs just as much.
        await guard_journal_write(self.journal_repo, journal_id, expected_etags)

        # Load the persisted journal so the service owns the change calculation.
        existing_journal = await self.journal_repo.find_by_id(journal_id)
        if existing_journal is None:
            raise JournalNotFoundError(journal_id)

        journal = await mutate(deepcopy(existing_journal))
        if journal is None:
            return None
        if journal.id != journal_id:
            raise JournalValidationError(
                "id",
                f"A mutation of journal {journal_id} returned journal {journal.id}",
            )

        # An update may not move a journal to a different user. ``_update``
        # writes user_id straight from the entity it is handed and
        # ``_calculate_changed_fields`` does not diff it, so without this the
        # row was re-owned silently and no history recorded it. The calendar
        # sync reaches exactly that: ``_process_journal_updated`` rebuilds the
        # journal taking parent_id and order from the stored row but user_id
        # from the event payload, so a journal whose calendar belongs to
        # somebody else was re-owned to them on the next sync — the
        # cross-account edge of #1312, arrived at from the other end.
        if journal.user_id != existing_journal.user_id:
            raise JournalValidationError(
                "user_id", "A journal's owner cannot be changed"
            )

        changed_fields = self._calculate_changed_fields(existing_journal, journal)

        # Validate hierarchy if parent_id is being changed. The owner comes off
        # the persisted row; the guard above is what makes that the same as the
        # entity's own, rather than something to be trusted from the caller.
        if "parent_id" in changed_fields and journal.parent_id is not None:
            await self._validate_hierarchy(
                journal.parent_id,
                transaction,
                existing_journal.user_id,
                journal.id,
            )

        # Save the updated journal
        try:
            saved_journal = await self.journal_repo.save(journal)
        except IntegrityError as e:
            raise JournalValidationError(
                "database", f"Database constraint violation: {e}"
            ) from e

        # Ensure journal ID is set (should always be true for updates)
        assert saved_journal.id is not None, "Journal ID must be set after update"

        # Publish update event
        event = JournalUpdated(
            saved_journal.id,
            changed_fields,
            source=source,
            changed_by=changed_by,
            transaction=transaction,
        )
        await self.event_publisher.publish(event)

        # Trigger summary refresh for any associated contacts
        if self.contact_relationship_repo is not None:
            relationships = await self.contact_relationship_repo.get_by_journal(
                saved_journal.id
            )
            for rel in relationships:
                await self.event_publisher.publish(
                    ContactSummaryRefreshRequested(
                        rel.contact_id, transaction=transaction
                    )
                )

        logger.info(
            "Journal updated",
            journal_id=saved_journal.id,
            changed_fields=list(changed_fields.keys()),
        )

        return saved_journal

    @transactional
    async def delete_journal(
        self,
        journal_id: int,
        transaction: AsyncConnection,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> int:
        """
        Delete a journal.

        Publishes JournalDeleted event via outbox pattern.
        Note: Type data and relationships are cascade deleted by database constraints.

        Args:
            journal_id: The ID of the journal to delete
            transaction: Database transaction
            changed_by: Who/what made the change (for history provenance)
            source: Provenance of the change (for history provenance)

        Returns:
            How many tasks on a list lost a link to the journal. A list task
            never blocks the delete: its anchor on the journal is nulled (a task
            due there becomes undated) and its mention of it removed.

        Raises:
            JournalNotFoundError: If journal doesn't exist
            JournalHasAnchoredTasksError: If any task with no list is anchored
                to the journal as its creating or due journal, whatever that
                task's status
        """
        # Locked before its external records are read: a worker recording another
        # one holds the journal, and would otherwise finish unseen.
        await self.journal_repo.lock_and_get_updated_at(journal_id)
        journal = await self.journal_repo.find_by_id(journal_id)
        if journal is None:
            raise JournalNotFoundError(journal_id)

        # A journal-only task can never exist without both of its journal
        # anchors, so a journal anchoring one cannot be deleted. Checked before
        # anything else is read or written: the refusal is total, so nothing
        # else is worth doing — not even detaching the list tasks below.
        await self._refuse_if_tasks_are_anchored(journal_id)

        # Fetch external event IDs before deletion so workers know what to
        # delete. Filed under the integration that owns the calendar each link
        # hangs off, because that is all a worker has to find its own by: the
        # link itself is about to be cascade-deleted with the journal.
        #
        # A calendar the Google worker created and syncs carries no recorded
        # source, so the id it syncs under stands in for one. A calendar with
        # neither belongs to the user alone; its link is left out, since no
        # worker could act on it and every key here is an instruction to.
        #
        # Events the journal absorbed by merging (its merged aliases) go with
        # it, filed the same way: once the journal and its aliases are gone,
        # anything left upstream would be imported again as a new journal.
        stmt = text("""
            WITH event_ids AS (
                SELECT external_event_id, calendar_id
                FROM journal_external_event_links
                WHERE journal_id = :journal_id AND external_event_id IS NOT NULL
                UNION ALL
                SELECT external_id, calendar_id
                FROM journal_merged_aliases
                WHERE journal_id = :journal_id AND calendar_id IS NOT NULL
            )
            SELECT e.external_event_id,
                   e.calendar_id,
                   c.google_calendar_id,
                   COALESCE(
                       c.integration_source,
                       CASE
                           WHEN c.google_calendar_id IS NOT NULL THEN 'google'
                       END
                   ) AS integration_source
            FROM event_ids e
            JOIN calendars c ON e.calendar_id = c.id
        """)
        result = await transaction.execute(stmt, {"journal_id": journal_id})
        external_identifiers: dict[str, list[dict[str, Any]]] = {}
        for row in result.fetchall():
            if row.integration_source is None:
                continue
            external_identifiers.setdefault(row.integration_source, []).append(
                {
                    "external_event_id": row.external_event_id,
                    "calendar_id": str(row.calendar_id),
                    "google_calendar_id": row.google_calendar_id,
                }
            )

        # Delete the journal. The guard above is check-then-act, so a task
        # anchored to this journal can still commit in the window between them:
        # the anchors' ON DELETE RESTRICT catches it, and the violation is
        # turned back into the same explanatory refusal rather than escaping.
        #
        # The SAVEPOINT is what makes that possible. A failed statement poisons
        # its transaction, so without one the re-check could not run at all —
        # PostgreSQL would refuse it, and the caller would get an aborted
        # transaction instead of an explanation. It confines the delete because
        # the repositories and `transaction` are one request-scoped connection
        # resolved from a single Dishka scope; a service built by hand from
        # repositories on some *other* connection would leave the savepoint
        # covering nothing.
        #
        # List tasks never block: each loses its links to the journal first,
        # inside the same savepoint, so a delete that fails takes the detach and
        # its events back with it and a caller that catches the refusal can
        # never keep half of a delete.
        try:
            async with savepoint(transaction):
                list_tasks_unlinked = await self._detach_list_tasks_and_delete(
                    journal_id,
                    transaction,
                    user_id=journal.user_id,
                    source=source,
                    changed_by=changed_by,
                )
        except IntegrityError:
            # Tasks anchored now? Then that is the explanation.
            await self._refuse_if_tasks_are_anchored(journal_id)
            # Nothing blocks it any more, so whatever stopped the delete has
            # since gone — the racing journal-only task was cancelled,
            # retargeted or deleted in its turn, or a list task linked to the
            # journal after the detach and is detached now. Retrying once gives
            # the caller the deletion they asked for instead of a 500 about a
            # row that no longer exists. Once, not in a loop: a second failure
            # is a constraint the guard cannot explain, and it propagates
            # untouched.
            async with savepoint(transaction):
                list_tasks_unlinked = await self._detach_list_tasks_and_delete(
                    journal_id,
                    transaction,
                    user_id=journal.user_id,
                    source=source,
                    changed_by=changed_by,
                )

        # Publish deletion event
        event = JournalDeleted(
            journal_id,
            user_id=journal.user_id,
            external_identifiers=external_identifiers,
            # The journal was read above to validate it exists, so its days cost
            # nothing to carry — and after this statement nothing can read them.
            event_date_range=journal.event_date_range,
            source=source,
            changed_by=changed_by,
            transaction=transaction,
        )
        await self.event_publisher.publish(event)

        logger.info(
            "Journal deleted",
            journal_id=journal_id,
            list_tasks_unlinked=list_tasks_unlinked,
        )
        return list_tasks_unlinked

    async def _detach_list_tasks_and_delete(
        self,
        journal_id: int,
        transaction: AsyncConnection,
        *,
        user_id: str,
        source: Provenance,
        changed_by: str,
    ) -> int:
        """Detach the list tasks, unassociate the lists, then delete the row.

        One attempt. The lists come after the tasks because the detach locks
        the journal and its tasks first; see
        ``TaskJournalDeletionService.unassociate_lists`` for the order.
        """
        unlinked = await self.task_journal_deletion.remove_list_task_links(
            journal_id=journal_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )
        await self.task_journal_deletion.unassociate_lists(
            journal_id=journal_id,
            user_id=user_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )
        await self.journal_repo.delete(journal_id)
        return unlinked

    async def preview_delete(self, journal_id: int) -> JournalDeletePreview:
        """What deleting this journal would do to tasks and lists, without doing it.

        The confirmation's number: how many list tasks would lose their link to
        the journal. Journal-only blockers are not part of it — the delete names
        those itself, in its refusal. Beside it, how many of the owner's lists
        would be left unassociated. A read, so no transaction; unscoped like
        the delete, whose callers check ownership first.

        Raises:
            JournalNotFoundError: If journal doesn't exist
        """
        journal = await self.journal_repo.find_by_id(journal_id)
        if journal is None:
            raise JournalNotFoundError(journal_id)
        return JournalDeletePreview(
            list_tasks_losing_link=(
                await self.task_journal_deletion.count_list_task_links(journal_id)
            ),
            lists_losing_association=(
                await self.task_journal_deletion.count_associated_lists(
                    journal_id, journal.user_id
                )
            ),
        )

    async def _refuse_if_tasks_are_anchored(self, journal_id: int) -> None:
        """Raise if any journal-only task is anchored to this journal, naming each.

        Returns quietly when nothing is anchored, which is also what makes it
        usable as the backstop after an ``IntegrityError``: a violation it
        cannot explain leaves the original error to be re-raised untouched, so
        an unrelated broken constraint is never reported as a task conflict.
        """
        blocking_tasks = await self.task_anchor_repo.find_tasks_anchored_to_journal(
            journal_id
        )
        if not blocking_tasks:
            return

        logger.info(
            "Journal deletion refused: tasks are anchored to it",
            journal_id=journal_id,
            blocking_task_ids=[task.task_id for task in blocking_tasks],
        )
        raise JournalHasAnchoredTasksError(journal_id, tuple(blocking_tasks))

    async def get_journal(self, journal_id: int) -> Journal | None:
        """
        Get a journal by ID, **without** scoping it to an owner.

        For callers with no acting user — integration workers and stream
        consumers. Anything serving a user's request wants
        :meth:`get_journal_for_user`; reading here and comparing ``user_id``
        afterwards is exactly the shape issue #1267 was.

        Args:
            journal_id: The ID of the journal to retrieve

        Returns:
            The journal if found, None otherwise
        """
        return await self.journal_repo.find_by_id(journal_id)

    async def get_journal_for_user(
        self, journal_id: int, user_id: str
    ) -> Journal | None:
        """
        Get a journal by ID, scoped to the user who owns it.

        The scoping happens in the repository's SQL, so a journal belonging to
        somebody else arrives as ``None`` — the same answer as one that does not
        exist, which is what lets callers refuse both with a plain 404 and
        disclose nothing by the difference.

        Args:
            journal_id: The ID of the journal to retrieve
            user_id: The acting user

        Returns:
            The journal if it exists and belongs to ``user_id``, None otherwise
        """
        return await self.journal_repo.find_by_id_for_user(journal_id, user_id)

    async def find_journals_by_ids_for_user(
        self, user_id: str, journal_ids: list[int]
    ) -> list[Journal]:
        """Batch-load journals by ID, scoped to a user."""
        return await self.journal_repo.find_by_ids_for_user(user_id, journal_ids)

    async def get_journals_by_ids_for_user(
        self,
        user_id: str,
        journal_ids: list[int],
        offset: int = 0,
        limit: int = 20,
    ) -> list[Journal]:
        """Get journals by IDs for a user with ordering and pagination."""
        return await self.journal_repo.get_by_ids_for_user(
            user_id=user_id,
            journal_ids=journal_ids,
            limit=limit,
            offset=offset,
        )

    async def count_journals_by_ids_for_user(
        self, user_id: str, journal_ids: list[int]
    ) -> int:
        """Count journals by IDs for a user."""
        return await self.journal_repo.count_by_ids_for_user(user_id, journal_ids)

    async def count_children_for_parents(
        self, user_id: str, parent_ids: list[int]
    ) -> dict[int, int]:
        """Count direct children for each parent journal ID for a user."""
        return await self.journal_repo.count_children_for_parents(
            user_id=user_id, parent_ids=parent_ids
        )

    async def find_descendants_for_user(
        self,
        user_id: str,
        ancestor_ids: list[int],
        max_depth: int = 5,
    ) -> list[Journal]:
        """Find all descendant journals for the given ancestor journals, scoped to a user."""
        return await self.journal_repo.find_descendants_for_user(
            user_id=user_id,
            ancestor_ids=ancestor_ids,
            max_depth=max_depth,
        )

    async def get_journals_paginated(
        self,
        user_id: str,
        offset: int = 0,
        limit: int = 20,
        journal_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        contact_id: str | None = None,
        tag_ids: list[str] | None = None,
        calendar_id: str | None = None,
        parent_id: int | None = None,
        search: str | None = None,
    ) -> list[Journal]:
        """
        Get journals for a user with pagination and filtering.

        Args:
            user_id: The user ID to filter by
            offset: Number of journals to skip
            limit: Maximum number of journals to return
            journal_type: Optional journal type to filter by (e.g., "MOOD_RATING", "EVENT")
            start_date: Optional start date filter (ISO format)
            end_date: Optional end date filter (ISO format)
            contact_id: Optional contact ID to filter journals by
            tag_ids: Optional tag IDs to filter journals by. Each is expanded to
                include its descendant tags, and a journal matching any of the
                resulting tags is returned.
            calendar_id: Optional calendar ID to filter journals by
            parent_id: Optional parent journal ID to filter by (None for root journals)
            search: Optional search query for full-text search

        Returns:
            List of journals matching the filter criteria
        """
        return await self.journal_repo.get_all(
            user_id=user_id,
            limit=limit,
            offset=offset,
            journal_type=journal_type,
            start_date=start_date,
            end_date=end_date,
            contact_id=contact_id,
            tag_ids=await self._expand_tag_ids_with_descendants(tag_ids, user_id),
            calendar_id=calendar_id,
            parent_id=parent_id,
            search=search,
        )

    async def _expand_tag_ids_with_descendants(
        self, tag_ids: list[str] | None, user_id: str
    ) -> list[str] | None:
        """Expand tag IDs to include all of the user's descendant tag IDs.

        Filtering by a parent tag therefore also returns journals tagged with any
        descendant, matching ``ContactService._expand_tag_ids_with_descendants``.

        Ids are coerced via ``str`` on the way in and out, so callers holding
        ``UUID`` objects expand correctly rather than being silently skipped, the
        return value always honours the declared ``list[str]``, and a tag named
        both ways collapses to one entry. An id that is not a well-formed UUID is
        left out of the hierarchy lookup but kept in the returned filter, so it
        narrows the result set instead of widening it; the REST layer rejects
        such ids with a 400 before reaching here. Another user's tag id is kept
        the same way: it has no descendants among this user's tags and matches
        none of their journals, so the filter answers nothing rather than
        disappearing.
        """
        if not tag_ids:
            return tag_ids
        if self.tag_hierarchy is None:
            return [str(tag_id) for tag_id in tag_ids]

        expanded = dict.fromkeys(str(tag_id) for tag_id in tag_ids)
        parsed_ids = []
        for tag_id in expanded:
            try:
                parsed_ids.append(UUID(tag_id))
            except ValueError:
                continue

        descendants = await self.tag_hierarchy.get_all_descendants_bulk(
            parsed_ids, user_id=user_id
        )
        for descendant in descendants:
            if descendant.id is not None:
                expanded[str(descendant.id)] = None

        return list(expanded)

    async def get_journals_count(
        self,
        user_id: str,
        journal_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        contact_id: str | None = None,
        tag_ids: list[str] | None = None,
        calendar_id: str | None = None,
        parent_id: int | None = None,
        search: str | None = None,
    ) -> int:
        """
        Get total count of journals for a user with filtering.

        Args:
            user_id: The user ID to count journals for
            journal_type: Optional journal type to filter by
            start_date: Optional start date filter (ISO format)
            end_date: Optional end date filter (ISO format)
            contact_id: Optional contact ID to filter journals by
            tag_ids: Optional tag IDs to filter journals by (expanded to descendants)
            calendar_id: Optional calendar ID to filter journals by
            parent_id: Optional parent journal ID to filter by
            search: Optional search query for full-text search

        Returns:
            Total count of journals matching the filter criteria
        """
        # If any filters are applied, use the count_all method for efficiency
        if any(
            [
                journal_type,
                start_date,
                end_date,
                contact_id,
                tag_ids,
                calendar_id,
                parent_id,
                search,
            ]
        ):
            return await self.journal_repo.count_all(
                user_id,
                journal_type=journal_type,
                start_date=start_date,
                end_date=end_date,
                contact_id=contact_id,
                tag_ids=await self._expand_tag_ids_with_descendants(tag_ids, user_id),
                calendar_id=calendar_id,
                parent_id=parent_id,
                search=search,
            )
        return await self.journal_repo.count_by_user(user_id)

    def _calculate_changed_fields(
        self, existing_journal: Journal, updated_journal: Journal
    ) -> dict[str, Any]:
        """Calculate base-field changes between two journals as ``(old, new)`` pairs.

        Mirrors the contact ``_calculate_changed_fields`` pattern. Only fields that
        actually changed are returned, so an update that changes nothing yields an
        empty dict (and therefore no history). Values are JSON-round-trippable
        scalars because they travel through the outbox/Redis to the projection.
        """
        changed_fields: dict[str, Any] = {}

        def _add_if_changed(field: str, old: Any, new: Any) -> None:
            if old != new:
                changed_fields[field] = (old, new)

        _add_if_changed("title", existing_journal.title, updated_journal.title)
        _add_if_changed("content", existing_journal.content, updated_journal.content)
        _add_if_changed(
            "parent_id", existing_journal.parent_id, updated_journal.parent_id
        )
        _add_if_changed("order", existing_journal.order, updated_journal.order)

        if existing_journal.event_date_range != updated_journal.event_date_range:
            changed_fields["event_date_range"] = (
                format_event_date_range(existing_journal.event_date_range),
                format_event_date_range(updated_journal.event_date_range),
            )

        return changed_fields

    async def _validate_hierarchy(
        self,
        parent_id: int,
        transaction: AsyncConnection,
        user_id: str,
        journal_id: int | None = None,
    ) -> None:
        """
        Validate hierarchy constraints.

        Checks:
        1. Parent exists **and belongs to** ``user_id``
        2. Maximum depth not exceeded (5 levels)
        3. No cycles (parent cannot be a descendant of the journal)

        Args:
            parent_id: The parent journal ID
            transaction: Database transaction
            user_id: The owner the parent must belong to — the owner of the
                journal being written, which is where ``parent_id`` came from
            journal_id: The journal ID (for cycle detection, None for new journals)

        Raises:
            JournalNotFoundError: If the parent doesn't exist, or belongs to
                somebody else
            JournalMaxDepthExceededError: If depth exceeds maximum
            JournalCycleError: If parent relationship would create a cycle
        """
        # Overlapping hierarchy changes queue here, so the walks below read
        # every earlier change committed; see ``lock_hierarchy``.
        await self.journal_repo.lock_hierarchy(user_id)

        # Validate the parent exists *and is the caller's own*. Resolving it
        # unscoped accepted any id in the table, so a journal could be hung off
        # a stranger's: a child its owner can neither see nor delete, with the
        # hierarchy then spanning two accounts (issue #1312). Somebody else's
        # journal raises exactly what a non-existent one raises, so the refusal
        # cannot be used to discover which ids are real.
        parent = await self.journal_repo.find_by_id_for_user(parent_id, user_id)
        if parent is None:
            raise JournalNotFoundError(parent_id)

        # The two walks below stay unscoped: they only ever go *upward* from a
        # parent already proven to be this user's, and in a correctly-scoped
        # tree every ancestor above it is theirs too. Against a legacy
        # cross-account edge, unscoped is the conservative direction — it can
        # over-count depth or find extra cycles, i.e. reject more, never accept
        # more.

        # Check maximum depth
        parent_depth = await self.journal_repo.get_depth(parent_id)
        if parent_depth >= MAX_HIERARCHY_DEPTH:
            raise JournalMaxDepthExceededError(
                max_depth=MAX_HIERARCHY_DEPTH,
                attempted_depth=parent_depth + 1,
            )

        # Check for cycles (parent cannot be a descendant of the journal, or the journal itself)
        if journal_id is not None:
            if parent_id == journal_id:
                raise JournalCycleError(
                    journal_id=journal_id,
                    parent_id=parent_id,
                )

            ancestors = await self.journal_repo.get_ancestors(parent_id)
            ancestor_ids = [a.id for a in ancestors if a.id is not None]
            if journal_id in ancestor_ids:
                raise JournalCycleError(
                    journal_id=journal_id,
                    parent_id=parent_id,
                )

    @transactional
    async def add_type_to_journal(
        self,
        journal_id: int,
        journal_type: JournalType,
        transaction: AsyncConnection,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> list[JournalType]:
        """
        Add a type to a journal with automatic dependency resolution.

        When a type is added, all its dependent types are automatically added as well.
        For example, adding CANYONING automatically adds BUSHWALKING, ABSEILING_TRIP,
        OUTDOOR_ACTIVITY, and FITNESS (in Iteration 4.5).

        Type-specific data rows are created with NULL values for optional fields.
        The caller is responsible for populating the type-specific data.

        Args:
            journal_id: The journal ID
            journal_type: The type to add
            transaction: Database transaction

        Returns:
            List of all types that were added (including dependencies)

        Raises:
            JournalNotFoundError: If journal doesn't exist
            JournalValidationError: If type addition fails

        Example:
            # In Iteration 4 (base types only):
            types_added = await service.add_type_to_journal(
                journal_id=1,
                journal_type=JournalType.EVENT,
                transaction=conn
            )
            # Returns: [JournalType.EVENT]

            # In Iteration 4.5 (with fitness types):
            types_added = await service.add_type_to_journal(
                journal_id=1,
                journal_type=JournalType.CANYONING,
                transaction=conn
            )
            # Returns: [JournalType.CANYONING, JournalType.BUSHWALKING,
            #           JournalType.ABSEILING_TRIP, JournalType.OUTDOOR_ACTIVITY,
            #           JournalType.FITNESS]
        """
        # Validate journal exists
        journal = await self.journal_repo.find_by_id(journal_id)
        if journal is None:
            raise JournalNotFoundError(journal_id)

        # The journal's types are part of what a read of it returns, so the
        # aggregate's version has to move with them. Done before the type-data
        # rows are written (by the caller) so every writer takes the journal's
        # lock first and none can deadlock against a conditional update.
        await self.journal_repo.touch(journal_id)

        # Get all types to add (including dependencies)
        types_to_add = self._resolve_type_dependencies(journal_type)

        # Add each type and publish events
        # Note: Type-specific data creation is handled by the caller
        # This service only tracks which types are added
        for jtype in types_to_add:
            event = JournalTypeAdded(
                journal_id,
                jtype.value,
                source=source,
                changed_by=changed_by,
                transaction=transaction,
            )
            await self.event_publisher.publish(event)

            logger.info(
                "Journal type added",
                journal_id=journal_id,
                journal_type=jtype.value,
            )

        return types_to_add

    @transactional
    async def remove_type_from_journal(
        self,
        journal_id: int,
        journal_type: JournalType,
        transaction: AsyncConnection,
        changed_by: str = "system",
        source: Provenance = Provenance.SYSTEM,
    ) -> None:
        """
        Remove a type from a journal.

        Note: This method does NOT validate that dependent types are removed first.
        The caller is responsible for ensuring type dependencies are respected.
        Type-specific data deletion is handled by database CASCADE constraints.

        Args:
            journal_id: The journal ID
            journal_type: The type to remove
            transaction: Database transaction

        Raises:
            JournalNotFoundError: If journal doesn't exist
        """
        # Validate journal exists
        journal = await self.journal_repo.find_by_id(journal_id)
        if journal is None:
            raise JournalNotFoundError(journal_id)

        await self.journal_repo.touch(journal_id)

        # Publish type removed event
        # Note: Type-specific data deletion is handled by database CASCADE
        event = JournalTypeRemoved(
            journal_id,
            journal_type.value,
            source=source,
            changed_by=changed_by,
            transaction=transaction,
        )
        await self.event_publisher.publish(event)

        logger.info(
            "Journal type removed",
            journal_id=journal_id,
            journal_type=journal_type.value,
        )

    def _resolve_type_dependencies(
        self, journal_type: JournalType
    ) -> list[JournalType]:
        """
        Resolve type dependencies to get all types that need to be added.

        Uses the JournalType.get_dependencies() method to get direct dependencies,
        then recursively resolves transitive dependencies.

        Args:
            journal_type: The type to resolve dependencies for

        Returns:
            List of all types to add, in order (dependencies first, then the type itself)

        Example:
            # In Iteration 4 (base types):
            _resolve_type_dependencies(JournalType.EVENT)
            # Returns: [JournalType.EVENT]

            # In Iteration 4.5 (with fitness types):
            _resolve_type_dependencies(JournalType.CANYONING)
            # Returns: [JournalType.FITNESS, JournalType.OUTDOOR_ACTIVITY,
            #           JournalType.ABSEILING_TRIP, JournalType.BUSHWALKING,
            #           JournalType.CANYONING]
        """
        resolved: list[JournalType] = []
        seen: set[JournalType] = set()

        def _resolve(jtype: JournalType) -> None:
            """Recursively resolve dependencies."""
            if jtype in seen:
                return
            seen.add(jtype)

            # Resolve dependencies first
            dependencies = JournalType.get_dependencies(jtype)
            for dep in dependencies:
                _resolve(dep)

            # Add the type itself
            if jtype not in resolved:
                resolved.append(jtype)

        _resolve(journal_type)
        return resolved


def journal_service_on(
    connection: AsyncConnection,
    event_publisher: OutboxEventPublisher,
    *,
    contact_relationship_repo: JournalContactRelationshipRepository | None = None,
) -> JournalService:
    """A ``JournalService`` over real adapters on one connection, outside Dishka.

    For the few production paths that build the service by hand — the inbound
    stream consumer and the MCP delete tool — so the delete's two task-domain
    collaborators are wired the same way at each: one anchor repository serving
    both the guard and the list-task detach, publishing through the caller's
    outbox publisher. Dishka's ``JournalProvider`` remains the normal route.
    """
    from app.core.journal.adapters.sql.journal_repository import (
        SqlJournalRepository,
    )
    from app.core.tasks.adapters.sql.task_anchor_repository import (
        SqlTaskAnchorRepository,
    )
    from app.core.tasks.adapters.sql.task_list_repository import (
        SqlTaskListRepository,
    )

    task_anchor_repo = SqlTaskAnchorRepository(connection)
    return JournalService(
        journal_repo=SqlJournalRepository(connection),
        event_publisher=event_publisher,
        contact_relationship_repo=contact_relationship_repo,
        task_anchor_repo=task_anchor_repo,
        task_journal_deletion=TaskJournalDeletionService(
            task_anchor_repo=task_anchor_repo,
            task_list_repo=SqlTaskListRepository(connection),
            event_publisher=event_publisher,
        ),
    )
