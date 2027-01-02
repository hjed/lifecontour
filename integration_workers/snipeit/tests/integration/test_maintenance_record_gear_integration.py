"""A maintenance journal's claims and Snipe-IT records, kept per gear item."""

import json
from typing import Any

import pytest
import pytest_asyncio
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAliasRepository,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from snipeit_sync_service import SnipeItSyncInProgress
from snipeit_sync_window import ListedRecord

from .test_maintenance_sync_integration import (
    _claim_row,
    _delete_journal,
    _joined_session_factory,
    _listed,
    _push_rows,
    _queue_maintenance_page,
    _queue_maintenance_push,
    _seed_claim,
    _seed_import_record,
    _seed_maintenance_journal,
    _seed_push_record,
    _seed_synced_asset,
    _snipeit_writes,
    _updated_event_journal_data,
    _write_response,
)


@pytest_asyncio.fixture
async def gear(async_connection: AsyncConnection) -> dict[int, str]:
    """The gear item of each synced Snipe-IT asset."""
    return {
        asset_id: await _seed_synced_asset(async_connection, asset_id)
        for asset_id in (51, 52, 53)
    }


async def _journal(
    connection: AsyncConnection, *gear_item_ids: str, imported_from: int | None = None
) -> int:
    """A maintenance journal listing ``gear_item_ids`` in order."""
    journal_id = await _seed_maintenance_journal(
        connection,
        gear_item_id=gear_item_ids[0],
        title="Retire Harness",
        imported_from=imported_from,
    )
    for position, gear_item_id in enumerate(gear_item_ids[1:], start=1):
        await connection.execute(
            text("""
                INSERT INTO journal_gear_maintenance_items
                    (journal_id, gear_item_id, position)
                VALUES (:journal_id, :gear_item_id, :position)
            """),
            {
                "journal_id": journal_id,
                "gear_item_id": gear_item_id,
                "position": position,
            },
        )
    return journal_id


async def _remember(
    connection: AsyncConnection,
    maintenance_id: int,
    gear_item_id: str,
    *,
    pulled: str | None = None,
    **reference: object,
) -> None:
    await connection.execute(
        text("""
            UPDATE sync_metadata SET reference_data = :reference_data
            WHERE integration_source = 'snipeit_maintenance'
              AND external_id = :external_id
        """),
        {
            "reference_data": json.dumps(
                {
                    "gear_item_id": gear_item_id,
                    "pulled_gear_item_id": pulled,
                    **reference,
                }
            ),
            "external_id": f"snipeit_maint:{maintenance_id}",
        },
    )


async def _remembered(connection: AsyncConnection, maintenance_id: int) -> str | None:
    """The gear item the record's sync row names."""
    result = await connection.execute(
        text("""
            SELECT reference_data FROM sync_metadata
            WHERE integration_source = 'snipeit_maintenance'
              AND external_id = :external_id
        """),
        {"external_id": f"snipeit_maint:{maintenance_id}"},
    )
    reference_data = result.scalar_one()
    gear_item_id: str | None = json.loads(reference_data or "{}").get("gear_item_id")
    return gear_item_id


