"""A maintenance journal keeps one Snipe-IT record per gear item up to date."""

import json
from typing import Any
from unittest.mock import patch

import pytest
import pytest_asyncio
from core_shared.repositories.maintenance_record_repository import (
    MaintenanceRecordRepository,
)
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAlias,
    MergedAliasRepository,
)
from core_shared.sync_base import serialise_synced_entries
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

import maintenance_merge
import snipeit_sync_service as snipeit_sync_service_module
from snipeit_api_client import SnipeItAPIError
from snipeit_models import SnipeItMaintenance
from snipeit_rate_limiter import SnipeItRateLimitError
from snipeit_sync_service import _snipeit_record_payload
from snipeit_sync_window import ListedRecord

from .test_maintenance_record_gear_integration import (
    _journal,
    _remember,
    _remembered,
)
from .test_maintenance_sync_integration import (
    _MAINTENANCE_CALENDAR_ID,
    _claim_row,
    _joined_session_factory,
    _listed,
    _maintenance_rows,
    _patch_bodies,
    _push_rows,
    _queue_gone,
    _queue_maintenance_page,
    _queue_maintenance_push,
    _seed_import_record,
    _seed_push_record,
    _seed_synced_asset,
    _set_journal_dates,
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


def _agreed(record: dict[str, Any]) -> dict[str, list[str]]:
    """The base of a journal and this record agreeing."""
    return serialise_synced_entries(
        maintenance_merge.base_of(
            _snipeit_record_payload(SnipeItMaintenance.model_validate(record))
        )
    )


async def _noted(connection: AsyncConnection, maintenance_id: int) -> Any:
    return await connection.scalar(
        text("""
            SELECT reference_data::jsonb FROM sync_metadata
            WHERE external_id = :external_id
        """),
        {"external_id": f"snipeit_maint:{maintenance_id}"},
    )


async def _edit(
    connection: AsyncConnection, journal_id: int, *, title: str, content: str
) -> None:
    await connection.execute(
        text("UPDATE journals SET title = :title, content = :content WHERE id = :id"),
        {"id": journal_id, "title": title, "content": content},
    )


def _queue_noted(
    mock_transport: Any, maintenance_id: int, record: dict[str, Any]
) -> None:
    _queue_maintenance_push(
        mock_transport,
        maintenance_id,
        before=record,
        after={**record, "notes": "Noted"},
    )


def _queue_title_change(
    mock_transport: Any, maintenance_id: int, asset_id: int
) -> None:
    _queue_maintenance_push(
        mock_transport,
        maintenance_id,
        before=_listed(maintenance_id, title="Before", asset_id=asset_id),
        after=_listed(maintenance_id, asset_id=asset_id),
    )


def _queue_create(mock_transport: Any, *maintenance_ids: int) -> None:
    """Each create searches the asset's records, finds none, and posts."""
    for maintenance_id in maintenance_ids:
        _queue_maintenance_page(mock_transport)
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(maintenance_id), method="POST"
        )


def _created_on(mock_transport: Any) -> list[int]:
    """The asset of each record posted."""
    return [
        json.loads(request.content)["asset_id"]
        for request in mock_transport.requests
        if request.method == "POST"
    ]


