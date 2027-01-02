"""Repository ports for the tasks domain.

The tasks domain owns this interface; the SQL adapter in
``app.core.tasks.adapters.sql`` implements it, and services depend on the port
rather than the adapter.

**Owner scoping is part of the contract, not an implementation detail.** Every
method takes the acting user's id and every implementation must filter on it,
so no caller can reach another user's task even by supplying its id. A task the
acting user does not own is treated exactly like one that does not exist:
``find_by_id`` returns ``None`` and every other method raises
``TaskNotFoundError``.

``TaskNotFoundError`` is the *only* way a missing task is reported. An
implementation that checks ownership separately from the statement it guards
must hold that check against a concurrent delete, so a raw foreign-key
violation can never reach the caller in its place.

The repository is responsible only for persistence and for task ownership. The
specification's remaining invariants — the due journal must exist, belong to the
acting user, and be future-dated *at the moment it is set* — need journal data
and the user's timezone, so they live in the service layer where REST and MCP
both inherit them.
"""

import datetime
from abc import ABC, abstractmethod
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from core_shared.models.journals import BlockingTask, EventDateRange
from core_shared.models.tasks import (
    SeriesRecurrence,
    Task,
    TaskContactRepointing,
    TaskJournalDetachment,
    TaskJournalRepointing,
    TaskList,
    TaskListArchiveFilter,
    TaskListDeletion,
    TaskListListing,
    TaskListPage,
    TaskPage,
)

from .upcoming_bounds import UpcomingTaskBounds


