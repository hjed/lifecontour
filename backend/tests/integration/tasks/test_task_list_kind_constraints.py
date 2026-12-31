"""List kinds and the shapes the ``task_lists`` table accepts for each.

Migration 0155 makes a list ordinary, a template or an instance, and gives it
the template it was copied from, a series attachment with its regeneration mode,
and the auto-archived marker (spec *Series Template Lists*).

Each refused row breaks exactly one constraint, so each test names the one that
refused it. Rows are inserted directly, because the ``TaskList`` entity is a
stricter gate than the table.

Each expected violation gets its own test: a failed statement poisons the
surrounding transaction, so the test must end there and let the fixture roll back.
"""

from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import TextClause, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from tests.integration.tasks.task_seeding import USER_ID, create_journal, seed_series

pytestmark = pytest.mark.integration

# Statements are built once at module level so that a ``pytest.raises`` block
# wraps only the execution under test, never the construction of its SQL.
_INSERT_LIST = text(
    """
    INSERT INTO task_lists (
        user_id, name, position, kind, copied_from_template_id,
        associated_journal_id, attached_series_id, regeneration_mode, auto_archived
    )
    VALUES (
        :user_id, 'Packing', 0, :kind, :copied_from_template_id,
        :associated_journal_id, :attached_series_id, :regeneration_mode,
        :auto_archived
    )
    RETURNING id, kind, copied_from_template_id, associated_journal_id,
              attached_series_id, regeneration_mode, auto_archived
    """
)
_INSERT_WITHOUT_KIND = text(
    """
    INSERT INTO task_lists (user_id, name, position)
    VALUES (:user_id, 'Packing', 0)
    RETURNING kind, auto_archived
    """
)
_COPY_FROM_ITSELF = text(
    "UPDATE task_lists SET copied_from_template_id = id WHERE id = :id"
)
_DELETE_LIST = text("DELETE FROM task_lists WHERE id = :id")
_DELETE_SERIES = text("DELETE FROM journal_series WHERE id = :id")
_SELECT_SOURCE = text(
    "SELECT kind, copied_from_template_id FROM task_lists WHERE id = :id"
)

_CHECK_VIOLATION = "23514"
_FOREIGN_KEY_VIOLATION = "23503"
# ``ON DELETE RESTRICT`` raises restrict_violation, not foreign_key_violation.
_RESTRICT_VIOLATION = "23001"
# Larger than any id the session database will hand out.
_UNKNOWN_LIST_ID = 2_000_000_000


def _list(kind: str, **overrides: Any) -> dict[str, Any]:
    """Parameters for a list of ``kind`` with nothing else set."""
    params: dict[str, Any] = {
        "user_id": USER_ID,
        "kind": kind,
        "copied_from_template_id": None,
        "associated_journal_id": None,
        "attached_series_id": None,
        "regeneration_mode": None,
        "auto_archived": False,
    }
    params.update(overrides)
    return params


async def _insert(conn: AsyncConnection, params: dict[str, Any]) -> Any:
    return (await conn.execute(_INSERT_LIST, params)).one()


async def _assert_refused(
    conn: AsyncConnection,
    statement: TextClause,
    params: dict[str, Any],
    *,
    constraint: str,
    sqlstate: str = _CHECK_VIOLATION,
) -> None:
    """Run a write the table must refuse, and check what refused it."""
    with pytest.raises(IntegrityError) as exc_info:
        await conn.execute(statement, params)
    assert getattr(exc_info.value.orig, "sqlstate", None) == sqlstate
    assert f'"{constraint}"' in str(exc_info.value)


@pytest_asyncio.fixture
async def template_id(async_connection: AsyncConnection) -> int:
    """An unattached template owned by the test user."""
    return int((await _insert(async_connection, _list("template"))).id)


@pytest_asyncio.fixture
async def series_id(async_connection: AsyncConnection) -> UUID:
    """A series owned by the test user."""
    return await seed_series(async_connection)


@pytest_asyncio.fixture
async def journal_id(async_connection: AsyncConnection) -> int:
    """A journal for lists to be associated with."""
    return await create_journal(SqlJournalRepository(async_connection), title="Trip")


class TestListShapesAreAccepted:
    """Every shape a kind may take is storable."""

    async def test_a_list_inserted_without_a_kind_is_ordinary(
        self, async_connection: AsyncConnection
    ) -> None:
        row = (
            await async_connection.execute(_INSERT_WITHOUT_KIND, {"user_id": USER_ID})
        ).one()

        assert (row.kind, row.auto_archived) == ("ordinary", False)

    @pytest.mark.parametrize("kind", ["ordinary", "instance"])
    async def test_a_working_list_may_record_its_template_and_a_journal(
        self,
        async_connection: AsyncConnection,
        template_id: int,
        journal_id: int,
        kind: str,
    ) -> None:
        row = await _insert(
            async_connection,
            _list(
                kind,
                copied_from_template_id=template_id,
                associated_journal_id=journal_id,
            ),
        )

        assert row.kind == kind
        assert row.copied_from_template_id == template_id
        assert row.associated_journal_id == journal_id

    @pytest.mark.parametrize("mode", ["each_journal", "after_previous"])
    async def test_a_template_may_be_attached_in_each_mode(
        self, async_connection: AsyncConnection, series_id: UUID, mode: str
    ) -> None:
        row = await _insert(
            async_connection,
            _list("template", attached_series_id=series_id, regeneration_mode=mode),
        )

        assert (row.attached_series_id, row.regeneration_mode) == (series_id, mode)

    async def test_an_instance_may_have_lost_its_template_and_journal(
        self, async_connection: AsyncConnection
    ) -> None:
        """Both can be deleted while the copy lives on, archived once or not."""
        row = await _insert(async_connection, _list("instance", auto_archived=True))

        assert row.auto_archived is True
        assert row.copied_from_template_id is None
        assert row.associated_journal_id is None

    async def test_a_journal_may_hold_two_copies_of_one_template(
        self, async_connection: AsyncConnection, template_id: int, journal_id: int
    ) -> None:
        """Merging two journals keeps the copy each of them held."""
        copy = _list(
            "instance",
            copied_from_template_id=template_id,
            associated_journal_id=journal_id,
        )

        first = await _insert(async_connection, copy)
        second = await _insert(async_connection, copy)

        assert first.id != second.id


