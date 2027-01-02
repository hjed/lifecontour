"""Each Snipe-IT record's row names the journal that listed its gear.

It tells an item the user removed from one the journal never had.
"""

import json
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncConnection

from snipeit_sync_window import ListedRecord

from .test_maintenance_record_gear_integration import _journal, _remember
from .test_maintenance_sync_integration import (
    _joined_session_factory,
    _listed,
    _seed_import_record,
    _seed_push_record,
)
from .test_reconcile_gear_maintenance_integration import (
    _push,
    _queue_create,
    _seed_alias,
    _seed_pushed,
    gear,
)

__all__ = ["gear"]


async def _listing(
    connection: AsyncConnection, maintenance_id: int
) -> tuple[str | None, int | None]:
    """The gear item a record's row names, and the journal it says listed it."""
    reference_data = await connection.scalar(
        text("""
            SELECT reference_data FROM sync_metadata
            WHERE integration_source = 'snipeit_maintenance'
              AND external_id = :external_id
        """),
        {"external_id": f"snipeit_maint:{maintenance_id}"},
    )
    reference = json.loads(reference_data or "{}")
    return reference.get("gear_item_id"), reference.get("listed_by_journal_id")


def _queue_unchanged(
    mock_transport: Any, maintenance_id: int, asset_id: int, *, times: int = 1
) -> None:
    for _ in range(times):
        mock_transport.add_response(
            f"/maintenances/{maintenance_id}",
            json_data=_listed(maintenance_id, asset_id=asset_id),
            method="GET",
        )


@pytest.mark.asyncio
class TestTheJournalListingARecordsGearIsNoted:
    async def test_when_its_record_is_created(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        _queue_create(mock_transport, 8, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _listing(async_connection, 8) == (gear[51], journal_id)
        assert await _listing(async_connection, 9) == (gear[52], journal_id)

    async def test_by_an_edit_when_its_row_does_not_say(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        _queue_unchanged(mock_transport, 8, 51)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _listing(async_connection, 8) == (gear[51], journal_id)

    async def test_by_an_edit_after_a_merge_gave_it_to_another(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(
            async_connection, gear[51], gear[52], imported_from=8
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51], followed_journal_id=journal_id)
        await _seed_alias(async_connection, journal_id, 9, gear[52])
        await _remember(
            async_connection,
            9,
            gear[52],
            listed_by_journal_id=999999,
            followed_journal_id=journal_id,
        )
        _queue_unchanged(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 52)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _listing(async_connection, 9) == (gear[52], journal_id)

    async def test_when_snipeit_says_which_listed_item_it_is_for(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[53])
        _queue_unchanged(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 52, times=2)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _listing(async_connection, 9) == (gear[52], journal_id)

    @pytest.mark.parametrize("named", [True, False])
    async def test_by_a_sync_for_rows_that_do_not_say(
        self,
        snipeit_sync_service: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        named: bool,
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        await async_connection.execute(
            text("""
                UPDATE sync_metadata
                SET reference_data = CASE WHEN :named THEN reference_data END
                WHERE external_id = 'snipeit_maint:9'
            """),
            {"named": named},
        )

        await snipeit_sync_service.remember_record_gear(
            [ListedRecord(9, None, asset_id=52)],
            _joined_session_factory(async_connection),
        )

        assert await _listing(async_connection, 9) == (gear[52], journal_id)


@pytest.mark.asyncio
class TestGearAMergeDropsDuringThePushIsNotNoted:
    """The record would otherwise read as one of gear the user removed."""

    async def _push_as_it_is_dropped(
        self,
        service: Any,
        connection: AsyncConnection,
        journal_id: int,
        gear_item_id: str,
    ) -> None:
        client = service._api_client
        get = client.get_maintenance

        async def get_as_it_is_dropped(maintenance_id: int) -> Any:
            await connection.execute(
                text("""
                    DELETE FROM journal_gear_maintenance_items
                    WHERE journal_id = :journal_id AND gear_item_id = :gear_item_id
                """),
                {"journal_id": journal_id, "gear_item_id": gear_item_id},
            )
            return await get(maintenance_id)

        with patch.object(client, "get_maintenance", side_effect=get_as_it_is_dropped):
            await _push(service, connection, journal_id)

    async def test_for_a_record_that_names_it(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 7, gear[53])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        _queue_unchanged(mock_transport, 7, 53, times=2)
        _queue_unchanged(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 52)

        await self._push_as_it_is_dropped(
            snipeit_sync_service, async_connection, journal_id, gear[52]
        )

        assert await _listing(async_connection, 8) == (gear[51], journal_id)
        assert await _listing(async_connection, 9) == (gear[52], None)

    async def test_for_a_record_that_names_none(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[52])
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=9
        )
        _queue_unchanged(mock_transport, 9, 52)

        await self._push_as_it_is_dropped(
            snipeit_sync_service, async_connection, journal_id, gear[52]
        )

        assert await _listing(async_connection, 9) == (None, None)

    async def test_by_a_sync_that_reads_the_gear_after_any_merge(
        self,
        snipeit_sync_service: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """It holds the journals first, as a merge does while it drops gear."""
        journal_id = await _journal(async_connection, gear[52])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        statements: list[str] = []

        def record(_connection: Any, _cursor: Any, statement: str, *_: Any) -> None:
            statements.append(statement)

        event.listen(async_connection.sync_connection, "before_cursor_execute", record)
        await snipeit_sync_service.remember_record_gear(
            [ListedRecord(9, None, asset_id=52)],
            _joined_session_factory(async_connection),
        )

        writes = [s for s in statements if "UPDATE sync_metadata" in s]
        locks = [s for s in statements if "FOR SHARE" in s]
        assert len(writes) == len(locks) == 1
        assert statements.index(locks[0]) < statements.index(writes[0])


@pytest.mark.asyncio
async def test_deleting_a_record_snipeit_no_longer_has_counts_as_done(
    snipeit_sync_service: Any, mock_transport: Any
) -> None:
    """Snipe-IT answers for a missing record with HTTP 200."""
    mock_transport.add_response(
        "/maintenances/9",
        json_data={"status": "error", "messages": "Maintenance not found"},
        method="DELETE",
    )

    assert await snipeit_sync_service._api_client.delete_maintenance(9) is False