class TaskRepository(ABC):
    """Repository interface for task persistence and its link tables.

    A task is anchored to two journals through columns on the task itself, so
    the anchors are read and written as part of the entity. Intermediate
    journals and contacts are separate rows in link tables and have their own
    methods.

    **List membership** — which list a task is on and its position there — is
    changed only by the membership methods (:meth:`add_to_list`,
    :meth:`move_within_list`, :meth:`arrange_open_tasks`,
    :meth:`remove_from_list`), never by an update
    through :meth:`save`, so an edit carrying a stale position cannot undo a
    reorder. The exceptions are the *inserts* of a task on a list: :meth:`save`
    places one at the bottom of that list under the list's lock, and
    :meth:`insert_recurring_copy` puts one in its original's place.

    **Lock order.** Membership writes and any later write that spans a whole
    list lock the **list row first and then task rows, each in ascending id**.
    What makes that safe is the *mode* of the list lock:

    - Every task write takes its list ``FOR SHARE`` (``TaskService``'s
      ``_hold_list_writable``): text, status, flag and retarget after locking
      their own task; the link writes after :meth:`find_by_id_for_share` on
      their task, which a reorder's lock queues behind.
    - A reorder (:meth:`move_within_list`, :meth:`arrange_open_tasks`) takes the
      list ``FOR SHARE`` too, then every open task on it. Share locks never wait
      on each other, so a reorder and a task write meet only on task rows and
      cannot form a cycle. (An exclusive list lock here did deadlock against
      them.) Having waited for a recurring task's completion, it has missed the
      copy that made, so it reads the open tasks again and, if they differ,
      releases its task locks and takes them afresh in ascending id.
    - Creates on a list take it ``FOR NO KEY UPDATE`` holding no task lock.
    - A recurring task's copy (:meth:`insert_recurring_copy`) is the one insert
      that does not: the completion making it holds the original task and the
      list ``FOR SHARE``, and it computes no position.
    - A removal (:meth:`remove_from_list`) takes its list ``FOR SHARE`` and
      then the task row, as a reorder does: it places nothing, so it never
      needs the list exclusively, and it never holds a task while waiting for
      a list.
    - A move takes a list exclusively, so it locks its lists **before** its
      task, as a reorder does: both in ascending id (the task's own list
      ``FOR SHARE``, the target ``FOR NO KEY UPDATE``), a plain re-read
      confirming the task has not reached the target meanwhile, then the task
      row, then :meth:`add_to_list`. Holding the task first would let two
      crossing moves and a reorder of either list wait on each other in a
      cycle; waiting for a task already on the target would deadlock against an
      edit of it, which holds the task and asks for that list. Any
      writer that takes a list exclusively must not hold a task lock while it
      waits for that list.
    - Deleting a list (``TaskListRepository.serialize_deletes``, then
      :meth:`release_list_tasks`, then ``TaskListRepository.delete``) holds
      the list ``FOR SHARE``, locks every task on it in id order, and only then
      asks for the list exclusively — with ``NOWAIT``. Another holder of the
      list at that point may be queued behind one of those tasks, so waiting
      could deadlock; the delete refuses any holder with ``TaskListBusyError``
      (retryable) instead. Deletes of one list are serialised before all this,
      so two never refuse each other. A recurring copy inserted while the
      delete waited for its original is refused the same way: the delete did
      not see it, and the foreign key will not let the list go.

    Re-locking a row the same transaction holds is free. A journal merge
    re-points task anchors by journal without a list lock, so a merge
    overlapping a reorder of the same tasks can deadlock, and PostgreSQL aborts
    one of them for its caller to retry.
    """

    @abstractmethod
    async def save(self, task: Task) -> Task:
        """Insert a new task or update an existing one.

        Args:
            task: The task to persist. A task without an ``id`` is inserted —
                on a list, at the bottom of it, after locking the list, whatever
                ``position`` it carries. One with an ``id`` is updated in place,
                keeping its original ``created_at`` and its list membership.

        Returns:
            The persisted task, carrying the database-assigned id, timestamps
            and, on a list, its position.

        Raises:
            TaskNotFoundError: On the update path, when no task with that id
                belongs to ``task.user_id``.
            TaskListNotFoundError: On the insert path, when the task's list is
                not one of ``task.user_id``'s.
        """

    @abstractmethod
    async def insert_recurring_copy(self, copy: Task) -> Task:
        """Insert the copy a completed recurring task leaves, in its place.

        The copy is stored not done, on the list and at the position its
        original's row holds, whatever the entity carries.

        Args:
            copy: The unsaved copy, naming its original in
                ``recurrence_of_task_id``. The caller holds the original's row
                lock and its list ``FOR SHARE``.

        Returns:
            The persisted copy, carrying its id, timestamps, list and position.

        Raises:
            TaskNotFoundError: When the original is not one of
                ``copy.user_id``'s tasks.
        """

    @abstractmethod
    async def has_copy_from_completion(self, task_id: int, user_id: str) -> bool:
        """Whether the copy made when this task was last completed still exists.

        A copy from an earlier completion does not count. Asked of a task that
        is still done, before the save that reopens it forgets when it closed.

        Args:
            task_id: The completed task
            user_id: The acting user; another user's task has no copy to find
        """

    @abstractmethod
    async def find_by_id(self, task_id: int, user_id: str) -> Task | None:
        """Find one of the user's tasks by id.

        Args:
            task_id: The task id to look up
            user_id: The acting user; a task owned by anyone else is not found

        Returns:
            The task, or ``None`` when it does not exist or is not the user's.
        """

    @abstractmethod
    async def find_by_id_for_update(self, task_id: int, user_id: str) -> Task | None:
        """Find one of the user's tasks, holding it against concurrent writers.

        Same result as :meth:`find_by_id`, with one addition that is the whole
        point of it: the row is **locked until the calling transaction ends**,
        so a caller that reads a task, decides something from its current state
        and then writes it back cannot have another writer slip in between.

        Any rule of the form *"a task in state X may not become Y"* needs this.
        Without it two overlapping calls both read the old state, both decide
        the transition is allowed, and the later write wins — so a task that was
        cancelled in between can be answered ``200`` and left ``done``, which is
        exactly the transition the rule refuses.

        Use :meth:`find_by_id` for reads that only display or return the task;
        a lock nobody needs is a lock somebody else waits on.

        Args:
            task_id: The task id to look up
            user_id: The acting user; a task owned by anyone else is not found

        Returns:
            The task, or ``None`` when it does not exist or is not the user's.
        """

    @abstractmethod
    async def find_by_id_for_share(self, task_id: int, user_id: str) -> Task | None:
        """Find one of the user's tasks, holding it against a concurrent move.

        Same result as :meth:`find_by_id`, with the row held ``FOR SHARE`` until
        the calling transaction ends. For a write *beside* the task — a contact
        or journal link — that trusts the task's ``task_list_id`` to decide
        whether the task is writable: the share lock conflicts with
        :meth:`find_by_id_for_update`, which a move takes, so the write waits
        for an in-flight move and then reads the list the task is on now. Two
        link writes on one task share it.

        Returns:
            The task, or ``None`` when it does not exist or is not the user's.
        """

    @abstractmethod
    async def delete(self, task_id: int, user_id: str) -> int | None:
        """Hard-delete one of the user's tasks.

        Deleting a task removes its intermediate-journal and contact links with
        it, and leaves the journals and contacts themselves untouched.

        Args:
            task_id: The task id to delete
            user_id: The acting user

        Returns:
            The list the task was on, or ``None`` for a journal-only task —
            never for a missing one, which raises. Answered by the statement
            itself, so a caller can refuse an archived list's task without a
            read before the delete, and undo the delete by raising.

        Raises:
            TaskNotFoundError: When no such task belongs to the user.
        """

    @abstractmethod
    async def release_list_tasks(
        self, task_list_id: int, user_id: str
    ) -> TaskListDeletion:
        """Take every task off a list that is about to be deleted.

        Each of the user's tasks on the list is locked, in ascending id, and
        then either deleted or kept. **Kept** are the tasks holding both a
        creating and a due journal: they become journal-only — no list, no
        position, no due date, no recurrence — with everything else as it was.
        **Deleted** is every other task, open or closed, with its contact and
        intermediate-journal links.

        A task on another list that was cancelled with its event stops recurring
        if its copy was on this one, as when that copy is deleted on its own. It
        is locked with the rest, in the same id order.

        The caller must hold the list ``FOR SHARE`` already, inside its unit of
        work, so no task can join the list between this and the list's own
        delete. Publishes nothing: announcing the change is the service's.

        Args:
            task_list_id: The list being deleted
            user_id: The acting user; another user's tasks are never touched

        Returns:
            The ids deleted and the ids kept, each ascending, and the recurrence
            each kept task lost.
        """

    @abstractmethod
    async def add_intermediate_journal(
        self, task_id: int, journal_id: int, user_id: str
    ) -> bool:
        """Link a journal to the task as an intermediate journal.

        Idempotent: adding a link that already exists changes nothing and
        reports ``False``, so a retry can never create a duplicate row.

        Args:
            task_id: The task to link
            journal_id: The journal the task was discussed, revisited or
                previously due in
            user_id: The acting user

        Returns:
            ``True`` when the link was created, ``False`` when it already
            existed.

        Raises:
            TaskNotFoundError: When no such task belongs to the user.
        """

    @abstractmethod
    async def remove_intermediate_journal(
        self, task_id: int, journal_id: int, user_id: str
    ) -> bool:
        """Remove an intermediate-journal link.

        The creating and due anchors are columns on the task and cannot be
        removed this way — the due anchor is replaced by retargeting.

        Args:
            task_id: The task to unlink
            journal_id: The intermediate journal to unlink
            user_id: The acting user

        Returns:
            ``True`` when a link was removed, ``False`` when there was none.

        Raises:
            TaskNotFoundError: When no such task belongs to the user.
        """

    @abstractmethod
    async def list_intermediate_journal_ids(
        self, task_id: int, user_id: str
    ) -> list[int]:
        """List the ids of the task's intermediate journals.

        Args:
            task_id: The task to read
            user_id: The acting user

        Returns:
            The linked journal ids, oldest link first.

        Raises:
            TaskNotFoundError: When no such task belongs to the user.
        """

    @abstractmethod
    async def add_contacts(
        self, task_id: int, contact_ids: list[int], user_id: str
    ) -> list[int]:
        """Link one or more contacts to the task, in one statement.

        Contact links are a plain reference — no relationship type, role or
        attendance status. Idempotent, on the same terms as
        :meth:`add_intermediate_journal`: linking a contact that is already
        linked is accepted and creates nothing.

        **Batched rather than singular**, because the ownership guard is the
        expensive half. A per-contact method re-proved ownership with its own
        ``SELECT … FOR KEY SHARE`` for every id, so linking *N* contacts to one
        task cost *2N* statements. One call, one guard, one insert.

        The ownership guard runs on every call, an empty ``contact_ids``
        included — asking to link nothing to somebody else's task is still a
        claim of ownership, and a method that answered it differently would be
        a hole in the contract. A caller with nothing to link is of course free
        not to call at all, and ``TaskService`` does exactly that.

        Args:
            task_id: The task to link
            contact_ids: The contacts to reference; an empty list writes nothing
            user_id: The acting user

        Returns:
            The ids for which a link row was created, so the caller can tell a
            fresh link from one that was already there. Ids that were already
            linked are absent.

        Raises:
            TaskNotFoundError: When no such task belongs to the user.
        """

    @abstractmethod
    async def remove_contact(self, task_id: int, contact_id: int, user_id: str) -> bool:
        """Remove a contact link.

        Args:
            task_id: The task to unlink
            contact_id: The contact to unlink
            user_id: The acting user

        Returns:
            ``True`` when a link was removed, ``False`` when there was none.

        Raises:
            TaskNotFoundError: When no such task belongs to the user.
        """

    @abstractmethod
    async def list_contact_ids(self, task_id: int, user_id: str) -> list[int]:
        """List the ids of the contacts the task references.

        Args:
            task_id: The task to read
            user_id: The acting user

        Returns:
            The linked contact ids, oldest link first.

        Raises:
            TaskNotFoundError: When no such task belongs to the user.
        """

    @abstractmethod
    async def find_tasks_for_journal(self, journal_id: int, user_id: str) -> list[Task]:
        """Find every one of the user's tasks linked to a journal, in any role.

        A task is linked to a journal when the journal is its creating anchor,
        its due anchor, or one of its intermediate journals. **Which** role a
        task holds is not returned and is not this query's business: both anchors
        are columns on the task and the mentions are read in the batch beside
        this one, so the roles are derived from data the caller already has
        rather than being a second answer that could disagree with the first.

        A task holding two of the journal's roles — the same journal as both
        anchors, or a retarget onto a journal it already mentioned — is returned
        **once**. The three link shapes are unioned rather than joined for that
        reason: a join would return such a task twice and it would be assembled
        twice.

        Args:
            journal_id: The journal being viewed. No ownership check is made on
                it here — this is scoped to the caller's *tasks*, and a journal
                that is not theirs simply anchors none of them. The surfaces
                resolve the journal itself, owner-scoped, and 404 on it.
            user_id: The acting user

        Returns:
            The linked tasks, ordered by id. The read surfaces re-order by due
            date before showing them, so this order exists only to be
            deterministic.
        """

    @abstractmethod
    async def find_upcoming_tasks(
        self,
        user_id: str,
        *,
        bounds: UpcomingTaskBounds,
    ) -> list[Task]:
        """The user's not-done tasks dated where the dashboard could show them.

        Both kinds of task: a due date from the overdue look back to the
        window's last day, or a due journal overlapping the window — reaching
        back over the look back for a list task, which stays on the dashboard
        as overdue once its journal has ended, where a journal-only task has
        lapsed. And a list task with no date of its own, on an unarchived list
        whose associated journal overlaps the window, which that journal
        surfaces.

        **Overlap**, not "starts in": a task due in a journal that is under way —
        started before the window, ends inside or after it — is due today. A
        journal-only task's journal that ended before the window is out.

        The query behind the dashboard's tasks section. It is the **only**
        listing that reaches across journals, and it is bounded by the window
        rather than paginated: the product has no "every task" screen, and this
        must not become one by accident.

        **The window arrives as instants, not dates.** A journal's date is the
        local date of ``event_date_range_start`` in the acting user's timezone,
        and that conversion belongs to the caller who resolved the timezone —
        pushing it into SQL would put a second definition of "a journal's date"
        in the database, and one that could not be unit-tested. So the caller
        sends ``bounds.window`` as local midnight on the first day and the last
        microsecond of the last, and this compares timestamps to timestamps.

        **Cancellation and archiving are not filtered here.** A task whose due
        journal was cancelled, or which sits on an archived list, must not reach
        the dashboard, but those verdicts are the read model's and depend on
        batched lookups the caller already makes. Filtering them here would be a
        second definition sitting in SQL, so the status and the dates are all
        this statement knows about.

        Args:
            user_id: The acting user; the statement filters on it, so another
                user's task is unreachable even with its id
            bounds: The window's instants, both inclusive, and the overdue
                look back, built by ``upcoming_task_bounds``

        Returns:
            The matching tasks, ordered by task id. The caller orders them for
            display, so this order exists only to make the query deterministic.
        """

    @abstractmethod
    async def find_tasks_due_on_day(
        self, journal_ids: list[int], day: datetime.date, user_id: str
    ) -> list[Task]:
        """The user's tasks due on a day, in **every** status.

        Those due in any of the day's journals, of either kind, and list tasks
        whose due date is the day. Archiving and a cancelled due journal are the
        caller's selection, as on :meth:`find_upcoming_tasks`.

        The daily summary's past-day read: *what was due on this day, and what
        became of it*. Its subject is a journal rather than a task, like
        :meth:`count_not_done_tasks_by_due_journal` and unlike everything else
        here — but the two ask different questions, which is why this is a
        sibling rather than a widening of either it or :meth:`find_upcoming_tasks`.

        **Nothing is filtered by status, and that absence is the method.** The
        other two listings drop everything but ``NOT_DONE``, because a finished
        commitment is neither live nor upcoming. Here a finished commitment is
        the answer: a summary reporting how a day resolved has to be able to say
        *done* and *cancelled*.

        **The status returned is the current one**, read from the row as it
        stands. There is no reconstruction of what was true on the day and no
        replay of ``field_history`` — so a past day regenerated after a lapsed
        task was finally completed reports it as done. That is the honest answer
        to "what became of this", and it is what the user sees on the journal.

        **Only the due anchor qualifies.** A journal a task was created in or
        merely mentions did not have it *due* in it, and the creating journal is
        nearly always in the past — a query reading it would attribute half a
        user's commitments to whatever day they were first written down. A task
        holding two roles in one journal is therefore returned once without
        needing to be de-duplicated.

        **Journal ids rather than a journal window**, unlike
        :meth:`find_upcoming_tasks`. The caller — the summary's input assembler —
        has already selected the day's journals, by *overlap* rather than by
        start date, so a multi-day journal running through the day is one of
        them. Taking a window here would be a second and quietly different
        definition of "that day's journals" than the one the prompt is
        describing.

        **Lapsing is not filtered here**, matching both siblings' reasoning: it
        depends on the user's timezone and on a batched cancellation lookup the
        caller already makes, so the verdict belongs to ``TaskReadService``. On
        this read it is not an exclusion at all but part of the answer — *how*
        an unfinished commitment lapsed is what the summary reports.

        Args:
            journal_ids: The day's journals; may be empty
            day: The day, in the user's timezone, for the due-date branch
            user_id: The acting user. Load-bearing, as on
                :meth:`count_not_done_tasks_by_due_journal`: nothing in the
                schema stops a task being anchored to a journal somebody else
                owns, so without the predicate one user's commitments could
                reach another's summary.

        Returns:
            The matching tasks, ordered by due-journal start then task id — the
            day's own order, so a caller renders down the day rather than down
            the ``tasks`` table — with the tasks due by date last, since a date
            has no time of day. The tie-break makes the order total: a journal
            commonly holds several tasks sharing one start.
        """

    @abstractmethod
    async def list_intermediate_journal_ids_for_tasks(
        self, task_ids: list[int], user_id: str
    ) -> dict[int, list[int]]:
        """List several tasks' intermediate journals in one statement.

        The batched form of :meth:`list_intermediate_journal_ids`, and the
        reason a journal's task list is not an N+1: a read surface assembling
        *N* tasks calls this once instead of once per task.

        It **returns rather than raises** for a task that is absent or not the
        caller's, unlike its singular form. The singular one answers a caller
        that named one task and must be told it was wrong; this one is given a
        set that an owner-scoped query produced, so a missing key means "no
        links", and raising would make one deleted task fail a whole page.

        Args:
            task_ids: The tasks to read. An empty list reads nothing at all.
            user_id: The acting user; another user's links are never returned

        Returns:
            A mapping of task id to its linked journal ids, oldest link first
            with ties broken by journal id. **Tasks with no links are absent**
            from the mapping rather than present with an empty list, so callers
            read through ``.get(task_id, [])``.
        """

    @abstractmethod
    async def list_contact_ids_for_tasks(
        self, task_ids: list[int], user_id: str
    ) -> dict[int, list[int]]:
        """List several tasks' contact links in one statement.

        The batched form of :meth:`list_contact_ids`, with the same contract as
        :meth:`list_intermediate_journal_ids_for_tasks`: absent rather than
        empty for a task with no links, and no raising for a task that is not
        the caller's.

        Args:
            task_ids: The tasks to read. An empty list reads nothing at all.
            user_id: The acting user; another user's links are never returned

        Returns:
            A mapping of task id to its linked contact ids, oldest link first
            with ties broken by contact id.
        """

    @abstractmethod
    async def count_not_done_tasks_by_due_journal(
        self, journal_ids: list[int], user_id: str
    ) -> dict[int, int]:
        """How many not-done tasks are due in each of these journals.

        The journal list's "tasks due" indicator, and the only read here whose
        subject is a *journal* rather than a task. One statement for a whole
        page, because the alternative is a query per row on the busiest listing
        in the product — the same reason the batched link reads above exist.

        **Only the due anchor counts.** A journal a task was created in or
        merely mentions is not waiting on it, so neither
        ``creating_journal_id`` nor ``task_intermediate_journals`` is consulted.
        A task holding two roles in one journal is therefore counted once
        without needing to be de-duplicated.

        **List tasks count.** A list task due in a journal is one of that
        journal's not-done tasks, so it lights the indicator the same way. The
        caller's rule that hides the count once the journal has ended or been
        cancelled applies to it too: the journal list does not keep a badge lit
        for a list task's lateness beyond its journal.

        **Lapsing is not filtered here**, matching
        :meth:`find_upcoming_tasks`'s reasoning. Whether a journal's date has
        passed depends on the acting user's timezone, and whether it is a
        cancelled event depends on a batched lookup the caller already makes —
        so the verdict belongs to
        ``TaskReadService.due_task_counts``, and putting it in SQL would be a
        second definition of *lapsed* that no unit test could reach. The status
        and the anchor are all this statement knows about.

        Args:
            journal_ids: The journals to count for — a listing's page. An empty
                list reads nothing at all.
            user_id: The acting user. Load-bearing here, unlike on the joins
                elsewhere in this repository: nothing in the schema stops a task
                being anchored to a journal somebody else owns, so without the
                predicate one user's commitments could count towards another's
                indicator.

        Returns:
            A mapping of journal id to its count. **Journals with none are
            absent** rather than present with a zero, as the batched link reads
            are, so callers read through ``.get(journal_id, 0)``.
        """

    @abstractmethod
    async def add_to_list(self, task_id: int, task_list_id: int, user_id: str) -> Task:
        """Put one of the user's tasks at the bottom of one of their lists.

        One operation for every way a task arrives on a list (spec *Moving
        tasks*): a journal-only task joining one, a task moving from another
        list, and a task rejoining its own list — which moves it to the bottom.
        Only the list and position change; the task's journals, due date,
        status, flag and icon are kept.

        The bottom is one past the highest position of any of the owner's tasks
        on the list, **closed ones included**, so a task closed and later
        reopened keeps its slot relative to the open tasks around it.

        Locks the list row first (see the class's lock order), so concurrent
        joins and moves on one list queue rather than computing the same
        bottom. Whether the list may take the task — not archived, say — is the
        caller's to check, under that same lock.

        Raises:
            TaskListNotFoundError: When the list is not one of the user's.
            TaskNotFoundError: When the task is not one of the user's.
        """

    @abstractmethod
    async def move_within_list(
        self, task_id: int, user_id: str, *, after_task_id: int | None
    ) -> list[Task]:
        """Move an open task to just after another on its list, or to the top.

        The order is the rule ``reorder_open_tasks`` decides: the list's open
        tasks take their existing positions again in the new order, and closed
        tasks keep theirs. Only rows whose position changes are written.

        **Not an edit.** No event is emitted and no task's ``updated_at``
        moves: the spec does not record reordering in history, and moving one
        task must not look like an edit of its neighbours.

        Takes the task's list ``FOR SHARE`` and then every open task on it, in
        id order (see the class's lock order).

        Args:
            task_id: The open task to move.
            user_id: The acting user.
            after_task_id: The open task on the same list it should follow, or
                ``None`` for the top.

        Returns:
            The list's open tasks in their new order.

        Raises:
            TaskNotFoundError: When the task is not one of the user's.
            TaskListChangedConcurrentlyError: When, once the list's lock is
                held, the task or ``after_task_id`` is not an open task on that
                list. A caller can check both first, but a plain edit locks only
                its own task, so either can still close in between — a 409 to
                re-read and retry.
            ValueError: When the task is on no list, or is asked to follow
                itself — a caller's bug.
        """

    @abstractmethod
    async def arrange_open_tasks(
        self,
        task_list_id: int,
        user_id: str,
        *,
        task_ids: Sequence[int],
        after_task_id: int | None,
        before_task_id: int | None,
    ) -> list[Task]:
        """Move a block of a list's open tasks, in the order given, to one place.

        The rule ``arrange_open_tasks`` decides the order: the named tasks leave
        their places, the other open tasks keep their relative order, and the
        block lands at the top, directly after ``after_task_id`` or directly
        before ``before_task_id``. As with :meth:`move_within_list`, the open
        tasks take their existing positions again, closed tasks keep theirs,
        only changed rows are written, and it is **not an edit**: no event, no
        ``updated_at``.

        Takes the list ``FOR SHARE``, then every open task on it in id order
        (see the class's lock order).

        Args:
            task_list_id: The list to arrange.
            user_id: The acting user.
            task_ids: The block, in order: open tasks on the list, none twice.
            after_task_id: An open task outside the block to follow, or ``None``.
            before_task_id: An open task outside the block to precede, or
                ``None``; never together with ``after_task_id``.

        Returns:
            The list's open tasks in their new order.

        Raises:
            TaskListNotFoundError: When the list is not one of the user's.
            TaskListChangedConcurrentlyError: When, once the locks are held, a
                named task or the anchor is not an open task on the list — one
                that closed or left it in between, or one that never was. The
                caller checks first; this is the race the check cannot close.
            ValueError: A malformed block (empty, repeated, both anchors, an
                anchor inside it) — a caller's bug.
        """

    @abstractmethod
    async def remove_from_list(self, task_id: int, user_id: str) -> Task:
        """Take one of the user's tasks off its list, making it journal-only.

        Clears the list, the position, the due date and the recurrence in one
        statement — the table's CHECKs are row-level, and a due date or a
        recurrence may only sit on a list task. Holds the task's list ``FOR
        SHARE`` (see the class's lock order): a removal places nothing, and
        ``TaskService.remove_from_list`` already holds that share lock and the
        task row, which makes both locks free.

        Only a task holding both a creating and a due journal may leave (spec
        *Moving tasks*); that is the caller's to check under lock, and the
        table's ``ck_tasks_journal_only_has_both_anchors`` refuses the write —
        an ``IntegrityError``, with nothing written — if it is not.

        Raises:
            TaskNotFoundError: When the task is not one of the user's.
            TaskListChangedConcurrentlyError: When the task left its list
                between being read and its list being locked.
            ValueError: When the task is on no list.
        """

    @abstractmethod
    async def find_open_tasks_on_list(
        self, task_list_id: int, user_id: str
    ) -> list[Task]:
        """The user's not-done tasks on a list, in their manual order.

        Ordered by ``(position, id)``; the id makes the order total, because
        positions are not unique. Unpaged: the list page shows every open task.

        A list that is not the user's reads as an empty one; callers resolve the
        list first to tell the two apart. The tasks are owner-scoped too, since
        the table allows a task to reference another owner's list: the user's
        own task pointing at someone else's list is not read either.
        """

    @abstractmethod
    async def find_dated_tasks_on_list(
        self, task_list_id: int, user_id: str
    ) -> list[Task]:
        """The user's tasks on a list that have a day, of every status, by id.

        A task has a day through its due date or its due journal. The daily
        summary's invalidation reads it when a list is archived, unarchived or
        renamed: each such task is named on the summaries of its days — today's
        while it is open, and its past days whatever its status.

        A list that is not the user's reads as an empty one, and the user's own
        task on someone else's list is not read, as in
        :meth:`find_open_tasks_on_list`.
        """

    @abstractmethod
    async def find_closed_tasks_on_list(
        self, task_list_id: int, user_id: str, *, limit: int, offset: int = 0
    ) -> TaskPage:
        """One page of the user's done and cancelled tasks on a list.

        Most recently closed first (``closed_at`` descending, then the newest
        id), the order of the list's Completed group. Editing a closed task
        does not move it; reopening it removes it.

        Args:
            task_list_id: The list to read.
            user_id: The acting user; a list that is not theirs reads as empty.
            limit: The page size, at least 1.
            offset: How many tasks to skip, at least 0.

        Returns:
            The page and the total across every page — reported even for a page
            past the end.

        Raises:
            ValueError: When ``limit`` is below 1 or ``offset`` below 0.
        """

    @abstractmethod
    async def count_open_tasks_by_list(
        self, task_list_ids: list[int], user_id: str
    ) -> dict[int, int]:
        """How many not-done tasks each of these lists holds, in one statement.

        For the list listing and the sidebar. Only the user's tasks count.

        Args:
            task_list_ids: The lists to count. An empty list reads nothing.
            user_id: The acting user.

        Returns:
            A mapping of list id to its count. **Lists with none are absent**
            rather than present with a zero, as in
            :meth:`count_not_done_tasks_by_due_journal`, so callers read through
            ``.get(task_list_id, 0)``.
        """

    @abstractmethod
    async def find_open_tasks_on_lists(
        self, task_list_ids: Sequence[int], user_id: str
    ) -> dict[int, list[Task]]:
        """Several lists' not-done tasks in one statement, keyed by list id.

        For a journal's page, which shows every list it holds at once. Each
        list's tasks come in ``(position, id)`` order and are owner-scoped as in
        :meth:`find_open_tasks_on_list`. An empty ``task_list_ids`` reads
        nothing, and a list with no open task is absent.
        """

    @abstractmethod
    async def count_closed_tasks_by_list(
        self, task_list_ids: Sequence[int], user_id: str
    ) -> dict[int, int]:
        """How many done and cancelled tasks each of these lists holds.

        One statement, owner-scoped as in :meth:`find_closed_tasks_on_list`.
        As in :meth:`count_open_tasks_by_list`, lists with none are absent and
        an empty ``task_list_ids`` reads nothing.
        """


