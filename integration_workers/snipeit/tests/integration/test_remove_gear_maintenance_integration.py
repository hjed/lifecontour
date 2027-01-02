"""An item taken off a maintenance journal takes its Snipe-IT record with it."""

from contextlib import nullcontext
from typing import Any
from unittest.mock import patch

import pytest
from core_shared.repositories.maintenance_record_repository import (
    MaintenanceRecordRepository,
)
from core_shared.repositories.merged_alias_repository import MergedAliasRepository
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from snipeit_api_client import SnipeItAPIError

from .test_listed_gear_integration import _queue_unchanged
from .test_maintenance_record_gear_integration import (
    _journal,
    _remember,
    _remembered,
)
from .test_maintenance_sync_integration import (
    _MAINTENANCE_CALENDAR_ID,
    _listed,
    _maintenance_rows,
    _patch_bodies,
    _queue_gone,
    _seed_import_record,
    _snipeit_writes,
    _write_response,
)
from .test_reconcile_gear_maintenance_integration import (
    _aliases,
    _push,
    _queue_create,
    _seed_alias,
    _seed_pushed,
    gear,
)

__all__ = ["gear"]


async def _held_by(
    connection: AsyncConnection,
    journal_id: int,
    records: dict[int, str],
    *,
    link: int | None = None,
) -> None:
    """Each record of the journal, on an item the journal has listed."""
    for maintenance_id, gear_item_id in records.items():
        if maintenance_id == link:
            await _seed_import_record(
                connection, maintenance_id=maintenance_id, version_hash="h"
            )
        elif link is not None:
            await _seed_alias(connection, journal_id, maintenance_id, gear_item_id)
        else:
            await _seed_pushed(connection, journal_id, maintenance_id, gear_item_id)
        await _remember(
            connection,
            maintenance_id,
            gear_item_id,
            listed_by_journal_id=journal_id,
            followed_journal_id=journal_id,
        )


def _queue_removal(mock_transport: Any, maintenance_id: int, asset_id: int) -> None:
    """Snipe-IT is asked where the record is, then asked again before the delete."""
    _queue_unchanged(mock_transport, maintenance_id, asset_id, times=2)
    mock_transport.add_response(
        f"/maintenances/{maintenance_id}",
        json_data={"status": "success"},
        method="DELETE",
    )


async def _list_again(
    connection: AsyncConnection, journal_id: int, gear_item_id: str
) -> None:
    await connection.execute(
        text("""
            INSERT INTO journal_gear_maintenance_items
                (journal_id, gear_item_id, position)
            VALUES (:journal_id, :gear_item_id, 1)
            ON CONFLICT DO NOTHING
        """),
        {"journal_id": journal_id, "gear_item_id": gear_item_id},
    )


async def _linked_record(connection: AsyncConnection, journal_id: int) -> str | None:
    return await MaintenanceRecordRepository(connection).find_link(
        journal_id, user_id="user-123", calendar_id=_MAINTENANCE_CALENDAR_ID
    )


