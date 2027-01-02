"""SQL implementation of :class:`TaskListRepository`.

Follows :mod:`.task_repository`'s conventions: every query selects
``_TASK_LIST_COLUMNS`` and every row goes through ``_row_to_task_list``, and
every statement filters on ``user_id`` so another user's list is never reached.
"""

from collections.abc import Sequence
from typing import Any

from core_shared.models.journals import EventDateRange
from core_shared.models.journals.event_state import EventState
from core_shared.models.tasks import (
    RegenerationMode,
    SeriesAttachment,
    TaskIcon,
    TaskList,
    TaskListArchiveFilter,
    TaskListBusyError,
    TaskListKind,
    TaskListListing,
    TaskListNotFoundError,
    TaskListPage,
)
from sqlalchemy import TextClause, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.tasks.models.repositories import TaskListRepository

# Declared once so the column list and the row -> entity mapper stay in step.
_TASK_LIST_COLUMNS = ", ".join(
    (
        "id",
        "user_id",
        "name",
        "icon",
        "position",
        "archived_at",
        "associated_journal_id",
        "kind",
        "copied_from_template_id",
        "attached_series_id",
        "regeneration_mode",
        "auto_archived",
        "created_at",
        "updated_at",
    )
)

# The new list's position is computed in the INSERT itself, over every list the
# owner has — archived ones included, so an unarchived list returns to its old
# place. ``save`` takes ``_LOCK_OWNER_LISTS`` first, so the INSERT's snapshot is
# taken after any move holding them has committed. Two first-ever lists can
# still share position 0 (there is nothing to lock yet); ``(position, id)``
# keeps the order total, which is why positions are not unique.
_INSERT = text(
    f"""
    INSERT INTO task_lists (
        user_id, name, icon, position, archived_at, associated_journal_id,
        kind, copied_from_template_id, attached_series_id, regeneration_mode,
        auto_archived
    )
    VALUES (
        :user_id,
        :name,
        :icon,
        (
            SELECT COALESCE(MAX(position) + 1, 0)
            FROM task_lists
            -- asyncpg deduces one type per parameter; the comparison alone
            -- would deduce ``text`` beside the column's ``varchar``.
            WHERE user_id = CAST(:user_id AS VARCHAR)
        ),
        :archived_at,
        :associated_journal_id,
        :kind,
        :copied_from_template_id,
        :attached_series_id,
        :regeneration_mode,
        :auto_archived
    )
    RETURNING {_TASK_LIST_COLUMNS}
    """
)

# ``position`` and ``created_at`` are deliberately absent: only reordering moves
# a list, so a rename racing a reorder cannot undo it. So are ``kind`` and
# ``copied_from_template_id``, which say how the list was made. Every other
# column is written as given, the association and the series attachment
# included, so callers update from the row they read under its lock.
_UPDATE = text(
    f"""
    UPDATE task_lists
    SET name = :name,
        icon = :icon,
        archived_at = :archived_at,
        associated_journal_id = :associated_journal_id,
        attached_series_id = :attached_series_id,
        regeneration_mode = :regeneration_mode,
        auto_archived = :auto_archived,
        updated_at = now()
    WHERE id = :id AND user_id = :user_id
    RETURNING {_TASK_LIST_COLUMNS}
    """
)

_FIND = text(
    f"""
    SELECT {_TASK_LIST_COLUMNS}
    FROM task_lists
    WHERE id = :id AND user_id = :user_id
    """
)

# ``FOR NO KEY UPDATE``, as for tasks: it excludes other writers of the list
# without blocking the ``FOR KEY SHARE`` a foreign-key check against it takes.
_FIND_FOR_UPDATE = text(
    f"""
    SELECT {_TASK_LIST_COLUMNS}
    FROM task_lists
    WHERE id = :id AND user_id = :user_id
    FOR NO KEY UPDATE
    """
)