class TaskAnchorRepository(ABC):
    """The tasks a journal anchors, for the journal domain's two anchor rules.

    Deleting a journal that anchors a task is refused, and merging one moves the
    links instead. Both are the journal domain asking about task rows it does not
    own, so both live here.

    Kept apart from :class:`TaskRepository` because it answers a different
    domain's question. Its consumer is the journal domain, which must not be
    handed the ability to *write tasks* — to change a task's text, status or
    contacts, or to delete one — in order to find out whether it may delete a
    journal, or to keep its own foreign keys intact through a merge. Re-pointing
    writes task rows, but only their journal columns, and only to the extent the
    foreign keys demand.

    **Nothing here is owner-scoped, and deliberately so.** Every method stands in
    for a foreign-key check, so each has to see every row the
    ``ON DELETE RESTRICT`` anchors see: a row filtered away would come back as
    the raw ``IntegrityError`` the guard exists to replace, or as a link left
    pointing at a journal that no longer exists. Nothing is exposed that the
    delete path did not already reach — ``JournalService.delete_journal`` and the
    journal lookup before it are themselves unscoped — and a task can only anchor
    to a journal the acting user owns, because task creation resolves both
    anchors owner-scoped.
    """

    @abstractmethod
    async def find_tasks_anchored_to_journal(
        self, journal_id: int
    ) -> list[BlockingTask]:
        """Find every task this journal is the creating or due journal of.

        One query for all of them, each already carrying the journal it can be
        actioned from, so an explanatory failure costs the same whether one task
        blocks or twenty.

        Tasks that merely *mention* the journal are not returned: an
        intermediate link never blocks a deletion, and its row cascades away
        with the journal.

        **Only journal-only tasks are returned.** A task on a list never blocks
        a delete — :meth:`detach_list_tasks_from_journal` removes its links
        instead — so the guard and the detach between them cover every task
        that references the journal, one-anchor list tasks included.

        Args:
            journal_id: The journal about to be deleted

        Returns:
            The blocking tasks, ordered by task id, or an empty list when the
            journal anchors nothing.
        """

    @abstractmethod
    async def repoint_journal_links(
        self, *, source_journal_id: int, target_journal_id: int
    ) -> list[TaskJournalRepointing]:
        """Move every task link off one journal and onto another.

        Called by a journal merge before it deletes the absorbed journal. Unlike
        a delete, a merge is never refused — it is what makes calendar sync
        usable — so all three kinds of link move: the creating anchor, the due
        anchor and intermediate links. The resulting shape obeys the
        specification's rules:

        - a task is never linked twice to the same journal in the same role;
        - a survivor that becomes both the creating **and** the due journal of a
          task is permitted, and the task is otherwise unaffected;
        - an intermediate link that has become redundant with one of the task's
          own anchors is dropped, because the anchor role already says more —
          but only for a task this merge actually touched, since a task can
          reach that shape without any merge (retargeting keeps the previous due
          journal as an intermediate link);
        - no task's ``status`` or ``text`` changes. ``updated_at`` does move on
          a task whose anchors were re-pointed: its links really did change.

        An implementation must hold **both** journals for the rest of the
        transaction, in a consistent order across callers. The absorbed journal
        so that a task cannot be anchored to it after the re-point and before
        the caller's delete, which would fail the delete on the anchor foreign
        key; the survivor so that two merges into the same journal cannot both
        move a link onto it and collide. Either way the result would be a merge
        blocked by task rows.

        **Call this before writing either journal row.** The lock order only
        buys anything if it is the transaction's first claim on the pair — a
        caller that updates the survivor first has already taken that lock out
        of order, and two callers running in opposite directions will deadlock
        on each other however carefully this method sorts.

        Idempotent: running it again with the same pair changes nothing, and
        passing the same journal as both source and target is a no-op rather
        than a self-collapse.

        **It reports what it moved, per task**, because the tasks domain
        publishes an event for each one and no caller can reconstruct the answer
        afterwards: two of the four statements are deletes, and the anchor roles
        are overwritten by the re-point itself. The summaries carry the *net*
        effect rather than a statement-by-statement account — see
        :class:`~core_shared.models.tasks.TaskJournalRepointing` — and an
        implementation must report a task **only** if it actually moved
        something for it, since the caller turns each summary into a line in a
        user's history.

        That last rule is about **concurrency**, not only about arithmetic. The
        locks above hold the two journals, not the tasks: a task can be deleted,
        or its link to the absorbed journal detached, between an implementation
        deciding which tasks it is about and the statements that move them. Such
        a task moved nothing and must not be reported — reporting it either
        writes a change into the history of a task that no longer exists, or
        (worse) fails the merge on a task, which this operation may never do.

        Args:
            source_journal_id: The journal being absorbed, which is about to be
                deleted
            target_journal_id: The surviving journal the links move onto

        Returns:
            One summary per task this call moved, ordered by task id so a merge's
            events go out in the same order every time. Empty when the absorbed
            journal has no task on it, which is most merges.
        """

    @abstractmethod
    async def detach_list_tasks_from_journal(
        self, journal_id: int
    ) -> list[TaskJournalDetachment]:
        """Remove every link a task **on a list** holds to a journal being deleted.

        The specification's *Journal changes*: a list task never blocks a journal
        delete. Its creating or due anchor on the journal is nulled — a task due
        there becomes undated — and its intermediate link to the journal is
        removed. Journal-only tasks are not touched: they still block, through
        :meth:`find_tasks_anchored_to_journal`, and their intermediate links
        still cascade with the journal.

        Called by the delete after the guard has passed and before the journal
        row goes, inside the same savepoint, so a delete that fails takes this
        back with it. The affected tasks are locked for the rest of the
        transaction, so the roles reported are the roles removed.

        Args:
            journal_id: The journal about to be deleted

        Returns:
            One summary per list task this call detached, ordered by task id so a
            delete's events go out in the same order every time. Empty when no
            list task links to the journal, which is most deletes.
        """

    @abstractmethod
    async def count_list_tasks_linked_to_journal(self, journal_id: int) -> int:
        """How many tasks on a list would lose a link if this journal were deleted.

        The delete preview's number. The same predicate as
        :meth:`detach_list_tasks_from_journal` — any of the three link kinds,
        each task counted once — so the confirmation states exactly what the
        delete then does. Unscoped for the reason the rest of this port is.
        """


