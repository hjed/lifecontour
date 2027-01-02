"""A maintenance journal keeps every Snipe-IT record it holds up to date."""

from typing import Any
from unittest.mock import patch

import pytest
import pytest_asyncio
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAliasRepository,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from snipeit_api_client import SnipeItAPIError
from snipeit_rate_limiter import SnipeItRateLimitError

from .test_maintenance_record_gear_integration import (
    _journal,
    _remember,
    _remembered,
)
from .test_maintenance_sync_integration import (
    _joined_session_factory,
    _listed,
    _patch_bodies,
    _queue_gone,
    _queue_maintenance_push,
    _seed_import_record,
    _seed_push_record,
    _seed_synced_asset,
    _snipeit_writes,
    _write_response,
)


@pytest_asyncio.fixture
async def gear(async_connection: AsyncConnection) -> dict[int, str]:
    """The gear item of each synced Snipe-IT asset."""
    return {
        asset_id: await _seed_synced_asset(async_connection, asset_id)
        for asset_id in (51, 52, 53)
    }


async def _push(service: Any, connection: AsyncConnection, journal_id: int) -> None:
    await service.reconcile_gear_maintenance(
        journal_id=journal_id, session_factory=_joined_session_factory(connection)
    )


async def _seed_alias(
    connection: AsyncConnection,
    journal_id: int,
    maintenance_id: int,
    gear_item_id: str,
    *,
    followed_journal_id: int | None = None,
    synced_zone: str | None = None,
) -> None:
    await _seed_import_record(
        connection, maintenance_id=maintenance_id, version_hash="h"
    )
    await _remember(
        connection,
        maintenance_id,
        gear_item_id,
        followed_journal_id=followed_journal_id or journal_id,
        synced_zone=synced_zone,
    )
    await MergedAliasRepository(connection).record_aliases(
        journal_id=journal_id,
        user_id="user-123",
        records=[
            ExternalRecord(
                integration_source="snipeit_maintenance",
                external_id=f"snipeit_maint:{maintenance_id}",
            )
        ],
    )


async def _seed_pushed(
    connection: AsyncConnection, journal_id: int, maintenance_id: int, gear_item_id: str
) -> None:
    await _seed_push_record(
        connection, journal_id=journal_id, maintenance_id=maintenance_id
    )
    await _remember(connection, maintenance_id, gear_item_id)


def _queue_title_change(
    mock_transport: Any, maintenance_id: int, asset_id: int
) -> None:
    _queue_maintenance_push(
        mock_transport,
        maintenance_id,
        before=_listed(maintenance_id, title="Before", asset_id=asset_id),
        after=_listed(maintenance_id, asset_id=asset_id),
    )