@pytest.mark.asyncio
class TestARemovedItemsRecordIsDeleted:
    async def test_a_record_the_journal_created(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        _queue_unchanged(mock_transport, 8, 51)
        _queue_removal(mock_transport, 9, 52)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["DELETE /api/v1/maintenances/9"]
        assert await _maintenance_rows(async_connection) == ["snipeit_maint:8"]

    async def test_an_imported_journals_alias(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]}, link=8)
        _queue_unchanged(mock_transport, 8, 51)
        _queue_removal(mock_transport, 9, 52)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["DELETE /api/v1/maintenances/9"]
        assert await _aliases(async_connection, journal_id) == []
        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:8"

    async def test_the_oldest_alias_takes_over_from_the_linked_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(
            async_connection, gear[52], gear[53], imported_from=8
        )
        await _held_by(
            async_connection,
            journal_id,
            {8: gear[51], 9: gear[52], 10: gear[53]},
            link=8,
        )
        await async_connection.execute(
            text("""
                UPDATE journal_external_event_links
                SET external_identity = 'batch', external_version = 'of-8'
                WHERE journal_id = :id
            """),
            {"id": journal_id},
        )
        _queue_unchanged(mock_transport, 9, 52, times=3)
        _queue_unchanged(mock_transport, 10, 53)
        _queue_removal(mock_transport, 8, 51)

        await _push(snipeit_sync_service, async_connection, journal_id)

        link = (
            await async_connection.execute(
                text("""
                    SELECT external_event_id, external_identity, external_version
                    FROM journal_external_event_links WHERE journal_id = :id
                """),
                {"id": journal_id},
            )
        ).one()
        assert tuple(link) == ("snipeit_maint:9", "batch", None)
        assert [
            alias.external_id for alias in await _aliases(async_connection, journal_id)
        ] == ["snipeit_maint:10"]
        assert await _maintenance_rows(async_connection) == [
            "snipeit_maint:9",
            "snipeit_maint:10",
        ]

    async def test_replacing_an_imports_only_item_links_the_new_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51]}, link=8)
        _queue_removal(mock_transport, 8, 51)
        _queue_create(mock_transport, 9)
        _queue_unchanged(mock_transport, 9, 52, times=2)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == [
            "POST /api/v1/maintenances",
            "DELETE /api/v1/maintenances/8",
        ]
        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:9"
        assert await _aliases(async_connection, journal_id) == []

    async def test_the_record_taking_over_is_given_the_journals_details(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Left with its own from before a merge, the next pull would import them."""
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]}, link=8)
        await _remember(
            async_connection,
            9,
            gear[52],
            listed_by_journal_id=journal_id,
            followed_journal_id=None,
        )
        for _ in range(3):
            mock_transport.add_response(
                "/maintenances/9",
                json_data=_listed(9, title="Before the merge", asset_id=52),
                method="GET",
            )
        _queue_unchanged(mock_transport, 9, 52)
        mock_transport.add_response(
            "/maintenances/9", json_data=_write_response(9), method="PATCH"
        )
        _queue_removal(mock_transport, 8, 51)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == [
            "DELETE /api/v1/maintenances/8",
            "PATCH /api/v1/maintenances/9",
        ]
        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:9"

    @pytest.mark.parametrize("passed_over", ["removed too", "gone from Snipe-IT"])
    async def test_an_older_record_that_cannot_take_over_is_passed_over(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        passed_over: str,
    ) -> None:
        kept = {"removed too": [gear[53]], "gone from Snipe-IT": [gear[52], gear[53]]}
        journal_id = await _journal(
            async_connection, *kept[passed_over], imported_from=8
        )
        await _held_by(
            async_connection,
            journal_id,
            {8: gear[51], 9: gear[52], 10: gear[53]},
            link=8,
        )
        _queue_removal(mock_transport, 8, 51)
        if passed_over == "removed too":
            _queue_removal(mock_transport, 9, 52)
        else:
            _queue_gone(mock_transport, 9, 9)
        _queue_unchanged(mock_transport, 10, 53, times=3)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:10"

    async def test_an_older_record_snipeit_fails_on_is_passed_over(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(
            async_connection, gear[52], gear[53], imported_from=8
        )
        await _held_by(
            async_connection,
            journal_id,
            {8: gear[51], 9: gear[52], 10: gear[53]},
            link=8,
        )
        _queue_removal(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 10, 53, times=3)
        client = snipeit_sync_service._api_client
        get = client.get_maintenance

        async def get_all_but_9(maintenance_id: int) -> Any:
            if maintenance_id == 9:
                raise SnipeItAPIError("Server Error", status_code=500)
            return await get(maintenance_id)

        with (
            patch.object(client, "get_maintenance", side_effect=get_all_but_9),
            pytest.raises(SnipeItAPIError, match="Server Error"),
        ):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:10"

    async def test_the_record_taking_over_is_sent_dates_agreed_in_another_zone(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The pull that would re-anchor them reads only the linked record."""
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]}, link=8)
        await _remember(
            async_connection,
            9,
            gear[52],
            listed_by_journal_id=journal_id,
            followed_journal_id=None,
            synced_zone="Pacific/Auckland",
        )
        for _ in range(3):
            mock_transport.add_response(
                "/maintenances/9",
                json_data={
                    **_listed(9, asset_id=52),
                    "start_date": {"date": "2020-01-01", "formatted": "2020-01-01"},
                },
                method="GET",
            )
        _queue_unchanged(mock_transport, 9, 52)
        mock_transport.add_response(
            "/maintenances/9", json_data=_write_response(9), method="PATCH"
        )
        _queue_removal(mock_transport, 8, 51)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert "start_date" in _patch_bodies(mock_transport)[-1]

    async def test_the_record_taking_over_is_not_taken_for_gear_it_is_not_on(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Left unnamed, the next pull would put its own item on the journal."""
        journal_id = await _journal(async_connection, gear[53], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]}, link=8)
        await async_connection.execute(
            text("""
                UPDATE sync_metadata SET reference_data = NULL
                WHERE external_id = 'snipeit_maint:9'
            """)
        )
        _queue_removal(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 52, times=6)
        _queue_create(mock_transport, 10)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:9"
        assert await _remembered(async_connection, 9) == gear[52]
        assert await _remembered(async_connection, 10) == gear[53]

    async def test_the_link_waits_when_no_other_record_can_be_read(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Linked unread, its own details would be imported as edits."""
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]}, link=8)
        _queue_removal(mock_transport, 8, 51)
        _queue_gone(mock_transport, 8)
        client = snipeit_sync_service._api_client
        get = client.get_maintenance

        async def get_all_but_9(maintenance_id: int) -> Any:
            if maintenance_id == 9:
                raise SnipeItAPIError("Server Error", status_code=500)
            return await get(maintenance_id)

        with (
            patch.object(client, "get_maintenance", side_effect=get_all_but_9),
            pytest.raises(SnipeItAPIError, match="Server Error"),
        ):
            await _push(snipeit_sync_service, async_connection, journal_id)
        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:8"
        _queue_gone(mock_transport, 8, 8)
        mock_transport.add_response("/maintenances/8", status_code=404, method="DELETE")
        _queue_unchanged(mock_transport, 9, 52, times=3)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:9"

    async def test_a_copy_of_the_imported_record_goes_with_it(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _held_by(
            async_connection, journal_id, {8: gear[51], 10: gear[52]}, link=8
        )
        await _seed_pushed(async_connection, journal_id, 9, gear[51])
        _queue_unchanged(mock_transport, 10, 52, times=3)
        _queue_removal(mock_transport, 8, 51)
        _queue_removal(mock_transport, 9, 51)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == [
            "DELETE /api/v1/maintenances/8",
            "DELETE /api/v1/maintenances/9",
        ]
        assert await _maintenance_rows(async_connection) == ["snipeit_maint:10"]

    async def test_a_record_a_merge_took_over_during_the_delete_is_forgotten(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], imported_from=8)
        survivor_id = await _journal(async_connection, gear[53])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]}, link=8)
        _queue_unchanged(mock_transport, 8, 51)
        _queue_removal(mock_transport, 9, 52)
        client = snipeit_sync_service._api_client
        delete = client.delete_maintenance

        async def merge_away(maintenance_id: int) -> Any:
            await MergedAliasRepository(async_connection).repoint_aliases(
                source_journal_id=journal_id, target_journal_id=survivor_id
            )
            await async_connection.execute(
                text("DELETE FROM journals WHERE id = :id"), {"id": journal_id}
            )
            return await delete(maintenance_id)

        with patch.object(client, "delete_maintenance", side_effect=merge_away):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _aliases(async_connection, survivor_id) == []

    async def test_a_delete_that_stopped_halfway_is_finished(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Snipe-IT deleted the record, and the worker stopped before noting it."""
        journal_id = await _journal(async_connection, gear[51])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        _queue_unchanged(mock_transport, 8, 51)
        _queue_gone(mock_transport, 9, 9)
        mock_transport.add_response("/maintenances/9", status_code=404, method="DELETE")

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["DELETE /api/v1/maintenances/9"]
        assert await _maintenance_rows(async_connection) == ["snipeit_maint:8"]


@pytest.mark.asyncio
class TestAnItemPutBackDuringTheRemoval:
    """The edit that puts it back sees its record still held and creates none."""

    async def _push_as_it_is_put_back(
        self,
        service: Any,
        connection: AsyncConnection,
        journal_id: int,
        gear_item_id: str,
        *,
        during: str,
    ) -> None:
        client = service._api_client
        call = getattr(client, during)

        async def put_back(maintenance_id: int) -> Any:
            answer = await call(maintenance_id)
            if maintenance_id == 9:
                await _list_again(connection, journal_id, gear_item_id)
            return answer

        with patch.object(client, during, side_effect=put_back):
            await _push(service, connection, journal_id)

    async def test_before_the_delete_it_keeps_its_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        _queue_unchanged(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 52, times=3)

        await self._push_as_it_is_put_back(
            snipeit_sync_service,
            async_connection,
            journal_id,
            gear[52],
            during="get_maintenance",
        )

        assert _snipeit_writes(mock_transport) == []
        assert len(await _maintenance_rows(async_connection)) == 2

    async def test_during_the_delete_it_gets_a_new_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        _queue_unchanged(mock_transport, 8, 51, times=2)
        _queue_removal(mock_transport, 9, 52)
        _queue_create(mock_transport, 10)

        await self._push_as_it_is_put_back(
            snipeit_sync_service,
            async_connection,
            journal_id,
            gear[52],
            during="delete_maintenance",
        )

        assert await _maintenance_rows(async_connection) == [
            "snipeit_maint:8",
            "snipeit_maint:10",
        ]

    async def test_after_a_delete_that_stopped_halfway_it_gets_a_new_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Snipe-IT deleted the record but its answer was lost."""
        journal_id = await _journal(async_connection, gear[51])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        _queue_unchanged(mock_transport, 8, 51, times=3)
        _queue_unchanged(mock_transport, 9, 52, times=2)
        _queue_gone(mock_transport, 9)
        with (
            patch.object(
                snipeit_sync_service._api_client,
                "delete_maintenance",
                side_effect=SnipeItAPIError("Timed out", status_code=500),
            ),
            pytest.raises(SnipeItAPIError, match="Timed out"),
        ):
            await _push(snipeit_sync_service, async_connection, journal_id)
        await _list_again(async_connection, journal_id, gear[52])
        _queue_gone(mock_transport, 9, 9)
        mock_transport.add_response("/maintenances/9", status_code=404, method="DELETE")
        _queue_create(mock_transport, 10)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert await _maintenance_rows(async_connection) == [
            "snipeit_maint:8",
            "snipeit_maint:10",
        ]

    async def test_after_a_delete_that_never_reached_snipeit_it_keeps_its_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """A later delete of it in Snipe-IT then stands, as any other does."""
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        await _remember(
            async_connection,
            9,
            gear[52],
            listed_by_journal_id=journal_id,
            followed_journal_id=journal_id,
            removal_started=True,
        )
        for _ in range(2):
            _queue_unchanged(mock_transport, 8, 51)
            _queue_unchanged(mock_transport, 9, 52)
        await _push(snipeit_sync_service, async_connection, journal_id)
        _queue_gone(mock_transport, 9, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == []
        assert len(await _maintenance_rows(async_connection)) == 2


@pytest.mark.asyncio
class TestARecordIsKept:
    @pytest.mark.parametrize("listed_by", [None, 999999], ids=["none", "another"])
    async def test_when_its_journal_never_listed_the_item(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        listed_by: int | None,
    ) -> None:
        """A merge took the record over and kept the other journal's gear."""
        journal_id = await _journal(async_connection, gear[51], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]}, link=8)
        await _remember(
            async_connection,
            9,
            gear[52],
            listed_by_journal_id=listed_by,
            followed_journal_id=journal_id,
        )
        _queue_unchanged(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 52, times=2)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == []
        assert len(await _aliases(async_connection, journal_id)) == 1

    async def test_when_snipeit_shows_it_on_another_asset(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        _queue_unchanged(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 53, times=3)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == []
        assert len(await _maintenance_rows(async_connection)) == 2

    async def test_when_the_gear_itself_was_deleted(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Kept, it still takes the journal's edits."""
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        await async_connection.execute(
            text("DELETE FROM gear_items WHERE id = :id"), {"id": gear[52]}
        )
        _queue_unchanged(mock_transport, 8, 51)
        for title in ("Before", "Before", "Before", "Waxed"):
            mock_transport.add_response(
                "/maintenances/9",
                json_data=_listed(9, title=title, asset_id=52),
                method="GET",
            )
        mock_transport.add_response(
            "/maintenances/9", json_data=_write_response(9), method="PATCH"
        )

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/9"]
        assert len(await _maintenance_rows(async_connection)) == 2

    @pytest.mark.parametrize(
        ("status_code", "raised"),
        [
            pytest.param(422, pytest.raises(SnipeItAPIError), id="rejected"),
            pytest.param(403, nullcontext(), id="forbidden"),
        ],
    )
    async def test_when_it_is_the_last_and_its_replacement_was_not_created(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        status_code: int,
        raised: Any,
    ) -> None:
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51]}, link=8)
        _queue_unchanged(mock_transport, 8, 51, times=3)
        mock_transport.add_response(
            "/maintenances", status_code=status_code, method="POST"
        )

        with raised:
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["POST /api/v1/maintenances"]
        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:8"

    async def test_when_snipeit_forbids_the_delete(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        _queue_unchanged(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 52, times=3)
        mock_transport.add_response("/maintenances/9", status_code=403, method="DELETE")

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert len(await _maintenance_rows(async_connection)) == 2

    async def test_when_the_imports_delete_is_forbidden_no_other_is_rewritten(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]}, link=8)
        await _remember(async_connection, 9, gear[52], listed_by_journal_id=journal_id)
        for _ in range(4):
            _queue_unchanged(mock_transport, 8, 51)
            mock_transport.add_response(
                "/maintenances/9",
                json_data=_listed(9, title="Before the merge", asset_id=52),
                method="GET",
            )
        mock_transport.add_response("/maintenances/8", status_code=403, method="DELETE")

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["DELETE /api/v1/maintenances/8"]
        assert await _linked_record(async_connection, journal_id) == "snipeit_maint:8"

    async def test_when_the_delete_is_rejected_it_still_takes_the_edits(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await _held_by(async_connection, journal_id, {8: gear[51], 9: gear[52]})
        _queue_unchanged(mock_transport, 8, 51)
        _queue_unchanged(mock_transport, 9, 52)
        for _ in range(2):
            mock_transport.add_response(
                "/maintenances/9",
                json_data=_listed(9, title="Before", asset_id=52),
                method="GET",
            )
        mock_transport.add_response(
            "/maintenances/9", json_data=_write_response(9), method="PATCH"
        )
        _queue_unchanged(mock_transport, 9, 52)
        mock_transport.add_response(
            "/maintenances/9",
            json_data={"status": "error", "messages": "Try later."},
            method="DELETE",
        )

        with pytest.raises(SnipeItAPIError, match="Try later"):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport)[-1] == "PATCH /api/v1/maintenances/9"
        assert len(await _maintenance_rows(async_connection)) == 2


@pytest.mark.asyncio
async def test_an_item_is_added_then_removed(
    snipeit_sync_service: Any,
    mock_transport: Any,
    async_connection: AsyncConnection,
    gear: dict[int, str],
) -> None:
    journal_id = await _journal(async_connection, gear[51], gear[52])
    _queue_create(mock_transport, 8, 9)
    await _push(snipeit_sync_service, async_connection, journal_id)
    await async_connection.execute(
        text("""
            DELETE FROM journal_gear_maintenance_items
            WHERE journal_id = :journal_id AND gear_item_id = :gear_item_id
        """),
        {"journal_id": journal_id, "gear_item_id": gear[52]},
    )
    _queue_removal(mock_transport, 9, 52)

    await _push(snipeit_sync_service, async_connection, journal_id)

    assert _snipeit_writes(mock_transport)[-1] == "DELETE /api/v1/maintenances/9"
