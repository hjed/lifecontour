"""Migration round-trip test for 0156 (gear maintenance items).

- upgrade ``0155 -> 0156`` turns each entry's gear item into its one listed item,
  writes no events, and keeps the entry's own column as a mirror;
- deleting a gear item keeps the entry and its other items;
- downgrade ``0156 -> 0155`` refills the mirror from the first item and removes
  entries the old schema cannot hold;
- upgrade ``0156 -> 0157`` drops the mirror, and its downgrade refills it.

Runs against an isolated throwaway database so the shared session DB is untouched.
"""

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.migration_helpers import columns as _columns
from tests.integration.migration_helpers import table_exists as _table_exists

_ITEMS = "journal_gear_maintenance_items"
_ROPE = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
_HARNESS = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


async def _run(
    engine_url: str, sql: str, params: dict[str, Any] | None = None
) -> list[Any]:
    engine = create_async_engine(engine_url)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params or {})
            return list(result.fetchall()) if result.returns_rows else []
    finally:
        await engine.dispose()


async def _seed(engine_url: str) -> tuple[int, int]:
    """Two GEAR_MAINTENANCE journals at the 0155 schema: a rope's and a harness's."""
    await _run(
        engine_url,
        "INSERT INTO gear_items (id, user_id, name) VALUES "
        "(:rope, 'user-1', 'Rope'), (:harness, 'user-1', 'Harness')",
        {"rope": _ROPE, "harness": _HARNESS},
    )
    journal_ids = []
    for gear_item_id in (_ROPE, _HARNESS):
        [journal] = await _run(
            engine_url,
            "INSERT INTO journals (user_id, title, content, "
            "event_date_range_start, event_date_range_end) "
            "VALUES ('user-1', 'Check', '', now(), now()) RETURNING id",
        )
        await _run(
            engine_url,
            "INSERT INTO journal_gear_maintenance_data "
            "(journal_id, gear_item_id, maintenance_type) "
            "VALUES (:journal_id, :gear_item_id, 'routine maintenance')",
            {"journal_id": journal.id, "gear_item_id": gear_item_id},
        )
        journal_ids.append(int(journal.id))
    return journal_ids[0], journal_ids[1]


async def _gear(engine_url: str, table: str) -> list[tuple[int, str | None]]:
    rows = await _run(
        engine_url,
        f"SELECT journal_id, gear_item_id::text AS gear_item_id FROM {table} "
        "ORDER BY journal_id, gear_item_id",
    )
    return [(row.journal_id, row.gear_item_id) for row in rows]


@pytest.mark.integration
@pytest.mark.slow
class TestGearMaintenanceItemsMigration:
    async def test_each_entry_gains_its_gear_item_as_an_item(
        self,
        throwaway_database: URL,
        run_alembic: Callable[[str, str, str], None],
    ) -> None:
        url = throwaway_database.render_as_string(hide_password=False)
        run_alembic(url, "upgrade", "0155")
        rope_journal, harness_journal = await _seed(url)

        run_alembic(url, "upgrade", "0156")

        expected = [(rope_journal, _ROPE), (harness_journal, _HARNESS)]
        assert await _gear(url, _ITEMS) == expected
        assert await _gear(url, "journal_gear_maintenance_data") == expected
        [outbox] = await _run(url, "SELECT count(*) AS n FROM outbox_events")
        assert outbox.n == 0

    async def test_deleting_gear_keeps_the_entry_through_a_downgrade(
        self,
        throwaway_database: URL,
        run_alembic: Callable[[str, str, str], None],
    ) -> None:
        url = throwaway_database.render_as_string(hide_password=False)
        run_alembic(url, "upgrade", "0155")
        rope_journal, harness_journal = await _seed(url)
        run_alembic(url, "upgrade", "0156")
        await _run(
            url,
            f"INSERT INTO {_ITEMS} (journal_id, gear_item_id, position) "
            "VALUES (:journal_id, :gear_item_id, 1)",
            {"journal_id": harness_journal, "gear_item_id": _ROPE},
        )

        await _run(url, "DELETE FROM gear_items WHERE id = :id", {"id": _HARNESS})

        assert await _gear(url, "journal_gear_maintenance_data") == [
            (rope_journal, _ROPE),
            (harness_journal, None),
        ]
        assert await _gear(url, _ITEMS) == [
            (rope_journal, _ROPE),
            (harness_journal, _ROPE),
        ]

        run_alembic(url, "downgrade", "0155")

        assert not await _table_exists(url, _ITEMS)
        assert await _gear(url, "journal_gear_maintenance_data") == [
            (rope_journal, _ROPE),
            (harness_journal, _ROPE),
        ]

    async def test_downgrade_removes_an_entry_without_gear(
        self,
        throwaway_database: URL,
        run_alembic: Callable[[str, str, str], None],
    ) -> None:
        url = throwaway_database.render_as_string(hide_password=False)
        run_alembic(url, "upgrade", "0155")
        rope_journal, _ = await _seed(url)
        run_alembic(url, "upgrade", "0156")
        await _run(url, "DELETE FROM gear_items WHERE id = :id", {"id": _HARNESS})

        run_alembic(url, "downgrade", "0155")

        assert await _gear(url, "journal_gear_maintenance_data") == [
            (rope_journal, _ROPE)
        ]

    async def test_the_mirror_goes_and_comes_back_from_the_first_item(
        self,
        throwaway_database: URL,
        run_alembic: Callable[[str, str, str], None],
    ) -> None:
        url = throwaway_database.render_as_string(hide_password=False)
        run_alembic(url, "upgrade", "0155")
        rope_journal, harness_journal = await _seed(url)
        run_alembic(url, "upgrade", "0156")
        # The harness stays first, though the rope's id sorts before it.
        await _run(
            url,
            f"INSERT INTO {_ITEMS} (journal_id, gear_item_id, position) "
            "VALUES (:journal_id, :gear_item_id, 1)",
            {"journal_id": harness_journal, "gear_item_id": _ROPE},
        )
        await _run(
            url,
            f"DELETE FROM {_ITEMS} WHERE journal_id = :journal_id",
            {"journal_id": rope_journal},
        )

        run_alembic(url, "upgrade", "0157")

        assert "gear_item_id" not in await _columns(
            url, "journal_gear_maintenance_data"
        )
        assert await _gear(url, _ITEMS) == [
            (harness_journal, _ROPE),
            (harness_journal, _HARNESS),
        ]

        run_alembic(url, "downgrade", "0156")

        assert await _gear(url, "journal_gear_maintenance_data") == [
            (rope_journal, None),
            (harness_journal, _HARNESS),
        ]