# ``FOR SHARE``, for a *task* write that must hold its list writable until it
# commits. It conflicts with the ``FOR NO KEY UPDATE`` every list write takes —
# so an archive waits for an in-flight task write, and a task write waits for an
# in-flight archive and then reads the archived row — but not with another task
# write's share lock, so writes to different tasks on one list never queue.
_FIND_FOR_SHARE = text(
    f"""
    SELECT {_TASK_LIST_COLUMNS}
    FROM task_lists
    WHERE id = :id AND user_id = :user_id
    FOR SHARE
    """
)

_IN_USER_ORDER = "ORDER BY position, id"

# Locks every list the owner has against other position writers: a move, and
# the create that appends below them. The rows are locked in ``id`` order —
# which no move changes — rather than in ``(position, id)``, so two of them
# always take the locks in the same order and cannot deadlock.
#
# It is a statement of its own, run before the positions are read, because
# under READ COMMITTED a statement that waited on a lock still reads with the
# snapshot it started with: it would miss the positions the holder committed,
# and a list the holder created. The read that follows takes a fresh snapshot.
_LOCK_OWNER_LISTS = text(
    """
    SELECT id
    FROM task_lists
    WHERE user_id = :user_id
    ORDER BY id
    FOR NO KEY UPDATE
    """
)

# Every list the owner has, archived ones included — a move renumbers them too,
# keeping each where it was relative to its neighbours.
_LIST_ALL = text(
    f"""
    SELECT {_TASK_LIST_COLUMNS}
    FROM task_lists
    WHERE user_id = :user_id
    {_IN_USER_ORDER}
    """
)

# Positions from each id's place in the given order, 0 at the top. A row
# already in place is skipped (``IS DISTINCT FROM``), so a no-op move writes
# nothing. ``updated_at`` is left alone: a reorder is not an edit of the list.
_REPOSITION = text(
    """
    UPDATE task_lists AS lists
    SET position = ordered.new_position
    FROM (
        SELECT id, (ordinality - 1)::integer AS new_position
        FROM unnest(CAST(:ordered_ids AS integer[])) WITH ORDINALITY AS t(id)
    ) AS ordered
    WHERE lists.id = ordered.id
      AND lists.user_id = :user_id
      AND lists.position IS DISTINCT FROM ordered.new_position
    """
)

_COUNT_COPIES_BY_TEMPLATE = text(
    """
    SELECT copied_from_template_id, COUNT(*) AS copy_count
    FROM task_lists
    WHERE copied_from_template_id = ANY(CAST(:template_ids AS integer[]))
      AND user_id = :user_id
    GROUP BY copied_from_template_id
    """
)

# Each template's next copy. The journal order is settled by the lists' own, so
# two copies on one journal still give one answer.
_NEXT_COPIES = """
    SELECT DISTINCT ON (copies.copied_from_template_id) copies.id
    FROM task_lists AS copies
    JOIN journals
      ON journals.id = copies.associated_journal_id
     AND journals.user_id = copies.user_id
    WHERE copies.user_id = :user_id
      AND copies.kind = :instance_kind
      AND copies.copied_from_template_id IS NOT NULL
      AND copies.archived_at IS NULL
      AND NOT copies.auto_archived
      AND journals.event_date_range_start >= :timely_from
      AND NOT EXISTS (
          SELECT 1
          FROM journal_calendar_info
          WHERE journal_calendar_info.journal_id = journals.id
            AND journal_calendar_info.event_state = :cancelled
      )
    ORDER BY copies.copied_from_template_id, journals.event_date_range_start,
             copies.position, copies.id
"""

# No lower bound: a list whose journal has passed stays until it is archived.
_TIMELY = """
        kind <> :instance_kind
        OR auto_archived
        OR associated_journal_id IS NULL
        OR EXISTS (
            SELECT 1
            FROM journals
            WHERE journals.id = task_lists.associated_journal_id
              AND journals.user_id = task_lists.user_id
              AND journals.event_date_range_start <= :timely_until
        )
"""

_TEMPLATE_ARCHIVE_CLAUSES = {
    TaskListArchiveFilter.ACTIVE: "AND archived_at IS NULL",
    TaskListArchiveFilter.ARCHIVED: "AND archived_at IS NOT NULL",
    TaskListArchiveFilter.ALL: "",
}