class TaskContactRepository(ABC):
    """The tasks a contact is referenced by, for the contacts domain's merge.

    Merging two contacts moves every link a task holds on the absorbed person
    onto the survivor. That is the contacts domain asking about task rows it does
    not own, so it lives here — the same seam, and for the same reason, as
    :class:`TaskAnchorRepository` is for the journal domain.

    **Kept apart from :class:`TaskRepository` because it answers a different
    domain's question.** Its consumer is the contacts domain, which must not be
    handed the ability to *write tasks* — to change a task's text, status or
    anchors, or to delete one — in order to keep a merge from destroying its own
    links. Re-pointing writes task link rows, and only their ``contact_id``.

    **Nothing here is owner-scoped, and it could not be.** ``contacts`` has no
    ``user_id`` column, so a contact merge has no acting user's tasks to scope
    to; the operation stands in for a foreign-key cascade, and a row filtered
    away would come back as the silent data loss this port exists to prevent.
    Nothing is exposed that ``DELETE FROM contacts`` did not already reach.
    """

    @abstractmethod
    async def repoint_contact_links(
        self, *, source_contact_id: int, survivor_contact_id: int
    ) -> list[TaskContactRepointing]:
        """Move every task link off one contact and onto another.

        Called by a contact merge **before** it deletes the absorbed contact.
        ``task_contacts.contact_id`` is ``ON DELETE CASCADE``, which is right for
        deleting a contact and silently wrong for merging one: after the delete
        there is nothing left to move, and nothing failed to say so.

        The resulting shape obeys the specification's rule that a merge produces
        one unified record:

        - a task that referenced the absorbed contact references the survivor;
        - a task that referenced **both** references the survivor **once** — the
          ``PRIMARY KEY (task_id, contact_id)`` makes the duplicate a hard error,
          so the collapse is a correctness requirement rather than a tidy-up;
        - a task that referenced neither is untouched;
        - no task's ``status``, ``text`` or anchors change. A merge is a change
          of who a task references, and nothing else.

        An implementation must hold **both** contacts that exist for the rest of
        the transaction, in a consistent order across callers. Inserting a task
        link takes ``FOR KEY SHARE`` on the contact row to hold its own foreign
        key, so without the lock a concurrent ``link_contact`` could attach to
        the absorbed contact after the re-point and before the caller's delete —
        and the cascade would then destroy that link, which is the whole defect
        again by another route.

        **Call this before the merge's other re-points, not merely before the
        delete.** The lock order only buys anything if it is the transaction's
        first claim on the pair, and every re-point that writes the survivor's
        id into a table referencing ``contacts`` has already taken
        ``FOR KEY SHARE`` on the survivor's row — after which two merges into
        one survivor deadlock instead of queueing. This is the merge's *first*
        write for the same reason ``repoint_journal_links`` is.

        Idempotent: running it again with the same pair changes nothing, and
        passing the same contact as both source and survivor is a no-op rather
        than a self-collapse.

        **It reports what it moved, per task**, because the tasks domain
        publishes an event for each one and no caller can reconstruct the answer
        afterwards: one of the two statements is a delete, and the rows the other
        writes are indistinguishable from links the task already held. An
        implementation must report a task **only** if it actually moved something
        for it, since the caller turns each summary into a line in a user's
        history — and a merge may never fail on a task, so a task that has been
        deleted concurrently is one that moved nothing rather than an error.

        Args:
            source_contact_id: The contact being absorbed, which is about to be
                deleted
            survivor_contact_id: The surviving contact the links move onto

        Returns:
            One summary per task this call moved, ordered by task id so a merge's
            events go out in the same order every time. Empty when the absorbed
            contact is on no task, which is most merges.
        """