@pytest.mark.asyncio
class TestClaimsPerAsset:
    async def test_a_push_leaves_the_claim_on_another_asset(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The failed attempt on asset 51 may have created that asset's record."""
        journal_id = await _journal(async_connection, gear[52])
        await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        _queue_maintenance_page(mock_transport)
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(8), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:8"]
        assert await _remembered(async_connection, 8) == gear[52]
        claim = await _claim_row(async_connection, journal_id)
        assert claim.sync_status == "failed"

    async def test_a_claim_in_flight_on_gear_the_journal_left_defers_the_push(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Posting now would leave the journal with a record on each asset."""
        journal_id = await _journal(async_connection, gear[52])
        await _seed_claim(async_connection, journal_id=journal_id, status="pending")

        with pytest.raises(SnipeItSyncInProgress):
            await snipeit_sync_service.reconcile_gear_maintenance(
                journal_id=journal_id,
                session_factory=_joined_session_factory(async_connection),
            )

        assert _snipeit_writes(mock_transport) == []

    async def test_a_claim_links_beside_another_items_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[52], gear[51])
        await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        await _remember(async_connection, 8, gear[52])
        mock_transport.add_response("/maintenances/9", json_data=_listed(9))

        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9],
            session_factory=_joined_session_factory(async_connection),
        )

        assert await _push_rows(async_connection, journal_id) == [
            "snipeit_maint:8",
            "snipeit_maint:9",
        ]

    async def test_deleting_a_journal_deletes_each_record_it_pushed(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        for maintenance_id in (8, 9):
            await _seed_push_record(
                async_connection, journal_id=journal_id, maintenance_id=maintenance_id
            )
            mock_transport.add_response(
                f"/maintenances/{maintenance_id}",
                json_data={"status": "success"},
                method="DELETE",
            )
        await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        await _delete_journal(async_connection, journal_id)

        deleted = await snipeit_sync_service.delete_pushed_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is True
        assert _snipeit_writes(mock_transport) == [
            "DELETE /api/v1/maintenances/8",
            "DELETE /api/v1/maintenances/9",
        ]
        assert await _push_rows(async_connection, journal_id) == []
        assert await _claim_row(async_connection, journal_id) is None


@pytest.mark.asyncio
class TestRecordsNameTheirGear:
    async def test_an_import_names_its_gear(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        mock_transport.add_response("/maintenances/9", json_data=_listed(9))

        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9],
            session_factory=_joined_session_factory(async_connection),
        )

        assert await _remembered(async_connection, 9) == gear[51]

    async def test_a_moved_record_names_the_gear_it_left(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The row keeps the old item until the journal lists the new one."""
        await _journal(async_connection, gear[51], gear[52], imported_from=9)
        await _seed_import_record(async_connection, maintenance_id=9, version_hash="h")
        await _remember(async_connection, 9, gear[51])
        mock_transport.add_response(
            "/maintenances/9", json_data=_listed(9, asset_id=53)
        )

        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9],
            session_factory=_joined_session_factory(async_connection),
        )

        journal_data = await _updated_event_journal_data(async_connection)
        maintenance = journal_data["gear_maintenance_data"]
        assert maintenance["gear_item_id"] == gear[53]
        assert maintenance["previous_gear_item_id"] == gear[51]
        assert await _remembered(async_connection, 9) == gear[51]

    async def test_a_record_moved_back_before_the_next_listing_is_followed(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The journal took the move to 53, which the row could only note as sent."""
        await _journal(async_connection, gear[53], imported_from=9)
        await _seed_import_record(async_connection, maintenance_id=9, version_hash="h")
        await _remember(async_connection, 9, gear[51], pulled=gear[53])
        mock_transport.add_response("/maintenances/9", json_data=_listed(9))

        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9],
            session_factory=_joined_session_factory(async_connection),
        )

        journal_data = await _updated_event_journal_data(async_connection)
        maintenance = journal_data["gear_maintenance_data"]
        assert maintenance["gear_item_id"] == gear[51]
        assert maintenance["previous_gear_item_id"] == gear[53]
        assert await _remembered(async_connection, 9) == gear[53]

    async def test_an_edit_still_reaches_a_journal_whose_first_item_was_deleted(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=9
        )
        await async_connection.execute(
            text("DELETE FROM gear_items WHERE id = :id"), {"id": gear[51]}
        )
        before = _listed(9, title="Before", asset_id=52)
        _queue_maintenance_push(
            mock_transport, 9, before=before, after=_listed(9, asset_id=52)
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/9"]
        assert await _remembered(async_connection, 9) == gear[52]

    async def test_a_record_on_any_listed_item_is_settled(
        self,
        snipeit_sync_service: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        await _journal(async_connection, gear[51], gear[52], imported_from=9)
        await _seed_import_record(async_connection, maintenance_id=9, version_hash="h")

        unsettled = await snipeit_sync_service.unsettled_maintenance_ids(
            [ListedRecord(9, None, asset_id=52)],
            _joined_session_factory(async_connection),
        )

        assert unsettled == set()


async def _hold_by_link(connection: AsyncConnection, gear: dict[int, str]) -> None:
    await _journal(connection, gear[51], gear[52], imported_from=9)
    await _seed_import_record(connection, maintenance_id=9, version_hash="h")


async def _hold_by_push(connection: AsyncConnection, gear: dict[int, str]) -> None:
    journal_id = await _journal(connection, gear[51], gear[52])
    await _seed_push_record(connection, journal_id=journal_id, maintenance_id=9)


async def _hold_by_alias(connection: AsyncConnection, gear: dict[int, str]) -> None:
    journal_id = await _journal(connection, gear[51], gear[52])
    await _seed_import_record(connection, maintenance_id=9, version_hash="h")
    await MergedAliasRepository(connection).record_aliases(
        journal_id=journal_id,
        user_id="user-123",
        records=[
            ExternalRecord(
                integration_source="snipeit_maintenance",
                external_id="snipeit_maint:9",
            )
        ],
    )


@pytest.mark.asyncio
class TestListingRemembersGear:
    """A sync's listing notes the gear of records whose row does not name it."""

    async def _list_on(
        self, service: Any, connection: AsyncConnection, asset_id: int
    ) -> None:
        await service.remember_record_gear(
            [ListedRecord(9, None, asset_id=asset_id), ListedRecord(10, None)],
            _joined_session_factory(connection),
        )

    @pytest.mark.parametrize("hold", [_hold_by_link, _hold_by_push, _hold_by_alias])
    async def test_gear_the_journal_lists_is_remembered(
        self,
        snipeit_sync_service: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        hold: Any,
    ) -> None:
        await hold(async_connection, gear)

        await self._list_on(snipeit_sync_service, async_connection, 52)

        assert await _remembered(async_connection, 9) == gear[52]

    async def test_gear_the_journal_does_not_list_is_not(
        self,
        snipeit_sync_service: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        await _hold_by_link(async_connection, gear)

        await self._list_on(snipeit_sync_service, async_connection, 53)

        assert await _remembered(async_connection, 9) is None

    @pytest.mark.parametrize(
        ("remembered", "expected"),
        [
            pytest.param(53, 52, id="its item left the journal"),
            pytest.param(51, 51, id="its item is still listed"),
        ],
    )
    async def test_a_remembered_item_is_replaced_only_once_unlisted(
        self,
        snipeit_sync_service: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        remembered: int,
        expected: int,
    ) -> None:
        await _hold_by_link(async_connection, gear)
        await _remember(async_connection, 9, gear[remembered])

        await self._list_on(snipeit_sync_service, async_connection, 52)

        assert await _remembered(async_connection, 9) == gear[expected]
