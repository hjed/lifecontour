"""Migration round-trip test for 0155 (list kinds and template columns).

- upgrade ``0154 -> 0155`` adds the columns, both foreign keys with their delete
  rules and the two partial indexes;
- a list stored before the upgrade survives it as an ordinary list;
- downgrade ``0155 -> 0154`` removes all of it, and the upgrade re-runs;
- the downgrade **refuses** while any list is a template, an instance or a copy
  of a template, rather than leaving a template behind as a working list.

Constraint behaviour is covered against the session database in
``test_task_list_kind_constraints.py``. Runs against an isolated throwaway
database so the shared session DB is untouched.
"""

import pytest
from sqlalchemy.engine import URL

from tests.integration.migration_helpers import RunAlembic, execute, index_exists
from tests.integration.migration_helpers import columns as _columns
from tests.integration.tasks.task_seeding import USER_ID

pytestmark = [pytest.mark.integration, pytest.mark.slow]

_TABLE = "task_lists"
_NEW_COLUMNS = {
    "kind",
    "copied_from_template_id",
    "attached_series_id",
    "regeneration_mode",
    "auto_archived",
}
_INDEXED_COLUMNS = {
    "ix_task_lists_copied_from_template_id": "copied_from_template_id",
    "ix_task_lists_attached_series_id": "attached_series_id",
}
_DELETE_RULES = {
    "fk_task_lists_copied_from_template_id": "SET NULL",
    "fk_task_lists_attached_series_id": "RESTRICT",
}

_INSERT_LIST = """
    INSERT INTO task_lists (user_id, name, position)
    VALUES (:owner, 'Packing', 0)
    RETURNING id
"""
_KIND_COLUMNS = """
    SELECT ROW(kind, copied_from_template_id, attached_series_id,
               regeneration_mode, auto_archived)::text
    FROM task_lists WHERE id = :id
"""
_INDEX_DEFINITION = "SELECT indexdef FROM pg_indexes WHERE indexname = :name"
# The delete rule as PostgreSQL reports it, so the test pins the action itself
# rather than trusting the migration's source.
_DELETE_RULE = """
    SELECT delete_rule FROM information_schema.referential_constraints
    WHERE constraint_name = :name
"""


async def _insert_list(url: str) -> int:
    list_id: int = await execute(url, _INSERT_LIST, {"owner": USER_ID})
    return list_id


async def _kind_columns(url: str, list_id: int) -> str:
    row: str = await execute(url, _KIND_COLUMNS, {"id": list_id})
    return row


class TestTaskListKindMigration:
    """0155 adds list kinds without touching an existing list."""

    async def test_upgrade_adds_the_columns_and_downgrade_removes_them(
        self, throwaway_database: URL, run_alembic: RunAlembic
    ) -> None:
        url = throwaway_database.render_as_string(hide_password=False)

        run_alembic(url, "upgrade", "0154")
        assert not _NEW_COLUMNS & await _columns(url, _TABLE)
        list_id = await _insert_list(url)

        run_alembic(url, "upgrade", "0155")
        assert _NEW_COLUMNS <= await _columns(url, _TABLE)
        assert await _kind_columns(url, list_id) == "(ordinary,,,,f)"
        for index, column in _INDEXED_COLUMNS.items():
            definition = await execute(url, _INDEX_DEFINITION, {"name": index})
            assert definition.endswith(f"WHERE ({column} IS NOT NULL)")
        for foreign_key, rule in _DELETE_RULES.items():
            assert await execute(url, _DELETE_RULE, {"name": foreign_key}) == rule

        run_alembic(url, "downgrade", "0154")
        assert not _NEW_COLUMNS & await _columns(url, _TABLE)
        for index in _INDEXED_COLUMNS:
            assert not await index_exists(url, index)
        for foreign_key in _DELETE_RULES:
            assert await execute(url, _DELETE_RULE, {"name": foreign_key}) is None

        run_alembic(url, "upgrade", "0155")
        assert _NEW_COLUMNS <= await _columns(url, _TABLE)

    @pytest.mark.parametrize("kind", ["template", "instance"])
    async def test_downgrade_is_refused_while_a_list_is_not_ordinary(
        self, throwaway_database: URL, run_alembic: RunAlembic, kind: str
    ) -> None:
        url = throwaway_database.render_as_string(hide_password=False)
        run_alembic(url, "upgrade", "0155")
        list_id = await _insert_list(url)
        await execute(
            url,
            "UPDATE task_lists SET kind = :kind WHERE id = :id",
            {"kind": kind, "id": list_id},
        )

        with pytest.raises(RuntimeError, match="cannot be downgraded"):
            run_alembic(url, "downgrade", "0154")

        assert await _kind_columns(url, list_id) == f"({kind},,,,f)"

    async def test_downgrade_is_refused_while_an_ordinary_list_records_a_template(
        self, throwaway_database: URL, run_alembic: RunAlembic
    ) -> None:
        """A list made by *Use template* is ordinary, but its source would go."""
        url = throwaway_database.render_as_string(hide_password=False)
        run_alembic(url, "upgrade", "0155")
        source_id = await _insert_list(url)
        copy_id = await _insert_list(url)
        await execute(
            url,
            "UPDATE task_lists SET copied_from_template_id = :source WHERE id = :id",
            {"source": source_id, "id": copy_id},
        )

        with pytest.raises(RuntimeError, match="cannot be downgraded"):
            run_alembic(url, "downgrade", "0154")

        assert await _kind_columns(url, copy_id) == f"(ordinary,{source_id},,,f)"