_ARCHIVE_CLAUSES = {
    **_TEMPLATE_ARCHIVE_CLAUSES,
    TaskListArchiveFilter.ACTIVE: f"AND archived_at IS NULL AND ({_TIMELY})",
}

_ACTIVE_WITH_NEXT_COPIES = (
    f"AND archived_at IS NULL AND ({_TIMELY} OR id IN ({_NEXT_COPIES}))"
)

# Archived lists come most recently archived first, the order the archived page
# groups by; the id breaks a tie on the instant, so pages never overlap.
_LISTING_ORDERS = {
    TaskListArchiveFilter.ACTIVE: _IN_USER_ORDER,
    TaskListArchiveFilter.ARCHIVED: "ORDER BY archived_at DESC, id DESC",
    TaskListArchiveFilter.ALL: _IN_USER_ORDER,
}

_CREATION_ORDER = "ORDER BY created_at, id"

_TEMPLATE_LISTING_ORDERS = {
    **_LISTING_ORDERS,
    TaskListArchiveFilter.ACTIVE: _CREATION_ORDER,
    TaskListArchiveFilter.ALL: _CREATION_ORDER,
}

_NAME_CONTAINS = "AND name ILIKE :name_pattern ESCAPE '\\'"


def _contains_pattern(fragment: str) -> str:
    """An ``ILIKE`` pattern matching ``fragment`` anywhere, its own ``%``, ``_``
    and ``\\`` taken literally."""
    escaped = fragment.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# A delete's exclusive lock on the list, taken without waiting: the caller
# already holds the list ``FOR SHARE`` and every task on it, so another holder
# of the list now may be queued behind one of those tasks and waiting could
# deadlock. See ``TaskRepository``'s lock order.
_LOCK_FOR_DELETE = text(
    "SELECT id FROM task_lists WHERE id = :id AND user_id = :user_id FOR UPDATE NOWAIT"
)
_DELETE = text("DELETE FROM task_lists WHERE id = :id AND user_id = :user_id")
# PostgreSQL's ``lock_not_available``, raised by ``NOWAIT``.
_LOCK_NOT_AVAILABLE = "55P03"
# A task is still on the list: ``restrict_violation``, which PostgreSQL before 18
# reports as ``foreign_key_violation``.
_STILL_REFERENCED = ("23001", "23503")

_FIND_BY_IDS = text(
    f"""
    SELECT {_TASK_LIST_COLUMNS}
    FROM task_lists
    WHERE id = ANY(:ids) AND user_id = :user_id
    """
)

# Served by ``ix_task_lists_associated_journal_id``'s partial index; archived
# lists sort below the active ones, as the journal page draws them.
_FIND_ASSOCIATED_WITH_JOURNAL = text(
    f"""
    SELECT {_TASK_LIST_COLUMNS}
    FROM task_lists
    WHERE associated_journal_id = :journal_id AND user_id = :user_id
    ORDER BY (archived_at IS NOT NULL), position, id
    """
)

# Both owners are checked: a task row naming another owner's list must not
# reveal that list's name.
_FIND_FOR_TASKS = text(
    f"""
    SELECT tasks.id AS task_id,
           {", ".join(f"task_lists.{column}" for column in _TASK_LIST_COLUMNS.split(", "))}
    FROM tasks
    JOIN task_lists ON task_lists.id = tasks.task_list_id
    WHERE tasks.id = ANY(:task_ids)
      AND tasks.user_id = :user_id
      AND task_lists.user_id = :user_id
    """
)


# The owner's lists on a journal, locked in ``id`` order — the order
# ``_LOCK_OWNER_LISTS`` takes — before a journal delete or merge rewrites their
# association, so it cannot cross a create or reorder holding some of them. A
# bare UPDATE would lock them in scan order instead.
_LOCK_ASSOCIATED_WITH_JOURNAL = text(
    """
    SELECT id
    FROM task_lists
    WHERE associated_journal_id = :journal_id AND user_id = :user_id
    ORDER BY id
    FOR NO KEY UPDATE
    """
)

# A system write on behalf of a journal delete: no archived check, every one of
# the owner's lists on the journal.
_UNASSOCIATE_JOURNAL = text(
    """
    UPDATE task_lists
    SET associated_journal_id = NULL,
        updated_at = now()
    WHERE associated_journal_id = :journal_id AND user_id = :user_id
    RETURNING id
    """
)