class TestListShapesAreRefused:
    """One refusal per CHECK."""

    async def test_an_unknown_kind(self, async_connection: AsyncConnection) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list("shopping"),
            constraint="ck_task_lists_kind",
        )

    async def test_a_template_copied_from_a_template(
        self, async_connection: AsyncConnection, template_id: int
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list("template", copied_from_template_id=template_id),
            constraint="ck_task_lists_template_not_a_copy",
        )

    async def test_a_template_associated_with_a_journal(
        self, async_connection: AsyncConnection, journal_id: int
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list("template", associated_journal_id=journal_id),
            constraint="ck_task_lists_template_not_associated",
        )

    async def test_a_list_copied_from_itself(
        self, async_connection: AsyncConnection
    ) -> None:
        row = await _insert(async_connection, _list("ordinary"))

        await _assert_refused(
            async_connection,
            _COPY_FROM_ITSELF,
            {"id": row.id},
            constraint="ck_task_lists_not_copied_from_self",
        )

    @pytest.mark.parametrize("kind", ["ordinary", "instance"])
    async def test_a_working_list_attached_to_a_series(
        self, async_connection: AsyncConnection, series_id: UUID, kind: str
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list(kind, attached_series_id=series_id, regeneration_mode="each_journal"),
            constraint="ck_task_lists_series_only_on_template",
        )

    async def test_an_unknown_regeneration_mode(
        self, async_connection: AsyncConnection, series_id: UUID
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list("template", attached_series_id=series_id, regeneration_mode="daily"),
            constraint="ck_task_lists_regeneration_mode",
        )

    async def test_a_series_without_a_mode(
        self, async_connection: AsyncConnection, series_id: UUID
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list("template", attached_series_id=series_id),
            constraint="ck_task_lists_regeneration_matches_series",
        )

    async def test_a_mode_without_a_series(
        self, async_connection: AsyncConnection
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list("template", regeneration_mode="each_journal"),
            constraint="ck_task_lists_regeneration_matches_series",
        )

    @pytest.mark.parametrize("kind", ["ordinary", "template"])
    async def test_the_auto_archived_marker_off_an_instance(
        self, async_connection: AsyncConnection, kind: str
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list(kind, auto_archived=True),
            constraint="ck_task_lists_auto_archived_only_on_instance",
        )


class TestListReferences:
    """What the two foreign keys refuse, and what a delete does."""

    async def test_an_unknown_template_is_refused(
        self, async_connection: AsyncConnection
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list("instance", copied_from_template_id=_UNKNOWN_LIST_ID),
            constraint="fk_task_lists_copied_from_template_id",
            sqlstate=_FOREIGN_KEY_VIOLATION,
        )

    async def test_an_unknown_series_is_refused(
        self, async_connection: AsyncConnection
    ) -> None:
        await _assert_refused(
            async_connection,
            _INSERT_LIST,
            _list(
                "template",
                attached_series_id=uuid4(),
                regeneration_mode="each_journal",
            ),
            constraint="fk_task_lists_attached_series_id",
            sqlstate=_FOREIGN_KEY_VIOLATION,
        )

    async def test_deleting_a_series_with_a_template_attached_is_refused(
        self, async_connection: AsyncConnection, series_id: UUID
    ) -> None:
        """The backstop behind the series services, which detach first."""
        await _insert(
            async_connection,
            _list(
                "template",
                attached_series_id=series_id,
                regeneration_mode="after_previous",
            ),
        )

        await _assert_refused(
            async_connection,
            _DELETE_SERIES,
            {"id": series_id},
            constraint="fk_task_lists_attached_series_id",
            sqlstate=_RESTRICT_VIOLATION,
        )

    async def test_deleting_a_template_keeps_its_copy_and_forgets_the_link(
        self, async_connection: AsyncConnection, template_id: int
    ) -> None:
        copy = await _insert(
            async_connection, _list("instance", copied_from_template_id=template_id)
        )

        await async_connection.execute(_DELETE_LIST, {"id": template_id})

        kept = (await async_connection.execute(_SELECT_SOURCE, {"id": copy.id})).one()
        assert (kept.kind, kept.copied_from_template_id) == ("instance", None)