@dataclass(frozen=True)
class OwnedTask:
    """A task a system write reached, and the owner its event names."""

    task_id: int
    user_id: str


@dataclass(frozen=True)
class DuplicateRoutines:
    """What removing a merged series' duplicate routines did, each in id order."""

    deleted: list[OwnedTask]
    no_longer_recurring: list[OwnedTask]


class TaskRecurrenceRepository(ABC):
    """The tasks that recur in a journal series, for the series' own writes.

    **Not owner-scoped.** ``tasks.recurrence_series_id`` is ``ON DELETE
    RESTRICT``, and that check sees every row, so a task filtered away here
    would refuse the delete instead. The caller has already checked that the
    series is the acting user's.
    """

    @abstractmethod
    async def replace_series_recurrence(
        self, *, series_id: UUID, replacement: SeriesRecurrence | None
    ) -> list[OwnedTask]:
        """Give every task recurring in the series ``replacement`` instead.

        ``None`` ends their recurrence. Open and closed tasks alike, on active
        and archived lists, locked in id order; nothing else about them
        changes.

        Returns:
            The tasks changed, in id order. Most series have none.
        """

    @abstractmethod
    async def remove_duplicate_routines(
        self, *, moved_task_ids: Collection[int], survivor_series_id: UUID
    ) -> DuplicateRoutines:
        """Drop the routines a merge brought that the survivor already had.

        ``moved_task_ids`` are the tasks :meth:`replace_series_recurrence` has
        just moved here. One that is open and identical to a task of the
        survivor's own is deleted: same owner, list, text, due date, flag,
        icon, contacts and journals (creating, due and linked). The one kept is
        then ``redated_by_hand`` if either was. The untouched copy of one the
        merge reopened as a one-off is deleted too. A waiting one
        that is identical to a waiting task stays cancelled and stops recurring.
        So does a closed task whose copy is deleted here, waiting or done: its
        copy is not made again, and reopened it is a one-off.
        """