async def _aliases(connection: AsyncConnection, journal_id: int) -> list[MergedAlias]:
    return await MergedAliasRepository(connection).aliases_for_journal(journal_id)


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

    async def test_an_aliass_dates_wait_while_the_link_settles_a_zone_change(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The journal's dates read a day out until the link's pull moves them."""
        journal_id = await _journal(
            async_connection, gear[51], gear[52], imported_from=8
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51], synced_zone="Australia/Sydney")
        await _seed_alias(async_connection, journal_id, 9, gear[52])
        mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        before = {
            **_listed(9, title="Before", asset_id=52),
            "start_date": {"date": "2020-01-01"},
        }
        _queue_maintenance_push(
            mock_transport,
            9,
            before=before,
            after={**before, "title": "Retire Harness"},
        )

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _patch_bodies(mock_transport) == [{"name": "Retire Harness"}]

    async def test_a_merged_record_is_compared_as_dated_before_a_zone_change(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Dates noted a day out would read as an edit once they are right."""
        journal_id = await self._settling_journal(
            mock_transport, async_connection, gear[51], gear[52]
        )
        await _seed_alias(async_connection, journal_id, 9, gear[52])
        await _remember(async_connection, 9, gear[52])
        mock_transport.add_response(
            "/maintenances/9", json_data=_listed(9, asset_id=52)
        )

        await _push(snipeit_sync_service, async_connection, journal_id)

        noted = await _noted(async_connection, 9)
        assert noted["followed_journal_id"] == journal_id
        assert noted["synced_entries"] == _agreed(_listed(9))

    async def test_a_record_created_while_a_zone_change_settles_is_dated_right(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await self._settling_journal(
            mock_transport, async_connection, gear[51], gear[52]
        )
        _queue_maintenance_page(mock_transport)
        mock_transport.add_response(
            "/maintenances",
            method="POST",
            json_data={
                "status": "success",
                "payload": {**_listed(9, asset_id=52), "asset_id": 52},
            },
        )

        await _push(snipeit_sync_service, async_connection, journal_id)

        [posted] = [
            json.loads(request.content)
            for request in mock_transport.requests
            if request.method == "POST"
        ]
        assert posted["start_date"] == "2026-09-11"
        assert posted["completion_date"] == "2026-09-11"

    async def _settling_journal(
        self, mock_transport: Any, connection: AsyncConnection, *gear_item_ids: str
    ) -> int:
        """A journal of 2026-09-11 in Sydney, imported from 8, its owner now in UTC."""
        journal_id = await _journal(connection, *gear_item_ids, imported_from=8)
        await _seed_import_record(connection, maintenance_id=8, version_hash="h")
        await _remember(connection, 8, gear_item_ids[0], synced_zone="Australia/Sydney")
        sydney_midnight = "2026-09-10T14:00:00+00:00"
        await _set_journal_dates(connection, sydney_midnight, sydney_midnight)
        mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        return journal_id

    @pytest.mark.parametrize("held_as", ["alias", "pushed"])
    async def test_what_a_pull_changes_is_not_sent_to_the_journals_other_records(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        held_as: str,
    ) -> None:
        """Nobody edited the title here, and record 9 was given its own."""
        journal_id = await self._pulled_journal(async_connection, gear, held_as)
        await self._pull_title(
            snipeit_sync_service, mock_transport, async_connection, "Renamed"
        )
        await _edit(async_connection, journal_id, title="Renamed", content="Noted")
        _queue_noted(mock_transport, 8, _listed(8, title="Renamed"))
        _queue_noted(mock_transport, 9, _listed(9, title="Its own", asset_id=52))

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _patch_bodies(mock_transport) == [{"notes": "Noted"}] * 2

    async def test_a_push_before_a_pull_is_applied_does_not_forget_the_pull(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await self._pulled_journal(async_connection, gear, "alias")
        await self._pull_title(
            snipeit_sync_service, mock_transport, async_connection, "Renamed"
        )
        own = _listed(9, title="Its own", asset_id=52)
        await _edit(
            async_connection, journal_id, title="Retire Harness", content="Noted"
        )
        _queue_noted(mock_transport, 8, _listed(8, title="Renamed"))
        _queue_noted(mock_transport, 9, own)
        await _push(snipeit_sync_service, async_connection, journal_id)

        await _edit(async_connection, journal_id, title="Renamed", content="Noted")
        for maintenance_id, held in ((8, _listed(8, title="Renamed")), (9, own)):
            mock_transport.add_response(
                f"/maintenances/{maintenance_id}", json_data={**held, "notes": "Noted"}
            )
        await _push(snipeit_sync_service, async_connection, journal_id)

        assert [body for body in _patch_bodies(mock_transport) if "name" in body] == []

    async def test_a_title_taken_back_before_it_was_applied_can_still_be_typed(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The journal never took "Renamed" from Snipe-IT, so it is an edit here."""
        journal_id = await self._pulled_journal(async_connection, gear, "alias")
        for title in ("Renamed", "Retire Harness"):
            await self._pull_title(
                snipeit_sync_service, mock_transport, async_connection, title
            )
        await _edit(async_connection, journal_id, title="Renamed", content="")
        for maintenance_id, asset_id in ((8, 51), (9, 52)):
            held = _listed(maintenance_id, asset_id=asset_id)
            _queue_maintenance_push(
                mock_transport,
                maintenance_id,
                before=held,
                after={**held, "title": "Renamed"},
            )

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _patch_bodies(mock_transport) == [{"name": "Renamed"}] * 2

    async def _pulled_journal(
        self, connection: AsyncConnection, gear: dict[int, str], held_as: str
    ) -> int:
        """A journal following record 8 and holding 9, all agreeing so far."""
        journal_id = await _journal(connection, gear[51], gear[52], imported_from=8)
        await _seed_import_record(connection, maintenance_id=8, version_hash="h")
        await _remember(connection, 8, gear[51], synced_entries=_agreed(_listed(8)))
        if held_as == "alias":
            await _seed_alias(connection, journal_id, 9, gear[52])
        else:
            await _seed_pushed(connection, journal_id, 9, gear[52])
        await _remember(
            connection,
            9,
            gear[52],
            followed_journal_id=journal_id,
            synced_entries=_agreed(_listed(9)),
        )
        return journal_id

    async def _pull_title(
        self, service: Any, transport: Any, connection: AsyncConnection, title: str
    ) -> None:
        transport.add_response("/maintenances/8", json_data=_listed(8, title=title))
        await service.sync_maintenance_batch(
            maintenance_ids=[8], session_factory=_joined_session_factory(connection)
        )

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
        journal_id = await _journal(async_connection, gear[51], gear[52], gear[53])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        rejected = {"status": "error", "messages": "The asset id is invalid."}
        mock_transport.add_response(
            "/maintenances/8", json_data=_listed(8, title="Before"), method="GET"
        )
        mock_transport.add_response(
            "/maintenances/8", json_data=rejected, method="PATCH"
        )
        _queue_maintenance_page(mock_transport)
        mock_transport.add_response("/maintenances", json_data=rejected, method="POST")
        _queue_create(mock_transport, 10)

        with pytest.raises(SnipeItAPIError):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [52, 53]
        assert set(await _push_rows(async_connection, journal_id)) == {
            "snipeit_maint:8",
            "snipeit_maint:10",
        }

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
        mock_transport.add_response(
            "/maintenances/8", json_data=_listed(8, title="Before"), method="GET"
        )
        mock_transport.add_response(
            "/maintenances/8", json_data=_write_response(8), method="PATCH"
        )
        _queue_gone(mock_transport, 8)
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [52]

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
class TestEveryItemGetsARecord:
    async def test_a_new_journal_creates_one_on_each_linked_asset(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The first item being only in this app holds back none of the others."""
        unlinked = await async_connection.scalar(
            text("""
                INSERT INTO gear_items (name, user_id) VALUES ('Tent', 'user-123')
                RETURNING CAST(id AS text)
            """)
        )
        journal_id = await _journal(async_connection, unlinked, gear[51], gear[52])
        _queue_create(mock_transport, 8, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [51, 52]
        assert await _push_rows(async_connection, journal_id) == [
            "snipeit_maint:8",
            "snipeit_maint:9",
        ]
        assert await _remembered(async_connection, 9) == gear[52]

    async def test_an_item_removed_while_another_is_posted_gets_none(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        _queue_create(mock_transport, 8, 9)
        client = snipeit_sync_service._api_client
        create = client.create_maintenance

        async def create_as_the_other_is_removed(**kwargs: Any) -> Any:
            created = await create(**kwargs)
            await async_connection.execute(
                text(
                    "DELETE FROM journal_gear_maintenance_items WHERE gear_item_id = :id"
                ),
                {"id": gear[52]},
            )
            return created

        with patch.object(
            client, "create_maintenance", side_effect=create_as_the_other_is_removed
        ):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [51]
        assert await _claim_row(async_connection, journal_id) is None

    async def test_an_item_added_to_an_import_is_recorded_as_an_alias(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """A push row on an imported journal would read as a stray copy."""
        journal_id = await _journal(
            async_connection, gear[51], gear[52], imported_from=8
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51])
        mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [52]
        assert await _push_rows(async_connection, journal_id) == []
        [alias] = await _aliases(async_connection, journal_id)
        assert alias.external_id == "snipeit_maint:9"
        assert str(alias.calendar_id) == _MAINTENANCE_CALENDAR_ID
        assert await _remembered(async_connection, 9) == gear[52]
        records = await MaintenanceRecordRepository(
            async_connection
        ).list_journal_records(
            journal_id, user_id="user-123", calendar_id=_MAINTENANCE_CALENDAR_ID
        )
        assert [(r.external_id, r.created_by_app) for r in records] == [
            ("snipeit_maint:8", False),
            ("snipeit_maint:9", True),
        ]

    @pytest.mark.parametrize("held_as", ["pushed", "alias"])
    async def test_a_record_found_in_snipeit_is_not_marked_as_created(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
        held_as: str,
    ) -> None:
        """Somebody may have entered it by hand, so a merge must not drop it."""
        imported_from = {"pushed": None, "alias": 8}[held_as]
        journal_id = await _journal(
            async_connection, gear[51], gear[52], imported_from=imported_from
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51])
        await async_connection.execute(
            text("""
                UPDATE sync_metadata SET internal_uuid = :journal_id
                WHERE external_id = 'snipeit_maint:8'
            """),
            {"journal_id": None if imported_from else str(journal_id)},
        )
        mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        _queue_maintenance_page(mock_transport, _listed(9, asset_id=52))
        mock_transport.add_response(
            "/maintenances/9", json_data=_listed(9, asset_id=52)
        )

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == []
        records = await MaintenanceRecordRepository(
            async_connection
        ).list_journal_records(
            journal_id, user_id="user-123", calendar_id=_MAINTENANCE_CALENDAR_ID
        )
        assert [
            (r.held_as, r.found_in_snipeit)
            for r in records
            if r.external_id == "snipeit_maint:9"
        ] == [(held_as, True)]

    async def test_a_record_a_merge_brings_while_the_push_waits_is_not_doubled(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        _queue_create(mock_transport, 9)
        mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        exists = snipeit_sync_service_module._journal_exists
        merged = False

        async def exists_once_merged(session: Any, *args: Any, **kwargs: Any) -> bool:
            nonlocal merged
            if kwargs.get("lock") and not merged:
                merged = True
                await _seed_pushed(async_connection, journal_id, 8, gear[51])
            found: bool = await exists(session, *args, **kwargs)
            return found

        with patch.object(
            snipeit_sync_service_module, "_journal_exists", exists_once_merged
        ):
            await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == []
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:8"]

    async def test_a_stray_copy_counts_as_no_items_record(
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
        await _seed_pushed(async_connection, journal_id, 20, gear[51])
        mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["POST /api/v1/maintenances"]
        assert _created_on(mock_transport) == [52]


@pytest.mark.asyncio
class TestRecordsOfUnknownGear:
    """Rows from before a journal could list several items do not name theirs."""

    async def test_the_asset_snipeit_shows_says_which_item_it_is_for(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        for _ in range(2):
            mock_transport.add_response(
                "/maintenances/8", json_data=_listed(8, asset_id=52)
            )
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [51]
        assert await _remembered(async_connection, 8) == gear[52]

    async def test_the_item_is_known_even_when_the_update_is_refused(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        for _ in range(2):
            mock_transport.add_response(
                "/maintenances/8",
                json_data=_listed(8, title="Before", asset_id=52),
                method="GET",
            )
        mock_transport.add_response("/maintenances/8", status_code=403, method="PATCH")
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [51]

    async def test_a_record_on_other_gear_stops_creates(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """It was for one of these items, so creating both would copy one."""
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        for _ in range(2):
            mock_transport.add_response(
                "/maintenances/8", json_data=_listed(8, asset_id=53)
            )

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == []
        assert await _remembered(async_connection, 8) is None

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
    async def test_a_replaced_item_gets_a_record_and_the_old_one_stays(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        for _ in range(2):
            mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _snipeit_writes(mock_transport) == ["POST /api/v1/maintenances"]
        assert await _remembered(async_connection, 8) == gear[51]
        assert await _remembered(async_connection, 9) == gear[52]

    async def test_a_record_moved_onto_an_item_just_added_gives_the_one_it_left_its_own(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """A record the journal created is never pulled, so its move goes unseen."""
        journal_id = await _journal(async_connection, gear[51], gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        moved = _listed(8, asset_id=52)
        for _ in range(2):
            mock_transport.add_response("/maintenances/8", json_data=moved)
        _queue_maintenance_page(mock_transport, moved)
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [51]
        assert await _remembered(async_connection, 8) == gear[52]
        assert await _remembered(async_connection, 9) == gear[51]

    async def test_a_record_renamed_as_it_was_moved_is_still_known(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[51])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        mock_transport.add_response("/maintenances/8", json_data=_listed(8))
        await _push(snipeit_sync_service, async_connection, journal_id)
        await async_connection.execute(
            text("""
                INSERT INTO journal_gear_maintenance_items
                    (journal_id, gear_item_id, position)
                VALUES (:journal_id, :gear_item_id, 1)
            """),
            {"journal_id": journal_id, "gear_item_id": gear[52]},
        )
        moved = _listed(8, title="Renamed in Snipe-IT", asset_id=52)
        for _ in range(2):
            mock_transport.add_response("/maintenances/8", json_data=moved)
        _queue_maintenance_page(mock_transport, moved)
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [51]
        assert await _remembered(async_connection, 8) == gear[52]
        assert await _remembered(async_connection, 9) == gear[51]

    async def test_a_removed_items_record_moved_elsewhere_stops_no_create(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        journal_id = await _journal(async_connection, gear[52])
        await _seed_pushed(async_connection, journal_id, 8, gear[51])
        for _ in range(2):
            mock_transport.add_response(
                "/maintenances/8", json_data=_listed(8, asset_id=53)
            )
        _queue_create(mock_transport, 9)

        await _push(snipeit_sync_service, async_connection, journal_id)

        assert _created_on(mock_transport) == [52]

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


@pytest.mark.asyncio
class TestHeldRecordsAreKeptAndSettled:
    async def test_rows_of_deleted_records_a_journal_holds_are_kept(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """They are what stops the journal's next edit creating the records again."""
        journal_id = await _journal(
            async_connection, gear[51], gear[52], imported_from=8
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _seed_alias(async_connection, journal_id, 9, gear[52])
        _queue_gone(mock_transport, 8, 9)

        deleted = await snipeit_sync_service.reconcile_deleted_maintenances(
            set(), _joined_session_factory(async_connection)
        )

        assert deleted == 0
        assert await _maintenance_rows(async_connection) == [
            "snipeit_maint:8",
            "snipeit_maint:9",
        ]

    async def test_the_row_of_a_record_created_before_an_import_was_merged_in_is_kept(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """A stray copy of the import is on the import's own item, and is not."""
        journal_id = await _journal(
            async_connection, gear[52], gear[51], imported_from=8
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51])
        await _seed_pushed(async_connection, journal_id, 9, gear[52])
        await _seed_pushed(async_connection, journal_id, 20, gear[51])
        _queue_gone(mock_transport, 9, 20)

        await snipeit_sync_service.reconcile_deleted_maintenances(
            {8}, _joined_session_factory(async_connection)
        )

        assert await _maintenance_rows(async_connection) == [
            "snipeit_maint:8",
            "snipeit_maint:9",
        ]

    async def test_a_record_on_the_item_the_import_moved_off_is_kept(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """The journal followed the import's record to 53, which its row only notes."""
        journal_id = await _journal(async_connection, gear[53], imported_from=8)
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51], pulled=gear[53])
        await _seed_pushed(async_connection, journal_id, 9, gear[51])
        _queue_gone(mock_transport, 9)

        await snipeit_sync_service.reconcile_deleted_maintenances(
            {8}, _joined_session_factory(async_connection)
        )

        assert await _maintenance_rows(async_connection) == [
            "snipeit_maint:8",
            "snipeit_maint:9",
        ]

    async def test_grouped_records_are_not_fetched_every_sync(
        self,
        snipeit_sync_service: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """Neither an alias nor a link whose item the user removed has news."""
        journal_id = await _journal(async_connection, gear[52], imported_from=8)
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        await _remember(async_connection, 8, gear[51])
        await _seed_alias(async_connection, journal_id, 9, gear[52])

        unsettled = await snipeit_sync_service.unsettled_maintenance_ids(
            [ListedRecord(8, None, asset_id=51), ListedRecord(9, None, asset_id=52)],
            _joined_session_factory(async_connection),
        )

        assert unsettled == set()

    async def test_a_deletion_event_leaves_a_record_a_live_journal_holds(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        gear: dict[int, str],
    ) -> None:
        """A late deletion event for the journal it was merged from names it."""
        journal_id = await _journal(async_connection, gear[51])
        await _seed_alias(async_connection, journal_id, 9, gear[51])

        deleted = await snipeit_sync_service.delete_maintenance_record(
            external_id="snipeit_maint:9",
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is False
        assert mock_transport.requests == []