@pytest.mark.asyncio
class TestEveryRecordIsUpdated:
    async def test_an_edit_reaches_the_link_and_its_aliases(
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
        await _remember(async_connection, 8, gear[51])
        await _seed_alias(async_connection, journal_id, 9, gear[52])
        _queue_title_change(mock_transport, 8, 51)
        _queue_title_change(mock_transport, 9, 52)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == [
            "PATCH /api/v1/maintenances/8",
            "PATCH /api/v1/maintenances/9",
        ]
        assert [body["name"] for body in _patch_bodies(mock_transport)] == [
            "Retire Harness",
            "Retire Harness",
        ]

    async def test_a_journal_an_import_was_merged_into_keeps_the_record_it_created(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(
            async_connection, gear[52], gear[51], imported_from=8
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        _queue_title_change(mock_transport, 8, 51)
        _queue_title_change(mock_transport, 9, 52)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == [
            "PATCH /api/v1/maintenances/8",
            "PATCH /api/v1/maintenances/9",
        ]

    @pytest.mark.parametrize("followed_before", [None, 999999], ids=["none", "other"])
    async def test_a_record_a_merge_absorbed_keeps_its_own_details_until_an_edit(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        followed_before: int | None,
    ) -> None:
        """The merge's own event finds both records as they were."""
        journal_id = await _journal(
            async_connection, gear[51], gear[52], imported_from=8
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51])
        await _seed_alias(async_connection, journal_id, 9, gear[52])
        await _remember(
            async_connection, 9, gear[52], followed_journal_id=followed_before
        )
        absorbed = {**_listed(9, title="Replaced buckle", asset_id=52), "notes": "Own"}
        mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        mock_transport.add_response("/maintenances/9", json_data=absorbed)

        await _push(snipeit_sync_service, async_connection, journal_id)
        assert _snipeit_writes(mock_transport) == []

        await async_connection.execute(
            text("UPDATE journals SET title = 'Edited' WHERE id = :id"),
            {"id": journal_id},
        )
        _queue_maintenance_push(
            mock_transport, 8, before=_listed(8), after=_listed(8, title="Edited")
        )
        _queue_maintenance_push(
            mock_transport, 9, before=absorbed, after={**absorbed, "title": "Edited"}
        )
        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _patch_bodies(mock_transport) == [{"name": "Edited"}] * 2

    async def test_dates_reach_an_alias_last_synced_in_another_zone(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Only the linked record is pulled, so no pull would move it to this zone."""
        journal_id = await _journal(async_connection, gear[52])
        await _seed_alias(
            async_connection, journal_id, 9, gear[52], synced_zone="Asia/Tokyo"
        )
        before = {**_listed(9, asset_id=52), "start_date": {"date": "2020-01-01"}}
        _queue_maintenance_push(
            mock_transport, 9, before=before, after=_listed(9, asset_id=52)
        )

        await _push(snipeit_sync_service, async_connection, journal_id)

        [body] = _patch_bodies(mock_transport)
        assert "start_date" in body

    async def test_a_record_snipeit_will_not_show_holds_back_no_other(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        for _ in range(2):
            mock_transport.add_response(
                "/maintenances/8",
                json_data={"status": "error", "messages": "Unauthorised."},
            )
        _queue_title_change(mock_transport, 9, 52)

        with pytest.raises(SnipeItAPIError):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/9"]

    async def test_a_record_snipeit_rejects_holds_back_no_other(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The event is still retried for the one rejected."""
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        rejected = {"status": "error", "messages": "The asset id is invalid."}
        mock_transport.add_response(
            "/maintenances/8", json_data=_listed(8, title="Before"), method="GET"
        )
        mock_transport.add_response(
            "/maintenances/8", json_data=rejected, method="PATCH"
        )
        _queue_title_change(mock_transport, 9, 52)

        with pytest.raises(SnipeItAPIError):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == [
            "PATCH /api/v1/maintenances/8",
            "PATCH /api/v1/maintenances/9",
        ]

    async def test_a_record_snipeit_fails_on_holds_back_no_other(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        mock_transport.add_response("/maintenances/8", status_code=500, method="GET")
        _queue_title_change(mock_transport, 9, 52)

        with pytest.raises(SnipeItAPIError):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/9"]

    @pytest.mark.parametrize("status_code", [502, 503, 504])
    async def test_an_unreachable_snipeit_is_not_asked_about_the_other_records(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        status_code: int,
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        mock_transport.add_response("/maintenances/8", status_code=status_code)

        with pytest.raises(SnipeItAPIError):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert len(mock_transport.requests) == 1

    async def test_a_record_deleted_while_it_is_pushed_holds_back_no_other(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        mock_transport.add_response(
            "/maintenances/8", json_data=_listed(8, title="Before"), method="GET"
        )
        mock_transport.add_response(
            "/maintenances/8", json_data=_write_response(8), method="PATCH"
        )
        _queue_gone(mock_transport, 8)
        _queue_title_change(mock_transport, 9, 52)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == [
            "PATCH /api/v1/maintenances/8",
            "PATCH /api/v1/maintenances/9",
        ]

    async def test_a_retry_after_a_rate_limit_continues_where_it_stopped(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        _queue_title_change(mock_transport, 8, 51)
        # Still rate limited once the client's own retries are spent.
        for _ in range(3):
            mock_transport.add_response("/maintenances/9", status_code=429)

        with (
            patch("snipeit_api_client.asyncio.sleep"),
            pytest.raises(SnipeItRateLimitError),
        ):
            await _push(snipeit_sync_service, async_connection, journal_id)
        _queue_title_change(mock_transport, 9, 52)
        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == [
            "PATCH /api/v1/maintenances/8",
            "PATCH /api/v1/maintenances/9",
        ]

    async def test_a_record_deleted_in_snipeit_is_not_created_again(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        _queue_gone(mock_transport, 8)
        _queue_title_change(mock_transport, 9, 52)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/9"]


@pytest.mark.asyncio
class TestRecordsOfUnknownGear:
    """Rows from before a journal could list several items do not name theirs."""

    @pytest.mark.parametrize("assets", [(51,), (51, 52)], ids=["one", "several"])
    async def test_a_record_snipeit_no_longer_has_is_not_replaced(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        assets: tuple[int, ...],
    ) -> None:
        journal_id = await _journal(async_connection, *(gear[a] for a in assets))
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        _queue_gone(mock_transport, *([8] * len(assets)))

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == []


@pytest.mark.asyncio
class TestReplacedOrMovedGear:
    async def test_a_record_that_moved_with_its_journal_is_not_copied(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The journal took the record's move before its row was brought up to date."""
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51])
        for _ in range(2):
            mock_transport.add_response(
                "/maintenances/8", json_data=_listed(8, asset_id=52)
            )

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == []
        assert await _remembered(async_connection, 8) == gear[52]


@pytest.mark.asyncio
class TestNothingToPush:
    async def test_a_journal_that_is_gone(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _push(snipeit_sync_service, async_connection, 999999)

        assert mock_transport.requests == []

    async def test_a_journal_without_maintained_gear(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await async_connection.execute(
            text("DELETE FROM journal_gear_maintenance_data WHERE journal_id = :id"),
            {"id": journal_id},
        )

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert mock_transport.requests == []

    async def test_gear_whose_asset_id_is_unreadable(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await async_connection.execute(
            text("""
                UPDATE sync_metadata SET external_id = 'not-a-number'
                WHERE integration_source = 'snipeit' AND external_id = '51'
            """)
        )

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert mock_transport.requests == []