@dataclass(frozen=True)
class RoutinePlace:
    """A series, and the journal in it that a recurring task is due in."""

    series_id: UUID
    due_journal_id: int | None


@dataclass(frozen=True)
class RoutineCopy:
    """The copy that carries a closed task's routine on."""

    task_id: int
    redated_by_hand: bool
    has_copy: bool


@dataclass(frozen=True)
class EndedWait:
    """A waiting task that no longer recurs, and the series it recurred in."""

    task_id: int
    series_id: UUID


class WaitingTaskRepository(ABC):
    """The tasks an event's cancellation reaches, and the copies they leave.

    A task cancelled with its event is *waiting* while it keeps its series
    recurrence. Its copy is the task that names it in ``recurrence_of_task_id``
    and was created no earlier than it closed. Every method is owner-scoped.
    """

    @abstractmethod
    async def find_series_of_journals(
        self, journal_ids: Collection[int], user_id: str
    ) -> set[UUID]:
        """The series these journals are in, or that a task due in one recurs in."""

    @abstractmethod
    async def find_places(
        self,
        series_ids: Collection[UUID],
        user_id: str,
        *,
        cancelled_journal_ids: Collection[int],
    ) -> list[RoutinePlace]:
        """Where the tasks :meth:`lock_affected` would answer are due. No lock."""

    @abstractmethod
    async def lock_affected(
        self,
        series_ids: Collection[UUID],
        user_id: str,
        *,
        cancelled_journal_ids: Collection[int],
    ) -> list[int]:
        """Lock the series' waiting tasks, and the open ones due in these journals.

        In id order, so an original comes before its copies. Tasks on archived
        lists are left out, and so is a copy that a waiting original places:
        that is locked too, but not answered.
        """

    @abstractmethod
    async def is_placed_copy(self, task_id: int, user_id: str) -> bool:
        """Whether an original whose event is cancelled decides where this is due.

        Not once the user has re-dated it, which ``redated_by_hand`` records:
        the task then waits for its own event.
        """

    @abstractmethod
    async def find_copy(self, original_id: int, user_id: str) -> RoutineCopy | None:
        """The copy made since this closed task last closed, if it still exists."""

    @abstractmethod
    async def find_live_journals(
        self, journal_ids: Collection[int], user_id: str
    ) -> set[int]:
        """Those of the journals that exist and are not cancelled events."""

    @abstractmethod
    async def is_member(self, place: RoutinePlace, user_id: str) -> bool:
        """Whether the place's journal is in its series."""

    @abstractmethod
    async def end_wait_of_original(
        self, copy_id: int, user_id: str
    ) -> EndedWait | None:
        """Stop the waiting task this is the copy of from recurring, if there is one."""