# The merge's counterpart: the association follows the surviving journal.
_REASSOCIATE_JOURNAL = text(
    """
    UPDATE task_lists
    SET associated_journal_id = :target_journal_id,
        updated_at = now()
    WHERE associated_journal_id = :source_journal_id AND user_id = :user_id
    RETURNING id
    """
)

_COUNT_ASSOCIATED_WITH_JOURNAL = text(
    """
    SELECT COUNT(*)
    FROM task_lists
    WHERE associated_journal_id = :journal_id AND user_id = :user_id
    """
)


def _row_to_task_list(row: Any) -> TaskList:
    """Map a ``task_lists`` row to a :class:`TaskList` entity."""
    return TaskList(
        id=row.id,
        user_id=row.user_id,
        name=row.name,
        icon=None if row.icon is None else TaskIcon(row.icon),
        position=row.position,
        archived_at=row.archived_at,
        associated_journal_id=row.associated_journal_id,
        kind=TaskListKind(row.kind),
        copied_from_template_id=row.copied_from_template_id,
        series_attachment=_row_to_series_attachment(row),
        auto_archived=row.auto_archived,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _row_to_series_attachment(row: Any) -> SeriesAttachment | None:
    """Rebuild a template's series attachment from its two stored columns."""
    if row.attached_series_id is None:
        return None
    return SeriesAttachment(
        series_id=row.attached_series_id,
        mode=RegenerationMode(row.regeneration_mode),
    )


def _insert_params(task_list: TaskList) -> dict[str, Any]:
    """Every column an insert sets: how the list was made, and the rest."""
    return {
        **_write_params(task_list),
        "kind": task_list.kind.value,
        "copied_from_template_id": task_list.copied_from_template_id,
    }


def _write_params(task_list: TaskList) -> dict[str, Any]:
    """The columns a caller may set on insert and update alike."""
    attachment = task_list.series_attachment
    return {
        "user_id": task_list.user_id,
        "name": task_list.name,
        "icon": None if task_list.icon is None else task_list.icon.value,
        "archived_at": task_list.archived_at,
        "associated_journal_id": task_list.associated_journal_id,
        "attached_series_id": None if attachment is None else attachment.series_id,
        "regeneration_mode": None if attachment is None else attachment.mode.value,
        "auto_archived": task_list.auto_archived,
    }


class SqlTaskListRepository(TaskListRepository):
    """SQL implementation of the task list repository."""

    def __init__(self, conn: AsyncConnection) -> None:
        """Initialize with database connection."""
        self.conn = conn

    async def save(self, task_list: TaskList) -> TaskList:
        """Insert a new list at the bottom, or update an existing one.

        An insert first locks the owner's lists, as a move does, so the bottom
        it computes is the one a concurrent move leaves behind.
        """
        if task_list.id is None:
            await self._lock_owner_lists(task_list.user_id)
            result = await self.conn.execute(_INSERT, _insert_params(task_list))
            return _row_to_task_list(result.one())

        result = await self.conn.execute(
            _UPDATE, {"id": task_list.id, **_write_params(task_list)}
        )
        row = result.fetchone()
        if row is None:
            # The id may exist and belong to somebody else; saying so would
            # leak its existence, so an unowned list is simply not found.
            raise TaskListNotFoundError(task_list.id)
        return _row_to_task_list(row)

    async def find_by_id(self, task_list_id: int, user_id: str) -> TaskList | None:
        """Find one of the user's lists by id."""
        return await self._find_one(_FIND, task_list_id, user_id)

    async def find_by_id_for_update(
        self, task_list_id: int, user_id: str
    ) -> TaskList | None:
        """Find one of the user's lists and lock its row against other writers."""
        return await self._find_one(_FIND_FOR_UPDATE, task_list_id, user_id)

    async def find_by_id_for_share(
        self, task_list_id: int, user_id: str
    ) -> TaskList | None:
        """Find one of the user's lists and hold it against list writers."""
        return await self._find_one(_FIND_FOR_SHARE, task_list_id, user_id)

    async def find_by_ids(
        self, task_list_ids: Sequence[int], user_id: str
    ) -> dict[int, TaskList]:
        """The user's lists among ``task_list_ids``, keyed by id."""
        if not task_list_ids:
            return {}
        result = await self.conn.execute(
            _FIND_BY_IDS, {"ids": list(task_list_ids), "user_id": user_id}
        )
        found = [_row_to_task_list(row) for row in result.fetchall()]
        return {
            task_list.id: task_list for task_list in found if task_list.id is not None
        }

    async def find_associated_with_journal(
        self, journal_id: int, user_id: str
    ) -> list[TaskList]:
        """The user's lists on a journal, active before archived."""
        result = await self.conn.execute(
            _FIND_ASSOCIATED_WITH_JOURNAL,
            {"journal_id": journal_id, "user_id": user_id},
        )
        return [_row_to_task_list(row) for row in result.fetchall()]

    async def find_for_tasks(
        self, task_ids: Sequence[int], user_id: str
    ) -> dict[int, TaskList]:
        """The list each of the user's tasks sits on, keyed by task id."""
        if not task_ids:
            return {}
        result = await self.conn.execute(
            _FIND_FOR_TASKS, {"task_ids": list(task_ids), "user_id": user_id}
        )
        return {row.task_id: _row_to_task_list(row) for row in result.fetchall()}

    async def list_templates(
        self, user_id: str, archived: TaskListArchiveFilter
    ) -> list[TaskList]:
        """The user's templates for one archived filter, and no other list."""
        result = await self.conn.execute(
            text(
                f"SELECT {_TASK_LIST_COLUMNS} FROM task_lists "
                "WHERE user_id = :user_id AND kind = :template_kind "
                f"{_TEMPLATE_ARCHIVE_CLAUSES[archived]} "
                f"{_TEMPLATE_LISTING_ORDERS[archived]}"
            ),
            {"user_id": user_id, "template_kind": TaskListKind.TEMPLATE.value},
        )
        return [_row_to_task_list(row) for row in result.fetchall()]

    async def count_copies_by_template(
        self, template_ids: Sequence[int], user_id: str
    ) -> dict[int, int]:
        """How many of the user's lists were copied from each template."""
        if not template_ids:
            return {}
        result = await self.conn.execute(
            _COUNT_COPIES_BY_TEMPLATE,
            {"template_ids": list(template_ids), "user_id": user_id},
        )
        return {int(row.copied_from_template_id): int(row.copy_count) for row in result}

    async def list_for_user(
        self,
        user_id: str,
        listing: TaskListListing,
        *,
        timely_window: EventDateRange,
    ) -> TaskListPage:
        """List the user's working lists for one listing: filtered, ordered, paged.

        An unpaged listing is one statement and its total is its length; a
        paged one counts separately, because a page past the end has no row to
        carry a window total and must still report one.
        """
        with_next_copies = (
            listing.include_next_copies
            and listing.archived is TaskListArchiveFilter.ACTIVE
        )
        archive_clause = (
            _ACTIVE_WITH_NEXT_COPIES
            if with_next_copies
            else _ARCHIVE_CLAUSES[listing.archived]
        )
        where = f"WHERE user_id = :user_id AND kind <> :template_kind {archive_clause}"
        params: dict[str, Any] = {
            "user_id": user_id,
            "template_kind": TaskListKind.TEMPLATE.value,
        }
        if listing.archived is TaskListArchiveFilter.ACTIVE:
            params["instance_kind"] = TaskListKind.INSTANCE.value
            params["timely_until"] = timely_window.end
        if with_next_copies:
            params["timely_from"] = timely_window.start
            params["cancelled"] = EventState.CANCELLED.value
        if listing.name_contains is not None:
            where = f"{where} {_NAME_CONTAINS}"
            params["name_pattern"] = _contains_pattern(listing.name_contains)

        select = (
            f"SELECT {_TASK_LIST_COLUMNS} FROM task_lists {where} "
            f"{_LISTING_ORDERS[listing.archived]}"
        )
        if listing.page is None:
            result = await self.conn.execute(text(select), params)
            task_lists = tuple(_row_to_task_list(row) for row in result.fetchall())
            return TaskListPage(task_lists=task_lists, total=len(task_lists))

        result = await self.conn.execute(
            text(f"{select} LIMIT :limit OFFSET :offset"),
            {**params, "limit": listing.page.limit, "offset": listing.page.offset},
        )
        total = await self.conn.execute(
            text(f"SELECT COUNT(*) FROM task_lists {where}"), params
        )
        return TaskListPage(
            task_lists=tuple(_row_to_task_list(row) for row in result.fetchall()),
            total=int(total.scalar_one()),
        )

    async def list_for_user_for_update(self, user_id: str) -> list[TaskList]:
        """Every one of the user's lists, archived included, locked against
        other writers, in ``(position, id)`` order."""
        await self._lock_owner_lists(user_id)
        result = await self.conn.execute(_LIST_ALL, {"user_id": user_id})
        return [_row_to_task_list(row) for row in result.fetchall()]

    async def reposition(self, user_id: str, ordered_ids: Sequence[int]) -> None:
        """Number the user's lists densely in the given order."""
        if not ordered_ids:
            return
        await self.conn.execute(
            _REPOSITION, {"user_id": user_id, "ordered_ids": list(ordered_ids)}
        )

    async def serialize_deletes(self, task_list_id: int) -> None:
        """A transaction-scoped advisory lock keyed on the list, not a row lock."""
        await self.conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"task_list_delete:{task_list_id}"},
        )

    async def delete(self, task_list_id: int, user_id: str) -> None:
        """Hard-delete one of the user's lists, locking it without waiting."""
        params = {"id": task_list_id, "user_id": user_id}
        try:
            locked = (await self.conn.execute(_LOCK_FOR_DELETE, params)).fetchone()
            if locked is None:
                raise TaskListNotFoundError(task_list_id)
            await self.conn.execute(_DELETE, params)
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) in (
                _LOCK_NOT_AVAILABLE,
                *_STILL_REFERENCED,
            ):
                raise TaskListBusyError(task_list_id) from error
            raise

    async def unassociate_journal(self, journal_id: int, user_id: str) -> list[int]:
        """Clear every one of the owner's lists on the journal; their ids, ascending."""
        await self._lock_associated_with_journal(journal_id, user_id)
        result = await self.conn.execute(
            _UNASSOCIATE_JOURNAL, {"journal_id": journal_id, "user_id": user_id}
        )
        return sorted(int(row.id) for row in result.fetchall())

    async def reassociate_journal(
        self, *, source_journal_id: int, target_journal_id: int, user_id: str
    ) -> list[int]:
        """Move the owner's lists on the source journal to the target; ids, ascending."""
        await self._lock_associated_with_journal(source_journal_id, user_id)
        result = await self.conn.execute(
            _REASSOCIATE_JOURNAL,
            {
                "source_journal_id": source_journal_id,
                "target_journal_id": target_journal_id,
                "user_id": user_id,
            },
        )
        return sorted(int(row.id) for row in result.fetchall())

    async def count_associated_with_journal(self, journal_id: int, user_id: str) -> int:
        """How many of the owner's lists name the journal."""
        result = await self.conn.execute(
            _COUNT_ASSOCIATED_WITH_JOURNAL,
            {"journal_id": journal_id, "user_id": user_id},
        )
        return int(result.scalar_one())

    async def _lock_associated_with_journal(
        self, journal_id: int, user_id: str
    ) -> None:
        await self.conn.execute(
            _LOCK_ASSOCIATED_WITH_JOURNAL,
            {"journal_id": journal_id, "user_id": user_id},
        )

    async def _lock_owner_lists(self, user_id: str) -> None:
        await self.conn.execute(_LOCK_OWNER_LISTS, {"user_id": user_id})

    async def _find_one(
        self, query: TextClause, task_list_id: int, user_id: str
    ) -> TaskList | None:
        result = await self.conn.execute(
            query, {"id": task_list_id, "user_id": user_id}
        )
        row = result.fetchone()
        return None if row is None else _row_to_task_list(row)