class TaskListRepository(ABC):
    """Repository interface for task list persistence.

    The owner-scoping contract is the same as :class:`TaskRepository`'s: every
    method takes the acting user's id and filters on it, so a list the user does
    not own is treated exactly like one that does not exist — ``find_by_id``
    returns ``None`` and every write raises ``TaskListNotFoundError``.

    **Positions.** The repository, not the caller, places a new list: at the
    bottom of *all* the owner's lists, archived ones included, so unarchiving a
    list returns it to its old place. Positions are not unique; lists order by
    ``(position, id)``. Moving a list is a separate operation — reordering, through
    :meth:`list_for_user_for_update` and :meth:`reposition` — so saving a list
    never changes its position.

    Whether a list may be written while archived is a service-layer rule; the
    repository persists whatever state it is given.
    """

    @abstractmethod
    async def save(self, task_list: TaskList) -> TaskList:
        """Insert a new list or update an existing one.

        Args:
            task_list: The list to persist. A list without an ``id`` is inserted
                at the bottom of its owner's lists, whatever ``position`` it
                carries, after taking the same locks a move takes — so a create
                and a move run one after the other, and the bottom is computed
                after the move has renumbered. One with an ``id`` has its name,
                icon, archived state, associated journal, series attachment and
                auto-archived marker updated in place; its ``position``,
                ``kind``, ``copied_from_template_id`` and ``created_at`` are
                left as stored. Every updated one is written as given, so an
                update must start from the stored row (``replace(stored, …)``),
                read under its lock: a list built afresh would clear an
                association or attachment it did not mean to.

        Returns:
            The persisted list, carrying the database-assigned id, position and
            timestamps.

        Raises:
            TaskListNotFoundError: On the update path, when no list with that
                id belongs to ``task_list.user_id``.
        """

    @abstractmethod
    async def count_copies_by_template(
        self, template_ids: Sequence[int], user_id: str
    ) -> dict[int, int]:
        """How many of the user's lists were copied from each template.

        Ordinary and instance copies count alike, archived ones included. A
        template with no copy is absent.
        """

    @abstractmethod
    async def find_by_id(self, task_list_id: int, user_id: str) -> TaskList | None:
        """Find one of the user's lists by id.

        Returns:
            The list, or ``None`` when it does not exist or is not the user's.
        """

    @abstractmethod
    async def find_by_id_for_update(
        self, task_list_id: int, user_id: str
    ) -> TaskList | None:
        """Find one of the user's lists and lock its row against other writers.

        For check-then-write paths — refusing a write to an archived list, say —
        which must hold the state they checked until they commit. Callers must
        already be inside their unit of work, or the lock is released at once.

        Returns:
            The list, or ``None`` when it does not exist or is not the user's.
        """

    @abstractmethod
    async def find_by_id_for_share(
        self, task_list_id: int, user_id: str
    ) -> TaskList | None:
        """Find one of the user's lists and hold it against list writers.

        For a *task* write on the list, which must keep the list writable — not
        archived — from its check until it commits. The share lock conflicts
        with :meth:`find_by_id_for_update`, which archiving takes, but not with
        another task write's share lock, so writes to different tasks on one
        list do not wait for each other. Callers must already be inside their
        unit of work, or the lock is released at once.

        Returns:
            The list, or ``None`` when it does not exist or is not the user's.
        """

    @abstractmethod
    async def serialize_deletes(self, task_list_id: int) -> None:
        """Hold off any other delete of this list until the unit of work ends.

        A delete share-locks the list and only later takes it exclusively,
        without waiting; two deletes holding the share lock at once would each
        refuse on the other's. Taken first, before any row lock, so a second
        delete waits here holding nothing, then finds the list gone. Locks no
        row, so no other writer is affected.
        """

    @abstractmethod
    async def find_by_ids(
        self, task_list_ids: Sequence[int], user_id: str
    ) -> dict[int, TaskList]:
        """The user's lists among ``task_list_ids``, keyed by id, in one read.

        For a read surface labelling a page of tasks with their lists. Archived
        lists are included — a task on one still reads. An id that does not
        exist, or is another user's list, is simply absent.
        """

    @abstractmethod
    async def find_associated_with_journal(
        self, journal_id: int, user_id: str
    ) -> list[TaskList]:
        """The user's lists associated with a journal, archived ones included.

        For that journal's page: active lists first, then archived ones, each in
        the user's order, ``(position, id)``. Another user's journal, or one
        holding no list of the user's, reads as empty; callers check the journal
        themselves to tell the two apart.
        """

    @abstractmethod
    async def find_for_tasks(
        self, task_ids: Sequence[int], user_id: str
    ) -> dict[int, TaskList]:
        """The list each of the user's tasks sits on, keyed by task id.

        For a surface that holds only task ids — a contact's history feed — and
        labels each with its list. Both the task and the list must be the
        user's, so a cross-owner row never names another user's list. A task
        on no list, a missing task and another user's task are absent.
        """

    @abstractmethod
    async def list_for_user(
        self,
        user_id: str,
        listing: TaskListListing,
        *,
        timely_window: EventDateRange,
    ) -> TaskListPage:
        """List the user's working lists, filtered by archived state and name.

        Templates are neither returned nor counted, whatever the filter.

        ``ACTIVE`` also leaves out an instance list until it is timely: until
        its journal starts by the end of ``timely_window``. One with no journal,
        or that has archived itself once and was unarchived, is always listed.

        ``listing.include_next_copies`` adds each template's next copy to
        ``ACTIVE``: of its copies that are neither archived nor marked as once
        archived by the system, the one whose journal starts earliest from the
        window's first instant and is not cancelled. The name filter applies
        after it is chosen, so a search never makes a later copy the next one.

        Args:
            user_id: The acting user; nobody else's lists are ever returned
                nor counted
            listing: Which lists and which page. ``ACTIVE`` and ``ALL`` come in
                the user's order, ``(position, id)``; ``ARCHIVED``
                most-recently-archived first, ``(archived_at, id)`` descending.
                The name filter matches any part of the name ignoring case,
                with ``%``, ``_`` and ``\\`` matched literally.
            timely_window: The dashboard's upcoming window, as instants in the
                user's timezone

        Returns:
            The page — every matching list when the listing is unpaged — and
            the total across every page, reported even for a page past the end.
        """

    @abstractmethod
    async def list_templates(
        self, user_id: str, archived: TaskListArchiveFilter
    ) -> list[TaskList]:
        """The user's templates for one archived filter, and no other list.

        Oldest first for ``ACTIVE`` and ``ALL``, whatever their positions, and
        most recently archived first for ``ARCHIVED``.
        """

    @abstractmethod
    async def list_for_user_for_update(self, user_id: str) -> list[TaskList]:
        """Every one of the user's lists, locked against other writers.

        For a move, which renumbers every list the owner has: the locks hold
        each list's position until the unit of work commits, so two concurrent
        moves — or a move and a create — run one after the other, and the lists
        are read after the locks are held, so a list created by the writer
        waited on is included. Archived lists and templates are included. Callers must
        already be inside their unit of work, or the locks are released at once.

        Returns:
            The lists in ``(position, id)`` order, possibly empty.
        """

    @abstractmethod
    async def reposition(self, user_id: str, ordered_ids: Sequence[int]) -> None:
        """Number the user's lists ``0, 1, 2…`` in the given order.

        Only the user's own lists are written — an id belonging to someone else
        is ignored — and a list already at its new position is not written at
        all. ``updated_at`` is left as stored: a reorder is not an edit of the
        list itself.

        Args:
            user_id: The acting user.
            ordered_ids: Every list id of the user's, top to bottom.
        """

    @abstractmethod
    async def unassociate_journal(self, journal_id: int, user_id: str) -> list[int]:
        """Clear the association of every one of the user's lists on the journal.

        For a journal delete: the lists survive, unassociated. A system write,
        so archived lists are cleared too. Each list is locked by the update;
        the caller has already locked the journal and its tasks, which is the
        order a journal delete takes them in (journal, tasks, lists).

        Returns:
            The ids of the lists it cleared, ascending.
        """

    @abstractmethod
    async def reassociate_journal(
        self, *, source_journal_id: int, target_journal_id: int, user_id: str
    ) -> list[int]:
        """Move every one of the user's lists on the source journal to the target.

        For a journal merge: the association follows the surviving journal. A
        system write, so archived lists move too. The caller has already locked
        both journals and their tasks, the order a merge takes them in
        (journals, tasks, lists).

        Returns:
            The ids of the lists it moved, ascending.
        """

    @abstractmethod
    async def count_associated_with_journal(self, journal_id: int, user_id: str) -> int:
        """How many of the user's lists, archived ones included, name the journal."""

    @abstractmethod
    async def delete(self, task_list_id: int, user_id: str) -> None:
        """Hard-delete one of the user's lists.

        Deleting only removes the list row. The service decides its tasks'
        fate first, through ``TaskRepository.release_list_tasks`` — tasks
        holding both a creating and a due journal survive as journal-only tasks
        — so the tasks' list column must not cascade on delete.

        **The list is locked without waiting.** The caller holds it
        ``FOR SHARE`` and every task on it; another holder of the list now may
        be queued behind one of those tasks, so waiting for it could deadlock.

        Raises:
            TaskListNotFoundError: When no list with that id belongs to the user.
            TaskListBusyError: When another transaction holds the list, or a
                task joined it after its tasks were released.
        """
