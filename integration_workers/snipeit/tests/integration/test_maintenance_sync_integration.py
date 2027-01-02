"""
Integration tests for Snipe-IT maintenance sync.

Verifies that maintenance records fetched from the Snipe-IT API are
correctly transformed into outbox events that, when processed, create
GEAR_MAINTENANCE journal entries in the database.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from core_shared.integration_constants import SyntheticCalendar, synthetic_calendar_id
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAliasRepository,
)
from core_shared.sync_base import serialise_synced_entries
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

import maintenance_merge
from snipeit_api_client import SnipeItAPIError
from snipeit_maintenance_transformer import SnipeItMaintenanceTransformer
from snipeit_models import SnipeItMaintenance
from snipeit_sync_service import (
    IN_FLIGHT_LOCK_SECONDS,
    SnipeItSyncInProgress,
    _snipeit_record_payload,
)
from snipeit_sync_window import ListedRecord

# ``mock_transport``, ``integration_client`` and ``snipeit_sync_service`` are
# shared fixtures defined in ``conftest.py``.


class TestMaintenanceSyncIntegration:
    """Integration tests for Snipe-IT maintenance sync pipeline."""

    @pytest.mark.asyncio
    async def test_sync_maintenance_creates_outbox_event(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Verify that syncing a maintenance record creates an outbox event.

        Steps:
        1. Create a prerequisite gear item and sync_metadata so the
           asset_id can be resolved to a gear_item_id.
        2. Mock the Snipe-IT maintenance API response.
        3. Run sync_maintenance_batch.
        4. Assert an outbox event was created with the correct data.
        5. Assert sync_metadata was created for the maintenance record.
        """
        # Step 1: Insert a gear item and its sync_metadata (prerequisite)
        gear_item_result = await async_connection.execute(
            text("""
                INSERT INTO gear_items (name, user_id)
                VALUES ('Climbing Rope 60m', 'user-123')
                RETURNING id
            """)
        )
        gear_item_row = gear_item_result.fetchone()
        assert gear_item_row is not None
        gear_item_id = str(gear_item_row.id)

        # Create sync_metadata for the asset so the maintenance transformer
        # can resolve asset_id → gear_item_id
        await async_connection.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, integration_source, external_id, internal_uuid,
                     last_synced_at, version_hash, sync_status,
                     error_message, retry_count, created_at, updated_at)
                VALUES
                    ('user-123', 'snipeit', '42', :gear_item_id,
                     now(), 'test-hash', 'success',
                     NULL, 0, now(), now())
            """),
            {"gear_item_id": gear_item_id},
        )

        # Step 2: Mock Snipe-IT maintenance API response
        maintenance_id = 101
        mock_transport.add_response(
            f"/maintenances/{maintenance_id}",
            json_data={
                "id": maintenance_id,
                "asset": {"id": 42, "name": "Climbing Rope 60m"},
                "title": "Annual Rope Inspection",
                "asset_maintenance_type": "Maintenance",
                "start_date": {"date": "2024-06-01", "formatted": "Jun 01, 2024"},
                "completion_date": {
                    "date": "2024-06-02",
                    "formatted": "Jun 02, 2024",
                },
                "notes": "Inspected rope for damage. All good.",
            },
        )

        # Step 3: Run sync — use a session factory that creates a fresh
        # session joined to the test connection's existing transaction.
        @asynccontextmanager
        async def mock_session_factory() -> Any:
            async with AsyncSession(
                async_connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[maintenance_id],
            session_factory=mock_session_factory,
        )

        assert result["synced"] == 1
        assert result["skipped"] == 0
        assert result["failed"] == 0

        # Step 4: Verify outbox event was created
        outbox_result = await async_connection.execute(
            text("""
                SELECT event_type, event_data
                FROM outbox_events
                WHERE event_type LIKE 'journal_event.%'
                ORDER BY created_at DESC
                LIMIT 1
            """)
        )
        outbox_row = outbox_result.fetchone()
        assert outbox_row is not None
        assert outbox_row.event_type == "journal_event.created"

        event_data = outbox_row.event_data
        if isinstance(event_data, str):
            event_data = json.loads(event_data)
        assert event_data["integration_source"] == "snipeit_maintenance"
        assert event_data["external_event_id"] == f"snipeit_maint:{maintenance_id}"

        journal_data = event_data["journal_data"]
        assert journal_data["title"] == "Annual Rope Inspection"
        assert "Inspected rope for damage" in journal_data["content"]
        assert journal_data["user_id"] == "user-123"

        # Check gear_maintenance_data
        maintenance_data = journal_data["gear_maintenance_data"]
        assert maintenance_data["gear_item_id"] == gear_item_id
        assert maintenance_data["maintenance_type"] == "routine maintenance"

        # Check journal_types
        assert "GEAR_MAINTENANCE" in journal_data["journal_types"]

        # Step 5: Verify sync_metadata for maintenance
        meta_result = await async_connection.execute(
            text("""
                SELECT user_id, version_hash, sync_status
                FROM sync_metadata
                WHERE integration_source = 'snipeit_maintenance'
                  AND external_id = :external_id
            """),
            {"external_id": f"snipeit_maint:{maintenance_id}"},
        )
        meta_row = meta_result.fetchone()
        assert meta_row is not None
        assert meta_row.user_id == "user-123"
        assert meta_row.sync_status == "success"
        assert meta_row.version_hash is not None

    @pytest.mark.asyncio
    async def test_sync_maintenance_dedup_skips_unchanged(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Verify idempotency: syncing the same maintenance twice is skipped."""
        # Insert prerequisite gear item and sync_metadata
        gear_item_result = await async_connection.execute(
            text("""
                INSERT INTO gear_items (name, user_id)
                VALUES ('Harness', 'user-123')
                RETURNING id
            """)
        )
        gear_item_row = gear_item_result.fetchone()
        assert gear_item_row is not None
        gear_item_id = str(gear_item_row.id)

        await async_connection.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, integration_source, external_id, internal_uuid,
                     last_synced_at, version_hash, sync_status,
                     error_message, retry_count, created_at, updated_at)
                VALUES
                    ('user-123', 'snipeit', '50', :gear_item_id,
                     now(), 'test-hash', 'success',
                     NULL, 0, now(), now())
            """),
            {"gear_item_id": gear_item_id},
        )

        maintenance_data = {
            "id": 200,
            "asset": {"id": 50, "name": "Harness"},
            "title": "Harness Check",
            "asset_maintenance_type": "PAT Test",
            "start_date": {"date": "2024-07-01", "formatted": "Jul 01, 2024"},
        }

        @asynccontextmanager
        async def mock_session_factory() -> Any:
            async with AsyncSession(
                async_connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        # First sync
        mock_transport.add_response("/maintenances/200", json_data=maintenance_data)

        result1 = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[200],
            session_factory=mock_session_factory,
        )
        assert result1["synced"] == 1

        # Second sync with same data — should be skipped
        mock_transport.add_response("/maintenances/200", json_data=maintenance_data)

        result2 = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[200],
            session_factory=mock_session_factory,
        )
        assert result2["skipped"] == 1
        assert result2["synced"] == 0

    @pytest.mark.asyncio
    async def test_sync_maintenance_skips_unsynced_asset(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Verify maintenance is skipped when the asset has not been synced yet."""
        # No gear item or sync_metadata exists for asset_id=999

        mock_transport.add_response(
            "/maintenances/300",
            json_data={
                "id": 300,
                "asset": {"id": 999, "name": "Unknown Asset"},
                "title": "Unknown Asset Maintenance",
                "asset_maintenance_type": "Repair",
            },
        )

        @asynccontextmanager
        async def mock_session_factory() -> Any:
            async with AsyncSession(
                async_connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[300],
            session_factory=mock_session_factory,
        )

        assert result["skipped"] == 1
        assert result["synced"] == 0

    @pytest.mark.asyncio
    async def test_sync_maintenance_skips_when_no_asset_id(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Verify maintenance is skipped when API response has no asset_id or asset object."""
        mock_transport.add_response(
            "/maintenances/400",
            json_data={
                "id": 400,
                "title": "Orphan Maintenance",
                "asset_maintenance_type": "Repair",
            },
        )

        @asynccontextmanager
        async def mock_session_factory() -> Any:
            async with AsyncSession(
                async_connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[400],
            session_factory=mock_session_factory,
        )

        assert result["skipped"] == 1
        assert result["synced"] == 0


class TestOutboundMaintenanceSyncIntegration:
    """Integration tests for outbound maintenance sync (app → Snipe-IT)."""

    @pytest.mark.asyncio
    async def test_reconcile_gear_maintenance_posts_to_snipeit(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Verify reconcile_gear_maintenance POSTs a new maintenance record to Snipe-IT.

        Steps:
        1. Create prerequisite gear item, journal, maintenance data, and
           asset sync_metadata.
        2. Mock the Snipe-IT POST /maintenances API response.
        3. Run reconcile_gear_maintenance.
        4. Assert POST was made (mock consumed).
        5. Assert sync_metadata was created for the maintenance record.
        """
        # Step 1: Insert gear item
        gear_item_result = await async_connection.execute(
            text("""
                INSERT INTO gear_items (name, user_id)
                VALUES ('Test Rope', 'user-123')
                RETURNING id
            """)
        )
        gear_item_row = gear_item_result.fetchone()
        assert gear_item_row is not None
        gear_item_id = str(gear_item_row.id)

        # Insert asset sync_metadata (gear_item → Snipe-IT asset 42)
        await async_connection.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, integration_source, external_id, internal_uuid,
                     last_synced_at, version_hash, sync_status,
                     error_message, retry_count, created_at, updated_at)
                VALUES
                    ('user-123', 'snipeit', '42', :gear_item_id,
                     now(), 'test-hash', 'success',
                     NULL, 0, now(), now())
            """),
            {"gear_item_id": gear_item_id},
        )

        # Insert journal
        journal_result = await async_connection.execute(
            text("""
                INSERT INTO journals (title, content, user_id,
                    event_date_range_start, event_date_range_end)
                VALUES ('Rope Inspection', 'All ropes checked', 'user-123',
                    '2024-06-01', '2024-06-02')
                RETURNING id
            """)
        )
        journal_row = journal_result.fetchone()
        assert journal_row is not None
        journal_id = journal_row.id

        # Insert journal_gear_maintenance_data
        await async_connection.execute(
            text("""
                WITH entry AS (
                    INSERT INTO journal_gear_maintenance_data
                        (journal_id, gear_item_id, maintenance_type)
                    VALUES (:journal_id, :gear_item_id, 'routine inspection')
                    RETURNING journal_id, gear_item_id
                )
                INSERT INTO journal_gear_maintenance_items (journal_id, gear_item_id)
                SELECT journal_id, gear_item_id FROM entry
            """),
            {"journal_id": journal_id, "gear_item_id": gear_item_id},
        )

        # Step 2: Mock Snipe-IT POST response
        mock_transport.add_response(
            "/maintenances",
            method="POST",
            json_data={
                "status": "success",
                "messages": "Asset Maintenance created successfully.",
                "payload": {
                    "id": 501,
                    "asset_id": 42,
                    "title": "Rope Inspection",
                    "asset_maintenance_type": "PAT Test",
                    "start_date": {"date": "2024-06-01"},
                    "completion_date": {"date": "2024-06-02"},
                    "notes": "All ropes checked",
                },
            },
        )

        # Step 3: Build session factory joined to test transaction
        @asynccontextmanager
        async def mock_session_factory() -> Any:
            async with AsyncSession(
                async_connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=mock_session_factory,
        )

        # Step 4: All mock responses consumed (POST was made)
        assert len(mock_transport.responses) == 0

        # Step 5: Verify sync_metadata was created
        meta_result = await async_connection.execute(
            text("""
                SELECT user_id, internal_uuid, sync_status, reference_data
                FROM sync_metadata
                WHERE integration_source = 'snipeit_maintenance'
                  AND external_id = 'snipeit_maint:501'
            """)
        )
        meta_row = meta_result.fetchone()
        assert meta_row is not None
        assert meta_row.user_id == "user-123"
        assert meta_row.internal_uuid == str(journal_id)
        assert meta_row.sync_status == "success"
        # The record holds what was posted: the base a later push merges against.
        posted = json.loads(
            next(r for r in mock_transport.requests if r.method == "POST").content
        )
        assert json.loads(meta_row.reference_data)[
            "synced_entries"
        ] == serialise_synced_entries(maintenance_merge.base_of(posted))

    @pytest.mark.asyncio
    async def test_reconcile_gear_maintenance_patches_snipeit(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Verify reconcile_gear_maintenance PATCHes an existing Snipe-IT maintenance record.

        Steps:
        1. Create gear item, journal, maintenance data, asset + maintenance
           sync_metadata.
        2. Mock the Snipe-IT PATCH /maintenances/501 response.
        3. Run reconcile_gear_maintenance.
        4. Assert PATCH was made (mock consumed).
        """
        # Step 1: Insert gear item
        gear_item_result = await async_connection.execute(
            text("""
                INSERT INTO gear_items (name, user_id)
                VALUES ('Test Harness', 'user-123')
                RETURNING id
            """)
        )
        gear_item_row = gear_item_result.fetchone()
        assert gear_item_row is not None
        gear_item_id = str(gear_item_row.id)

        # Asset sync_metadata
        await async_connection.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, integration_source, external_id, internal_uuid,
                     last_synced_at, version_hash, sync_status,
                     error_message, retry_count, created_at, updated_at)
                VALUES
                    ('user-123', 'snipeit', '55', :gear_item_id,
                     now(), 'test-hash', 'success',
                     NULL, 0, now(), now())
            """),
            {"gear_item_id": gear_item_id},
        )

        # Insert journal
        journal_result = await async_connection.execute(
            text("""
                INSERT INTO journals (title, content, user_id,
                    event_date_range_start, event_date_range_end)
                VALUES ('Updated Harness Check', 'Updated notes', 'user-123',
                    '2024-07-01', '2024-07-03')
                RETURNING id
            """)
        )
        journal_row = journal_result.fetchone()
        assert journal_row is not None
        journal_id = journal_row.id

        # Journal gear maintenance data
        await async_connection.execute(
            text("""
                WITH entry AS (
                    INSERT INTO journal_gear_maintenance_data
                        (journal_id, gear_item_id, maintenance_type)
                    VALUES (:journal_id, :gear_item_id, 'repairing gear')
                    RETURNING journal_id, gear_item_id
                )
                INSERT INTO journal_gear_maintenance_items (journal_id, gear_item_id)
                SELECT journal_id, gear_item_id FROM entry
            """),
            {"journal_id": journal_id, "gear_item_id": gear_item_id},
        )

        # Maintenance sync_metadata (journal → snipeit_maint:501)
        await async_connection.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, integration_source, external_id, internal_uuid,
                     last_synced_at, version_hash, sync_status,
                     error_message, retry_count, created_at, updated_at)
                VALUES
                    ('user-123', 'snipeit_maintenance', 'snipeit_maint:501', :journal_id,
                     now(), '', 'success',
                     NULL, 0, now(), now())
            """),
            {"journal_id": str(journal_id)},
        )

        # Step 2: Mock the record before the edit, the PATCH, and the record after
        after = {
            "id": 501,
            "asset_id": 55,
            "title": "Updated Harness Check",
            "asset_maintenance_type": "Repair",
            "start_date": {"date": "2024-07-01"},
            "completion_date": {"date": "2024-07-03"},
            "notes": "Updated notes",
        }
        _queue_maintenance_push(
            mock_transport,
            501,
            before={**after, "title": "Harness Check", "notes": "Old notes"},
            after=after,
        )

        # Step 3
        @asynccontextmanager
        async def mock_session_factory() -> Any:
            async with AsyncSession(
                async_connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=mock_session_factory,
        )

        # Step 4: Only the fields the journal changed were sent
        assert len(mock_transport.responses) == 0
        assert _patch_bodies(mock_transport) == [
            {"name": "Updated Harness Check", "notes": "Updated notes"}
        ]


def _queue_maintenance_push(
    mock_transport: Any,
    maintenance_id: int,
    *,
    before: dict[str, Any],
    after: dict[str, Any],
) -> None:
    """Snipe-IT's answers to an update push: the record, the PATCH, the record again."""
    path = f"/maintenances/{maintenance_id}"
    mock_transport.add_response(path, json_data=before, method="GET")
    # A write's payload names the asset flat, where a GET nests it.
    written = {"asset_id": after.get("asset_id") or after["asset"]["id"], **after}
    mock_transport.add_response(
        path, json_data={"status": "success", "payload": written}, method="PATCH"
    )
    mock_transport.add_response(path, json_data=after, method="GET")


# The synthetic calendar the syncing user's maintenance journals are imported into.
_MAINTENANCE_CALENDAR_ID = synthetic_calendar_id(
    SyntheticCalendar.SNIPEIT_MAINTENANCE, "user-123"
)

# Maintenance 17 as production Snipe-IT returns it: text HTML-escaped on output.
_SNIPEIT_MAINTENANCE_17: dict[str, Any] = {
    "id": 17,
    "asset": {"id": 51, "name": "Canyoneroo 50m"},
    "title": "Split Canyoneroo 50 -&gt; 34 + 15",
    "asset_maintenance_type": "Configuration Change",
    "start_date": {"date": "2026-09-11", "formatted": "2026-09-11"},
    "completion_date": {"date": "2026-09-11", "formatted": "2026-09-11"},
    "notes": None,
}


def _joined_session_factory(async_connection: AsyncConnection) -> Any:
    """Sessions that join the test transaction through a savepoint."""

    @asynccontextmanager
    async def session_factory() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(
            async_connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        ) as session:
            yield session

    return session_factory


async def _seed_synced_asset(async_connection: AsyncConnection, asset_id: int) -> str:
    """A gear item already imported from Snipe-IT asset ``asset_id``."""
    result = await async_connection.execute(
        text("""
            INSERT INTO gear_items (name, user_id)
            VALUES ('Canyoneroo 50m', 'user-123')
            RETURNING id
        """)
    )
    gear_item_id = str(result.scalar_one())
    await async_connection.execute(
        text("""
            INSERT INTO sync_metadata
                (user_id, integration_source, external_id, internal_uuid, last_synced_at,
                 version_hash, sync_status, retry_count, created_at, updated_at)
            VALUES
                ('user-123', 'snipeit', :external_id, :gear_item_id, now(),
                 'asset-hash', 'success', 0, now(), now())
        """),
        {"external_id": str(asset_id), "gear_item_id": gear_item_id},
    )
    return gear_item_id


async def _seed_maintenance_journal(
    async_connection: AsyncConnection,
    *,
    gear_item_id: str,
    title: str,
    imported_from: int | None = None,
    maintenance_type: str = "routine maintenance",
    retirement_reason: str | None = None,
) -> int:
    """A GEAR_MAINTENANCE journal, written as the backend's outbox processor does.

    With ``imported_from`` the journal is the import of that Snipe-IT maintenance:
    it sits on the synthetic maintenance calendar and carries the external event
    link the processor creates. Without it the journal was entered by the user.
    """
    result = await async_connection.execute(
        text("""
            INSERT INTO journals (title, content, user_id,
                event_date_range_start, event_date_range_end)
            VALUES (:title, '', 'user-123', '2026-09-11', '2026-09-11')
            RETURNING id
        """),
        {"title": title},
    )
    journal_id = int(result.scalar_one())
    await async_connection.execute(
        text("""
            WITH entry AS (
                INSERT INTO journal_gear_maintenance_data
                    (journal_id, gear_item_id, maintenance_type, retirement_reason)
                VALUES (:journal_id, :gear_item_id, :maintenance_type,
                        :retirement_reason)
                RETURNING journal_id, gear_item_id
            )
            INSERT INTO journal_gear_maintenance_items (journal_id, gear_item_id)
            SELECT journal_id, gear_item_id FROM entry
        """),
        {
            "journal_id": journal_id,
            "gear_item_id": gear_item_id,
            "maintenance_type": maintenance_type,
            "retirement_reason": retirement_reason,
        },
    )
    if imported_from is not None:
        await async_connection.execute(
            text("""
                INSERT INTO calendars (id, user_id, name, color, integration_source)
                VALUES (:calendar_id, 'user-123', 'Snipe-IT Maintenance',
                        '#808080', 'snipeit_maintenance')
                ON CONFLICT (id) DO NOTHING
            """),
            {"calendar_id": _MAINTENANCE_CALENDAR_ID},
        )
        await async_connection.execute(
            text("""
                INSERT INTO journal_external_event_links
                    (journal_id, calendar_id, external_event_id,
                     sync_capability, sync_status)
                VALUES (:journal_id, :calendar_id, :external_event_id,
                        'bidirectional', 'synced')
            """),
            {
                "journal_id": journal_id,
                "calendar_id": _MAINTENANCE_CALENDAR_ID,
                "external_event_id": f"snipeit_maint:{imported_from}",
            },
        )
    return journal_id


async def _seed_push_record(
    async_connection: AsyncConnection, *, journal_id: int, maintenance_id: int
) -> None:
    """The sync row a push writes after creating a Snipe-IT maintenance."""
    await async_connection.execute(
        text("""
            INSERT INTO sync_metadata
                (user_id, internal_uuid, integration_source, external_id, last_synced_at,
                 version_hash, sync_status, retry_count, created_at, updated_at)
            VALUES
                ('user-123', :journal_id, 'snipeit_maintenance', :external_id, now(),
                 'payload-hash', 'success', 0, now(), now())
        """),
        {
            "journal_id": str(journal_id),
            "external_id": f"snipeit_maint:{maintenance_id}",
        },
    )


def _snipeit_writes(mock_transport: Any) -> list[str]:
    """Every request that would have changed Snipe-IT, as ``METHOD path``."""
    return [
        f"{request.method} {request.url.path}"
        for request in mock_transport.requests
        if request.method != "GET"
    ]


def _write_response(maintenance_id: int) -> dict[str, Any]:
    """A successful POST/PATCH response, queued so a stray write cannot error out."""
    return {
        "status": "success",
        "payload": {"id": maintenance_id, "asset_id": 51, "title": "echo"},
    }


class TestMaintenanceEchoPrevention:
    """An inbound maintenance must never come back to Snipe-IT as a new record."""

    @pytest.mark.asyncio
    async def test_imported_maintenance_journal_is_not_pushed_back(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        session_factory = _joined_session_factory(async_connection)
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        mock_transport.add_response(
            "/maintenances/17", json_data=_SNIPEIT_MAINTENANCE_17
        )

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17], session_factory=session_factory
        )
        assert result == {"synced": 1, "skipped": 0, "failed": 0}

        event_row = (
            await async_connection.execute(
                text("""
                    SELECT event_data FROM outbox_events
                    WHERE event_type = 'journal_event.created'
                """)
            )
        ).one()
        event_data = event_row.event_data
        if isinstance(event_data, str):
            event_data = json.loads(event_data)
        imported_title = event_data["journal_data"]["title"]
        # Decoded once on the way in, so a write-back could not double-escape it.
        assert imported_title == "Split Canyoneroo 50 -> 34 + 15"

        # The backend turns the event into this journal and publishes JournalCreated.
        journal_id = await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title=imported_title,
            imported_from=17,
            maintenance_type="configuration change",
        )
        mock_transport.add_response(
            "/maintenances/17", json_data=_SNIPEIT_MAINTENANCE_17
        )
        mock_transport.add_response("/maintenances", json_data=_write_response(20))

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )

        assert _snipeit_writes(mock_transport) == []
        pushed = await async_connection.execute(
            text("""
                SELECT external_id FROM sync_metadata
                WHERE integration_source = 'snipeit_maintenance'
                  AND internal_uuid = :journal_id
            """),
            {"journal_id": str(journal_id)},
        )
        assert pushed.fetchall() == []

    @pytest.mark.asyncio
    async def test_echoed_import_update_patches_the_original_not_the_echo(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """An import already echoed carries the echo's push row; its edits go to the
        record it was imported from."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15",
            imported_from=17,
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=20
        )
        # The journal's kind differs from the record's, so the push has a field to send.
        _queue_maintenance_push(
            mock_transport,
            17,
            before=_SNIPEIT_MAINTENANCE_17,
            after={**_SNIPEIT_MAINTENANCE_17, "asset_maintenance_type": "Maintenance"},
        )
        mock_transport.add_response("/maintenances/20", json_data=_write_response(20))

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/17"]

    @pytest.mark.asyncio
    async def test_inbound_sync_skips_maintenance_pushed_from_journal(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """A record we created from a user's journal is that journal, not a new import."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        mock_transport.add_response(
            "/maintenances/8",
            json_data={**_SNIPEIT_MAINTENANCE_17, "id": 8, "title": "Retire Harness"},
        )

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[8],
            session_factory=_joined_session_factory(async_connection),
        )

        assert result == {"synced": 0, "skipped": 1, "failed": 0}
        events = await async_connection.execute(
            text("SELECT 1 FROM outbox_events WHERE event_type LIKE 'journal_event.%'")
        )
        assert events.fetchall() == []

    @pytest.mark.asyncio
    async def test_resync_after_import_makes_no_snipeit_writes(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        session_factory = _joined_session_factory(async_connection)
        gear_item_id = await _seed_synced_asset(async_connection, 51)

        mock_transport.add_response(
            "/maintenances/17", json_data=_SNIPEIT_MAINTENANCE_17
        )
        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17], session_factory=session_factory
        )
        journal_id = await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15",
            imported_from=17,
            maintenance_type="configuration change",
        )
        # Responses match by URL substring, so the push's and the re-sync's GETs are
        # queued ahead of the write response a regressed push would consume.
        for _ in range(2):
            mock_transport.add_response(
                "/maintenances/17", json_data=_SNIPEIT_MAINTENANCE_17
            )
        mock_transport.add_response("/maintenances", json_data=_write_response(20))
        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )

        second = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17], session_factory=session_factory
        )

        assert second == {"synced": 0, "skipped": 1, "failed": 0}
        assert _snipeit_writes(mock_transport) == []


async def _seed_import_record(
    async_connection: AsyncConnection,
    *,
    maintenance_id: int,
    version_hash: str,
    age_seconds: int = 0,
) -> None:
    """The sync row an import writes: the record's hash and no journal id.

    ``last_synced_at`` is when the import's outbox event was enqueued, so
    ``age_seconds`` ages that event: how long the row has gone without the
    journal link the backend answers it with.
    """
    await async_connection.execute(
        text("""
            INSERT INTO sync_metadata
                (user_id, integration_source, external_id, last_synced_at,
                 version_hash, sync_status, retry_count, created_at, updated_at)
            VALUES
                ('user-123', 'snipeit_maintenance', :external_id,
                 now() - CAST(:age_seconds AS integer) * interval '1 second',
                 :version_hash, 'success', 0, now(), now())
        """),
        {
            "external_id": f"snipeit_maint:{maintenance_id}",
            "version_hash": version_hash,
            "age_seconds": age_seconds,
        },
    )


async def _updated_event_maintenance_type(async_connection: AsyncConnection) -> str:
    """The maintenance type the one ``journal_event.updated`` would apply."""
    journal_data = await _updated_event_journal_data(async_connection)
    return str(journal_data["gear_maintenance_data"]["maintenance_type"])


class TestInboundMaintenanceTypeIsLossless:
    """A re-import neither collapses a Snipe-IT kind nor loses an app-only type."""

    @pytest.mark.asyncio
    async def test_resync_keeps_retiring_gear_that_snipeit_records_as_maintenance(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        session_factory = _joined_session_factory(async_connection)
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        record = {**_SNIPEIT_MAINTENANCE_17, "asset_maintenance_type": "Maintenance"}
        mock_transport.add_response("/maintenances/17", json_data=record)
        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17], session_factory=session_factory
        )
        # The user retired the item on the imported journal; the push that
        # followed could only tell Snipe-IT "Maintenance".
        await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15",
            imported_from=17,
            maintenance_type="retiring gear",
            retirement_reason="Core shot",
        )
        mock_transport.add_response(
            "/maintenances/17", json_data={**record, "notes": "Retired after the trip"}
        )

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17], session_factory=session_factory
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        assert (
            await _updated_event_maintenance_type(async_connection) == "retiring gear"
        )

    @pytest.mark.asyncio
    async def test_resync_corrects_a_type_an_earlier_mapping_collapsed(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """An import synced before types were lossless is re-synced even though
        the record itself has not changed since."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        record = {**_SNIPEIT_MAINTENANCE_17, "asset_maintenance_type": "Upgrade"}
        await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15",
            imported_from=17,
            maintenance_type="routine maintenance",
        )
        legacy_hash = hashlib.sha256(
            SnipeItMaintenance.model_validate(record).model_dump_json().encode()
        ).hexdigest()
        await _seed_import_record(
            async_connection, maintenance_id=17, version_hash=legacy_hash
        )
        mock_transport.add_response("/maintenances/17", json_data=record)

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17],
            session_factory=_joined_session_factory(async_connection),
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        assert (
            await _updated_event_maintenance_type(async_connection) == "upgrading gear"
        )


def _patch_bodies(mock_transport: Any) -> list[dict[str, Any]]:
    """The JSON body of every PATCH sent to Snipe-IT, in order."""
    return [
        json.loads(request.content)
        for request in mock_transport.requests
        if request.method == "PATCH"
    ]


async def _imported_event_dates(
    async_connection: AsyncConnection,
) -> tuple[datetime, datetime]:
    """The date range the one ``journal_event.created`` imports a record with."""
    row = (
        await async_connection.execute(
            text("""
                SELECT event_data FROM outbox_events
                WHERE event_type = 'journal_event.created'
            """)
        )
    ).one()
    event_data = row.event_data
    if isinstance(event_data, str):
        event_data = json.loads(event_data)
    journal_data = event_data["journal_data"]
    return (
        datetime.fromisoformat(journal_data["event_date_range_start"]),
        datetime.fromisoformat(journal_data["event_date_range_end"]),
    )


def _queue_checked_title_push(mock_transport: Any) -> None:
    """Snipe-IT's answers to pushing maintenance 17's journal, retitled ``(checked)``."""
    _queue_maintenance_push(
        mock_transport,
        17,
        before=_SNIPEIT_MAINTENANCE_17,
        after={
            **_SNIPEIT_MAINTENANCE_17,
            "title": "Split Canyoneroo 50 -> 34 + 15 (checked)",
        },
    )


class TestImportedMaintenanceEditsArePushed:
    """A user's edit to an imported maintenance journal updates the record it
    was imported from."""

    @pytest.mark.asyncio
    async def test_edit_patches_the_imported_record_with_its_own_kind(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15 (checked)",
            imported_from=17,
            maintenance_type="configuration change",
        )
        _queue_checked_title_push(mock_transport)

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/17"]
        # Only the edited title is sent: the record keeps its own kind and dates.
        assert _patch_bodies(mock_transport) == [
            {"name": "Split Canyoneroo 50 -> 34 + 15 (checked)"}
        ]
        pushed = await async_connection.execute(
            text("""
                SELECT 1 FROM sync_metadata
                WHERE integration_source = 'snipeit_maintenance'
                  AND internal_uuid = :journal_id
            """),
            {"journal_id": str(journal_id)},
        )
        assert pushed.fetchall() == []

    @pytest.mark.asyncio
    async def test_imported_dates_round_trip_for_a_user_west_of_utc(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Pushing an edit must not move an untouched date a day earlier."""
        session_factory = _joined_session_factory(async_connection)
        await async_connection.execute(
            text("""
                INSERT INTO user_settings (user_id, timezone)
                VALUES ('user-123', 'America/Los_Angeles')
            """)
        )
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        mock_transport.add_response(
            "/maintenances/17", json_data=_SNIPEIT_MAINTENANCE_17
        )
        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17], session_factory=session_factory
        )
        # The backend turns the import into this journal, with the event's dates.
        journal_id = await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15 (checked)",
            imported_from=17,
            maintenance_type="configuration change",
        )
        start, end = await _imported_event_dates(async_connection)
        await async_connection.execute(
            text("""
                UPDATE journals
                SET event_date_range_start = :start,
                    event_date_range_end = :end
                WHERE id = :journal_id
            """),
            {"start": start, "end": end, "journal_id": journal_id},
        )
        _queue_checked_title_push(mock_transport)

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )

        # The dates read back as the record's own, so only the title is sent.
        assert _patch_bodies(mock_transport) == [
            {"name": "Split Canyoneroo 50 -> 34 + 15 (checked)"}
        ]


# The claim ``_seed_maintenance_journal``'s journal titled "Retire Harness" makes
# on asset 51.
_RETIRE_HARNESS_CLAIM = {
    "asset_id": 51,
    "title": "Retire Harness",
    "start_date": "2026-09-11",
}


async def _seed_claim(
    async_connection: AsyncConnection,
    *,
    journal_id: int,
    status: str,
    age_seconds: int = 0,
) -> None:
    """A claim an earlier push of ``journal_id`` left, last touched ``age_seconds`` ago.

    Keyed by the journal alone, as claims were before a journal listed many items.
    """
    await async_connection.execute(
        text("""
            INSERT INTO sync_metadata
                (user_id, internal_uuid, integration_source, external_id, last_synced_at,
                 version_hash, sync_status, retry_count, reference_data,
                 created_at, updated_at)
            VALUES
                ('user-123', :journal_id, 'snipeit_maintenance_claim', :journal_id, now(),
                 'PENDING', :status, 0, :reference_data, now(),
                 now() - CAST(:age_seconds AS integer) * interval '1 second')
        """),
        {
            "journal_id": str(journal_id),
            "status": status,
            "age_seconds": age_seconds,
            "reference_data": json.dumps(_RETIRE_HARNESS_CLAIM),
        },
    )


async def _claim_row(async_connection: AsyncConnection, journal_id: int) -> Any:
    """The journal's maintenance claim, or ``None``."""
    result = await async_connection.execute(
        text("""
            SELECT user_id, sync_status, reference_data
            FROM sync_metadata
            WHERE integration_source = 'snipeit_maintenance_claim'
              AND internal_uuid = :journal_id
        """),
        {"journal_id": str(journal_id)},
    )
    return result.fetchone()


async def _push_rows(async_connection: AsyncConnection, journal_id: int) -> list[str]:
    """The external ids of the Snipe-IT records the journal is linked to."""
    result = await async_connection.execute(
        text("""
            SELECT external_id
            FROM sync_metadata
            WHERE integration_source = 'snipeit_maintenance'
              AND internal_uuid = :journal_id
            ORDER BY external_id
        """),
        {"journal_id": str(journal_id)},
    )
    return [row.external_id for row in result.fetchall()]


class TestMaintenanceCreateClaim:
    """A push claims the record it creates before posting, so an attempt that
    fails after the POST leaves a claim for its retry and the inbound sync."""

    @pytest.mark.asyncio
    async def test_claim_is_written_before_the_post_and_kept_when_it_fails(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        claims_at_post: list[Any] = []
        serve = mock_transport.handle_async_request

        async def record_claim_then_serve(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                claims_at_post.append(await _claim_row(async_connection, journal_id))
            return await serve(request)

        monkeypatch.setattr(
            mock_transport, "handle_async_request", record_claim_then_serve
        )
        # Snipe-IT created the record, but the response lost its payload.
        mock_transport.add_response(
            "/maintenances", json_data={"status": "success"}, method="POST"
        )

        with pytest.raises(SnipeItAPIError):
            await snipeit_sync_service.reconcile_gear_maintenance(
                journal_id=journal_id,
                session_factory=_joined_session_factory(async_connection),
            )

        [claim_at_post] = claims_at_post
        assert claim_at_post.sync_status == "pending"
        assert json.loads(claim_at_post.reference_data) == _RETIRE_HARNESS_CLAIM
        claim = await _claim_row(async_connection, journal_id)
        assert claim.user_id == "user-123"
        assert claim.sync_status == "failed"
        assert json.loads(claim.reference_data) == _RETIRE_HARNESS_CLAIM
        assert await _push_rows(async_connection, journal_id) == []

    @pytest.mark.asyncio
    async def test_recorded_push_replaces_the_claim(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(8), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert await _claim_row(async_connection, journal_id) is None
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:8"]

    @pytest.mark.asyncio
    async def test_cancelled_post_releases_the_claim(
        self,
        snipeit_sync_service: Any,
        async_connection: AsyncConnection,
        cancel_during: Any,
    ) -> None:
        # arq's job timeout cancels the push mid-POST; a claim left pending
        # would defer every redelivery as in flight.
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )

        await cancel_during(
            "/maintenances",
            lambda: snipeit_sync_service.reconcile_gear_maintenance(
                journal_id=journal_id,
                session_factory=_joined_session_factory(async_connection),
            ),
        )

        claim = await _claim_row(async_connection, journal_id)
        assert claim.sync_status == "failed"
        # The cancelled POST may have created the record, so the claim stays.
        assert json.loads(claim.reference_data) == _RETIRE_HARNESS_CLAIM

    @pytest.mark.asyncio
    async def test_rejected_post_releases_the_claim(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        mock_transport.add_response(
            "/maintenances", status_code=404, json_data={}, method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert await _claim_row(async_connection, journal_id) is None
        assert await _push_rows(async_connection, journal_id) == []

    @pytest.mark.asyncio
    async def test_a_claim_in_flight_defers_the_push(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Another worker may be posting this journal's record right now."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_claim(async_connection, journal_id=journal_id, status="pending")
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(8), method="POST"
        )

        with pytest.raises(SnipeItSyncInProgress):
            await snipeit_sync_service.reconcile_gear_maintenance(
                journal_id=journal_id,
                session_factory=_joined_session_factory(async_connection),
            )

        assert mock_transport.requests == []
        claim = await _claim_row(async_connection, journal_id)
        assert claim.sync_status == "pending"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("status", "age_seconds"),
        [("pending", IN_FLIGHT_LOCK_SECONDS + 1), ("failed", 0)],
        ids=["abandoned", "failed"],
    )
    async def test_a_claim_no_longer_in_flight_is_retaken(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        status: str,
        age_seconds: int,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_claim(
            async_connection,
            journal_id=journal_id,
            status=status,
            age_seconds=age_seconds,
        )
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(8), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert _snipeit_writes(mock_transport) == ["POST /api/v1/maintenances"]
        assert await _claim_row(async_connection, journal_id) is None
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:8"]


def _listed(
    maintenance_id: int, *, title: str = "Retire Harness", asset_id: int = 51
) -> dict[str, Any]:
    """A ``GET /maintenances`` row, dated like ``_seed_maintenance_journal``."""
    return {
        "id": maintenance_id,
        "asset": {"id": asset_id, "name": "Canyoneroo 50m"},
        "title": title,
        "asset_maintenance_type": "Maintenance",
        "start_date": {"date": "2026-09-11", "formatted": "2026-09-11"},
        "completion_date": {"date": "2026-09-11", "formatted": "2026-09-11"},
        "notes": "",
    }


def _queue_maintenance_page(
    mock_transport: Any, *rows: dict[str, Any], total: int | None = None
) -> None:
    """Serve one page of ``GET /maintenances``; pages are served in queue order."""
    mock_transport.add_response(
        "/maintenances?",
        json_data={"total": len(rows) if total is None else total, "rows": list(rows)},
        method="GET",
    )


async def _held_by_an_import(async_connection: AsyncConnection) -> None:
    await _seed_import_record(async_connection, maintenance_id=9, version_hash="h")


async def _held_by_another_journals_push(async_connection: AsyncConnection) -> None:
    await _seed_push_record(async_connection, journal_id=999999, maintenance_id=9)


class TestMaintenanceCreateLinksAClaimedRecord:
    """A push links a matching record no one holds instead of posting a copy of
    it, so a retry after a lost response records one maintenance, not two."""

    @pytest.mark.asyncio
    async def test_retry_links_the_record_a_lost_response_created(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        session_factory = _joined_session_factory(async_connection)
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15",
        )
        # Snipe-IT created record 9, but the response lost its payload.
        mock_transport.add_response(
            "/maintenances", json_data={"status": "success"}, method="POST"
        )
        with pytest.raises(SnipeItAPIError):
            await snipeit_sync_service.reconcile_gear_maintenance(
                journal_id=journal_id, session_factory=session_factory
            )
        _queue_maintenance_page(
            mock_transport, _listed(9, title="Split Canyoneroo 50 -&gt; 34 + 15")
        )
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(10), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )

        assert _snipeit_writes(mock_transport) == ["POST /api/v1/maintenances"]
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:9"]
        assert await _claim_row(async_connection, journal_id) is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "hold",
        [_held_by_an_import, _held_by_another_journals_push],
        ids=["import", "another-journals-push"],
    )
    async def test_a_record_already_held_is_not_linked(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        hold: Callable[[AsyncConnection], Awaitable[None]],
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await hold(async_connection)
        _queue_maintenance_page(mock_transport, _listed(9))
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(10), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:10"]

    @pytest.mark.asyncio
    async def test_a_record_matching_another_journals_claim_is_not_linked(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Record 9 may be the one the other journal's failed attempt created."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        other_journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_claim(
            async_connection, journal_id=other_journal_id, status="failed"
        )
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        _queue_maintenance_page(mock_transport, _listed(9))
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(10), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:10"]
        other_claim = await _claim_row(async_connection, other_journal_id)
        assert other_claim.sync_status == "failed"

    @pytest.mark.asyncio
    async def test_retry_after_an_edit_links_the_record_its_claim_describes(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """The failed attempt posted "Retire Harness"; the journal was retitled since,
        and that edit found no sync row to send it to."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Frayed Harness"
        )
        await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        _queue_maintenance_page(mock_transport, _listed(9))
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(10), method="POST"
        )
        _queue_maintenance_push(
            mock_transport,
            9,
            before=_listed(9),
            after=_listed(9, title="Retire Frayed Harness"),
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/9"]
        [body] = _patch_bodies(mock_transport)
        assert body["name"] == "Retire Frayed Harness"
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:9"]
        assert await _claim_row(async_connection, journal_id) is None

    @pytest.mark.asyncio
    async def test_a_redelivered_push_sends_the_edits_its_record_missed(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """A link whose update failed is retried with the redelivered event, and a
        record already holding the journal's values is left alone."""
        session_factory = _joined_session_factory(async_connection)
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Frayed Harness"
        )
        # The push row a link wrote, with the hash of the record's older values.
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=9
        )
        _queue_maintenance_push(
            mock_transport,
            9,
            before=_listed(9),
            after=_listed(9, title="Retire Frayed Harness"),
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )
        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )

        assert _snipeit_writes(mock_transport) == ["PATCH /api/v1/maintenances/9"]
        [body] = _patch_bodies(mock_transport)
        assert body["name"] == "Retire Frayed Harness"

    @pytest.mark.asyncio
    async def test_a_recorded_journal_is_not_searched_for_again(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """A redelivered JournalCreated whose record exists must not fail on a
        Snipe-IT outage the search would meet."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=9
        )
        mock_transport.add_response(
            "/maintenances?", status_code=500, json_data={}, method="GET"
        )
        # The record already holds the journal's values: read, and left alone.
        mock_transport.add_response(
            "/maintenances/9", json_data=_listed(9), method="GET"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert [r.url.path for r in mock_transport.requests if r.method == "GET"] == [
            "/api/v1/maintenances/9"
        ]
        assert _snipeit_writes(mock_transport) == []

    @pytest.mark.asyncio
    async def test_a_match_on_a_later_page_is_linked(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        _queue_maintenance_page(
            mock_transport,
            *(_listed(100 + n, title=f"Inspection {n}") for n in range(50)),
            total=51,
        )
        _queue_maintenance_page(mock_transport, _listed(9), total=51)
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(10), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert _snipeit_writes(mock_transport) == []
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:9"]

    @pytest.mark.asyncio
    async def test_an_unreadable_maintenance_list_falls_back_to_posting(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        mock_transport.add_response(
            "/maintenances?", status_code=403, json_data={}, method="GET"
        )
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(10), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:10"]


async def _journal_events(async_connection: AsyncConnection) -> list[str]:
    """The journal outbox events an inbound sync wrote."""
    result = await async_connection.execute(
        text("""
            SELECT event_type FROM outbox_events
            WHERE event_type LIKE 'journal_event.%'
        """)
    )
    return [row.event_type for row in result.fetchall()]


class TestInboundSyncHonoursMaintenanceClaims:
    """A full maintenance sync links a record a journal's push claims to that
    journal instead of importing it as a second journal."""

    @pytest.mark.asyncio
    async def test_full_sync_links_a_claimed_record_instead_of_importing_it(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        session_factory = _joined_session_factory(async_connection)
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15",
        )
        # Snipe-IT created record 9, but the response lost its payload.
        mock_transport.add_response(
            "/maintenances", json_data={"status": "success"}, method="POST"
        )
        with pytest.raises(SnipeItAPIError):
            await snipeit_sync_service.reconcile_gear_maintenance(
                journal_id=journal_id, session_factory=session_factory
            )
        mock_transport.add_response(
            "/maintenances/9",
            json_data=_listed(9, title="Split Canyoneroo 50 -&gt; 34 + 15"),
        )

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9], session_factory=session_factory
        )

        assert result == {"synced": 0, "skipped": 1, "failed": 0}
        assert await _journal_events(async_connection) == []
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:9"]
        assert await _claim_row(async_connection, journal_id) is None

        # The redelivered JournalCreated then finds the record already recorded.
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(10), method="POST"
        )
        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )
        assert _snipeit_writes(mock_transport) == ["POST /api/v1/maintenances"]

    @pytest.mark.asyncio
    async def test_a_record_several_claims_match_is_left_for_a_later_sync(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Either journal's failed attempt may have created record 9."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_ids = [
            await _seed_maintenance_journal(
                async_connection, gear_item_id=gear_item_id, title="Retire Harness"
            )
            for _ in range(2)
        ]
        for journal_id in journal_ids:
            await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        mock_transport.add_response("/maintenances/9", json_data=_listed(9))

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9],
            session_factory=_joined_session_factory(async_connection),
        )

        assert result == {"synced": 0, "skipped": 1, "failed": 0}
        assert await _journal_events(async_connection) == []
        assert [
            await _push_rows(async_connection, journal_id) for journal_id in journal_ids
        ] == [[], []]
        assert [
            (await _claim_row(async_connection, journal_id)).sync_status
            for journal_id in journal_ids
        ] == ["failed", "failed"]

    @pytest.mark.asyncio
    async def test_another_users_claim_does_not_stop_an_import(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        other_users_journal = await async_connection.execute(
            text("""
                INSERT INTO journals (title, content, user_id,
                    event_date_range_start, event_date_range_end)
                VALUES ('Retire Harness', '', 'other-user', '2026-09-11', '2026-09-11')
                RETURNING id
            """)
        )
        other_journal_id = int(other_users_journal.scalar_one())
        await async_connection.execute(
            text("""
                WITH entry AS (
                    INSERT INTO journal_gear_maintenance_data
                        (journal_id, gear_item_id, maintenance_type)
                    VALUES (:journal_id, :gear_item_id, 'routine maintenance')
                    RETURNING journal_id, gear_item_id
                )
                INSERT INTO journal_gear_maintenance_items (journal_id, gear_item_id)
                SELECT journal_id, gear_item_id FROM entry
            """),
            {"journal_id": other_journal_id, "gear_item_id": gear_item_id},
        )
        await _seed_claim(
            async_connection, journal_id=other_journal_id, status="failed"
        )
        mock_transport.add_response("/maintenances/9", json_data=_listed(9))

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9],
            session_factory=_joined_session_factory(async_connection),
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        assert await _journal_events(async_connection) == ["journal_event.created"]

    @pytest.mark.asyncio
    async def test_a_record_linked_during_the_post_is_not_recorded_twice(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The push missed record 9, e.g. beyond the pages it searches, and a full
        sync links it to the journal while the push's own POST is in flight."""
        session_factory = _joined_session_factory(async_connection)
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        serve = mock_transport.handle_async_request

        async def sync_then_serve(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                await snipeit_sync_service.sync_maintenance_batch(
                    maintenance_ids=[9], session_factory=session_factory
                )
            return await serve(request)

        monkeypatch.setattr(mock_transport, "handle_async_request", sync_then_serve)
        mock_transport.add_response("/maintenances/9", json_data=_listed(9))
        mock_transport.add_response(
            "/maintenances", json_data=_write_response(10), method="POST"
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )

        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:9"]
        assert await _claim_row(async_connection, journal_id) is None

    @pytest.mark.asyncio
    async def test_a_claim_of_a_journal_already_recorded_is_spent(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """A claim left beside a journal's record cannot link a second record to it."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        mock_transport.add_response("/maintenances/9", json_data=_listed(9))

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9],
            session_factory=_joined_session_factory(async_connection),
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        assert await _journal_events(async_connection) == ["journal_event.created"]
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:8"]

    @pytest.mark.asyncio
    async def test_a_claim_for_an_asset_the_journal_left_does_not_stop_an_import(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """The journal moved from asset 51 to 52 after an attempt on 51 failed. The
        push ignores that claim, so record 9 on asset 51 is not the journal's."""
        await _seed_synced_asset(async_connection, 51)
        gear_item_id = await _seed_synced_asset(async_connection, 52)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        mock_transport.add_response("/maintenances/9", json_data=_listed(9))

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[9],
            session_factory=_joined_session_factory(async_connection),
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        assert await _journal_events(async_connection) == ["journal_event.created"]
        assert await _push_rows(async_connection, journal_id) == []


async def _delete_journal(async_connection: AsyncConnection, journal_id: int) -> None:
    """Delete the journal, as the backend does before publishing ``JournalDeleted``."""
    await async_connection.execute(
        text("DELETE FROM journals WHERE id = :journal_id"),
        {"journal_id": journal_id},
    )


class TestMaintenanceDeletion:
    """Deleting a GEAR_MAINTENANCE journal deletes the record it pushed.

    Snipe-IT keeps whatever it is not told to remove, so leaving the record
    behind would import it again as a new journal: the deletion would undo
    itself. The journal's sync rows go with it.
    """

    @pytest.mark.asyncio
    async def test_deleting_a_pushed_journal_deletes_the_snipeit_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        await _delete_journal(async_connection, journal_id)
        mock_transport.add_response(
            "/maintenances/8", json_data={"status": "success"}, method="DELETE"
        )

        deleted = await snipeit_sync_service.delete_pushed_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is True
        assert _snipeit_writes(mock_transport) == ["DELETE /api/v1/maintenances/8"]
        assert await _push_rows(async_connection, journal_id) == []
        assert await _claim_row(async_connection, journal_id) is None

    @pytest.mark.asyncio
    async def test_a_record_already_gone_still_clears_the_sync_rows(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """A 404 is the state asked for, so the rows must not be left behind."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        await _delete_journal(async_connection, journal_id)
        mock_transport.add_response("/maintenances/8", status_code=404, method="DELETE")

        deleted = await snipeit_sync_service.delete_pushed_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is True
        assert await _push_rows(async_connection, journal_id) == []

    @pytest.mark.asyncio
    async def test_deleting_a_journal_with_only_a_claim_removes_it(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """No record is recorded, so nothing is posted; the inert claim goes."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_claim(async_connection, journal_id=journal_id, status="failed")
        await _delete_journal(async_connection, journal_id)

        deleted = await snipeit_sync_service.delete_pushed_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is False
        assert _snipeit_writes(mock_transport) == []
        assert await _claim_row(async_connection, journal_id) is None

    @pytest.mark.asyncio
    async def test_a_forbidden_delete_keeps_the_sync_rows(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """The record is still there, so its row must stay: dropping the row would
        import the record as a new journal, which is what deleting it prevents."""
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=8
        )
        await _delete_journal(async_connection, journal_id)
        mock_transport.add_response("/maintenances/8", status_code=403, method="DELETE")

        deleted = await snipeit_sync_service.delete_pushed_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is False
        assert await _push_rows(async_connection, journal_id) == ["snipeit_maint:8"]

    @pytest.mark.asyncio
    async def test_a_journal_that_never_reached_snipeit_is_a_no_op(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _delete_journal(async_connection, journal_id)

        deleted = await snipeit_sync_service.delete_pushed_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is False
        assert _snipeit_writes(mock_transport) == []


async def _push_row_internal_uuid(
    async_connection: AsyncConnection, maintenance_id: int
) -> str | None:
    """The journal a record's sync row still names, if any."""
    result = await async_connection.execute(
        text("""
            SELECT internal_uuid
            FROM sync_metadata
            WHERE integration_source = 'snipeit_maintenance'
              AND external_id = :external_id
        """),
        {"external_id": f"snipeit_maint:{maintenance_id}"},
    )
    internal_uuid: str | None = result.scalar_one()
    return internal_uuid


async def _push_losing_its_journal(
    snipeit_sync_service: Any,
    mock_transport: Any,
    monkeypatch: pytest.MonkeyPatch,
    async_connection: AsyncConnection,
    *,
    deleted_after: str,
    candidate: int | None = None,
) -> int:
    """Run a create push whose journal is deleted part-way through it.

    The journal goes once a request of ``deleted_after`` has been served:
    ``GET`` while the push is still searching Snipe-IT for an existing record,
    ``POST`` once it has created one. With ``candidate`` the search finds a
    record of that id to link.

    Returns:
        The id of the journal that was deleted.
    """
    gear_item_id = await _seed_synced_asset(async_connection, 51)
    journal_id = await _seed_maintenance_journal(
        async_connection, gear_item_id=gear_item_id, title="Retire Harness"
    )
    if candidate is not None:
        _queue_maintenance_page(
            mock_transport, _listed(candidate, title="Retire Harness")
        )

    serve = mock_transport.handle_async_request

    async def serve_then_delete(request: httpx.Request) -> httpx.Response:
        response = await serve(request)
        if request.method == deleted_after:
            await _delete_journal(async_connection, journal_id)
        return response

    monkeypatch.setattr(mock_transport, "handle_async_request", serve_then_delete)
    # Queued so a push that wrongly posts fails on a test's assertions rather
    # than on an unmocked request.
    mock_transport.add_response(
        "/maintenances", json_data=_write_response(8), method="POST"
    )
    mock_transport.add_response(
        "/maintenances/8", json_data={"status": "success"}, method="DELETE"
    )

    await snipeit_sync_service.reconcile_gear_maintenance(
        journal_id=journal_id,
        session_factory=_joined_session_factory(async_connection),
    )
    return journal_id


async def _sync_a_record_pushed_by(
    snipeit_sync_service: Any,
    mock_transport: Any,
    async_connection: AsyncConnection,
    *,
    journal_id: int,
) -> dict[str, int]:
    """Run an inbound sync of record 8, which ``journal_id``'s push recorded."""
    await _seed_push_record(async_connection, journal_id=journal_id, maintenance_id=8)
    mock_transport.add_response(
        "/maintenances/8",
        json_data={**_SNIPEIT_MAINTENANCE_17, "id": 8, "title": "Retire Harness"},
    )
    result: dict[str, int] = await snipeit_sync_service.sync_maintenance_batch(
        maintenance_ids=[8],
        session_factory=_joined_session_factory(async_connection),
    )
    return result


class TestOrphanedPushRowsRecover:
    """A push row naming a journal that no longer exists must not hide its record.

    Deleting a maintenance journal now deletes its record, but rows orphaned
    before that — by a deletion, or by a push that raced one — would otherwise
    skip their record on every sync, leaving it in Snipe-IT and invisible here.
    """

    @pytest.mark.asyncio
    async def test_a_record_whose_journal_was_deleted_is_imported(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )
        await _delete_journal(async_connection, journal_id)

        result = await _sync_a_record_pushed_by(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            journal_id=journal_id,
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        assert await _journal_events(async_connection) == ["journal_event.created"]
        # The row now tracks the record as an import, not as that journal's push.
        assert await _push_row_internal_uuid(async_connection, 8) is None

    @pytest.mark.asyncio
    async def test_a_live_journals_record_is_still_skipped(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """The gate widens only for a journal that is gone.

        Widening it further would re-import every pushed record as a duplicate
        journal, so the live case is pinned beside the orphaned one.
        """
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Harness"
        )

        result = await _sync_a_record_pushed_by(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            journal_id=journal_id,
        )

        assert result == {"synced": 0, "skipped": 1, "failed": 0}
        assert await _journal_events(async_connection) == []
        assert await _push_row_internal_uuid(async_connection, 8) == str(journal_id)

    @pytest.mark.asyncio
    async def test_a_journal_deleted_while_searching_posts_nothing(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A record posted now would belong to nothing, and one whose response
        is lost would leave nothing to clean up, so the push gives up."""
        journal_id = await _push_losing_its_journal(
            snipeit_sync_service,
            mock_transport,
            monkeypatch,
            async_connection,
            deleted_after="GET",
        )

        assert _snipeit_writes(mock_transport) == []
        assert await _push_rows(async_connection, journal_id) == []
        assert await _claim_row(async_connection, journal_id) is None

    @pytest.mark.asyncio
    async def test_a_journal_deleted_while_searching_links_no_candidate(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A matching record must not be linked to a journal that has gone."""
        journal_id = await _push_losing_its_journal(
            snipeit_sync_service,
            mock_transport,
            monkeypatch,
            async_connection,
            deleted_after="GET",
            candidate=9,
        )

        assert _snipeit_writes(mock_transport) == []
        assert await _push_rows(async_connection, journal_id) == []
        assert await _claim_row(async_connection, journal_id) is None

    @pytest.mark.asyncio
    async def test_a_journal_deleted_after_the_post_has_its_record_deleted(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Nothing else would delete it: the deletion handler looked for this
        journal's rows before the push had written any."""
        journal_id = await _push_losing_its_journal(
            snipeit_sync_service,
            mock_transport,
            monkeypatch,
            async_connection,
            deleted_after="POST",
        )

        assert _snipeit_writes(mock_transport) == [
            "POST /api/v1/maintenances",
            "DELETE /api/v1/maintenances/8",
        ]
        assert await _push_rows(async_connection, journal_id) == []
        assert await _claim_row(async_connection, journal_id) is None


async def _an_import_whose_journal_is_gone(
    async_connection: AsyncConnection,
    *,
    maintenance_id: int,
    age_seconds: int,
) -> None:
    """Leave the state deleting a journal imported from Snipe-IT leaves behind.

    The journal's external event link is cascade-deleted with it, so the
    record's sync row is all that is left: the record's hash, and no journal
    id, which is also what a row whose create event has not been answered yet
    looks like. ``age_seconds`` is how long ago that create was enqueued.
    """
    gear_item_id = await _seed_synced_asset(async_connection, 51)
    journal_id = await _seed_maintenance_journal(
        async_connection,
        gear_item_id=gear_item_id,
        title="Split Canyoneroo 50 -> 34 + 15",
        imported_from=maintenance_id,
    )
    await _seed_import_record(
        async_connection,
        maintenance_id=maintenance_id,
        version_hash="the-hash-it-was-imported-with",
        age_seconds=age_seconds,
    )
    await _delete_journal(async_connection, journal_id)


async def _sync_the_edited_record(
    snipeit_sync_service: Any,
    mock_transport: Any,
    async_connection: AsyncConnection,
    *,
    maintenance_id: int,
) -> dict[str, int]:
    """Sync the record after someone edited it in Snipe-IT.

    The edit is what makes this urgent: while the record is unchanged its hash
    still matches and the sync skips it, but an edited record falls through to
    the branch that has no journal to update.
    """
    mock_transport.add_response(
        f"/maintenances/{maintenance_id}",
        json_data={**_SNIPEIT_MAINTENANCE_17, "title": "Re-taped the sheath"},
    )
    result: dict[str, int] = await snipeit_sync_service.sync_maintenance_batch(
        maintenance_ids=[maintenance_id],
        session_factory=_joined_session_factory(async_connection),
    )
    return result


class TestAnUnansweredImportRecovers:
    """A sync row with no journal link must not fail every run for ever.

    The row looks the same whether the backend has not yet turned the import's
    create event into a link or the journal that link belonged to has been
    deleted. Raising for both made a deleted import's record fail on every
    sync once it was edited in Snipe-IT, permanently.
    """

    @pytest.mark.asyncio
    async def test_a_create_never_answered_is_imported_again(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Past the grace the create will never be answered: import the record."""
        await _an_import_whose_journal_is_gone(
            async_connection, maintenance_id=17, age_seconds=3600
        )

        result = await _sync_the_edited_record(
            snipeit_sync_service, mock_transport, async_connection, maintenance_id=17
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        assert await _journal_events(async_connection) == ["journal_event.created"]

    @pytest.mark.asyncio
    async def test_a_create_still_within_the_grace_waits(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """The backend answers a create in seconds, so a fresh row is still pending.

        Sending another create now would only race the one on its way, so the
        record is failed and left for the next sync to look at again.
        """
        await _an_import_whose_journal_is_gone(
            async_connection, maintenance_id=17, age_seconds=0
        )

        result = await _sync_the_edited_record(
            snipeit_sync_service, mock_transport, async_connection, maintenance_id=17
        )

        assert result == {"synced": 0, "skipped": 0, "failed": 1}
        assert await _journal_events(async_connection) == []


async def _import_rows(async_connection: AsyncConnection, maintenance_id: int) -> int:
    """How many sync rows the record still has, whoever wrote them."""
    result = await async_connection.execute(
        text("""
            SELECT count(*) FROM sync_metadata
            WHERE integration_source = 'snipeit_maintenance'
              AND external_id = :external_id
        """),
        {"external_id": f"snipeit_maint:{maintenance_id}"},
    )
    return int(result.scalar_one())


class TestImportedMaintenanceDeletion:
    """Deleting a journal imported from Snipe-IT deletes the record it came from.

    Deletion means one thing for every maintenance journal. Leaving an imported
    record behind would import it again as a new journal, so the deletion would
    undo itself -- the same reason a pushed journal's record is deleted.
    """

    @pytest.mark.asyncio
    async def test_deleting_an_imported_journal_deletes_the_snipeit_record(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _an_import_whose_journal_is_gone(
            async_connection, maintenance_id=17, age_seconds=0
        )
        mock_transport.add_response(
            "/maintenances/17", json_data={"status": "success"}, method="DELETE"
        )

        deleted = await snipeit_sync_service.delete_maintenance_record(
            external_id="snipeit_maint:17",
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is True
        assert _snipeit_writes(mock_transport) == ["DELETE /api/v1/maintenances/17"]
        assert await _import_rows(async_connection, 17) == 0

    @pytest.mark.asyncio
    async def test_an_imported_record_already_gone_still_clears_the_row(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """A 404 is the state asked for, so the row must not be left behind."""
        await _an_import_whose_journal_is_gone(
            async_connection, maintenance_id=17, age_seconds=0
        )
        mock_transport.add_response(
            "/maintenances/17", status_code=404, method="DELETE"
        )

        deleted = await snipeit_sync_service.delete_maintenance_record(
            external_id="snipeit_maint:17",
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is True
        assert await _import_rows(async_connection, 17) == 0

    @pytest.mark.asyncio
    async def test_a_forbidden_delete_keeps_the_imported_row(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """The record is still in Snipe-IT, so its row stays with it.

        The record is not lost: no journal holds it any more, so the next full
        sync imports it as a new journal rather than skipping it as unchanged.
        """
        await _an_import_whose_journal_is_gone(
            async_connection, maintenance_id=17, age_seconds=0
        )
        mock_transport.add_response(
            "/maintenances/17", status_code=403, method="DELETE"
        )

        deleted = await snipeit_sync_service.delete_maintenance_record(
            external_id="snipeit_maint:17",
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is False
        assert await _import_rows(async_connection, 17) == 1

    @pytest.mark.asyncio
    async def test_a_record_a_live_journal_holds_is_not_deleted(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Someone else holds it now, so the deletion is not this record's.

        A redelivered deletion event, or one that crosses a sync that imported
        the record again, would otherwise take a live journal's record with it.
        """
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Split Canyoneroo 50 -> 34 + 15",
            imported_from=17,
        )
        await _seed_import_record(
            async_connection, maintenance_id=17, version_hash="a-hash"
        )

        deleted = await snipeit_sync_service.delete_maintenance_record(
            external_id="snipeit_maint:17",
            session_factory=_joined_session_factory(async_connection),
        )

        assert deleted is False
        assert _snipeit_writes(mock_transport) == []
        assert await _import_rows(async_connection, 17) == 1


async def _age_the_import_row(
    async_connection: AsyncConnection, *, maintenance_id: int, age_seconds: int
) -> None:
    """Put the record's last sync ``age_seconds`` in the past."""
    await async_connection.execute(
        text("""
            UPDATE sync_metadata
            SET last_synced_at =
                    now() - CAST(:age_seconds AS integer) * interval '1 second'
            WHERE integration_source = 'snipeit_maintenance'
              AND external_id = :external_id
        """),
        {
            "external_id": f"snipeit_maint:{maintenance_id}",
            "age_seconds": age_seconds,
        },
    )


async def _import_then_sync_again(
    snipeit_sync_service: Any,
    mock_transport: Any,
    async_connection: AsyncConnection,
    *,
    delete_the_journal: bool,
) -> dict[str, int]:
    """Import record 17, give it its journal, then sync the unchanged record.

    The first sync writes the row with the record's own hash, which is what
    makes the second sync's comparison a real one rather than a seeded guess.
    With ``delete_the_journal`` the journal is deleted first, leaving the row
    that a deletion cascade leaves.
    """
    session_factory = _joined_session_factory(async_connection)
    gear_item_id = await _seed_synced_asset(async_connection, 51)
    mock_transport.add_response("/maintenances/17", json_data=_SNIPEIT_MAINTENANCE_17)
    await snipeit_sync_service.sync_maintenance_batch(
        maintenance_ids=[17], session_factory=session_factory
    )
    journal_id = await _seed_maintenance_journal(
        async_connection,
        gear_item_id=gear_item_id,
        title="Split Canyoneroo 50 -> 34 + 15",
        imported_from=17,
    )
    if delete_the_journal:
        await _delete_journal(async_connection, journal_id)
    await _age_the_import_row(async_connection, maintenance_id=17, age_seconds=3600)

    mock_transport.add_response("/maintenances/17", json_data=_SNIPEIT_MAINTENANCE_17)
    result: dict[str, int] = await snipeit_sync_service.sync_maintenance_batch(
        maintenance_ids=[17], session_factory=session_factory
    )
    return result


class TestARecordNoJournalHoldsIsImported:
    """An unchanged record whose journal is gone must not stay hidden.

    The hash comparison runs before everything else, so a record nobody deleted
    from Snipe-IT and nobody edited was skipped as unchanged on every sync --
    present in Snipe-IT and invisible here, with nothing to say so. That is
    what a deletion the system could not carry out leaves behind, along with
    every row orphaned before it deleted records at all.
    """

    @pytest.mark.asyncio
    async def test_an_unchanged_record_no_journal_holds_is_imported(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        result = await _import_then_sync_again(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            delete_the_journal=True,
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        assert await _journal_events(async_connection) == [
            "journal_event.created",
            "journal_event.created",
        ]

    @pytest.mark.asyncio
    async def test_an_unchanged_record_its_journal_holds_is_still_skipped(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """The hot path is untouched: age alone must not re-import anything."""
        result = await _import_then_sync_again(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            delete_the_journal=False,
        )

        assert result == {"synced": 0, "skipped": 1, "failed": 0}
        assert await _journal_events(async_connection) == ["journal_event.created"]


async def _maintenance_rows(async_connection: AsyncConnection) -> list[str]:
    """Every ``snipeit_maintenance`` sync row's external id, in id order."""
    result = await async_connection.execute(
        text("""
            SELECT external_id
            FROM sync_metadata
            WHERE integration_source = 'snipeit_maintenance'
            ORDER BY CAST(split_part(external_id, ':', 2) AS integer)
        """)
    )
    return [row.external_id for row in result.fetchall()]


def _queue_gone(mock_transport: Any, *maintenance_ids: int) -> None:
    """Snipe-IT has none of these records: a 404, or its HTTP 200 not-found body."""
    for maintenance_id in maintenance_ids:
        if maintenance_id % 2:
            mock_transport.add_response(
                f"/maintenances/{maintenance_id}", status_code=404, method="GET"
            )
        else:
            mock_transport.add_response(
                f"/maintenances/{maintenance_id}",
                json_data={
                    "status": "error",
                    "messages": "Maintenance not found",
                    "payload": None,
                },
                method="GET",
            )


def _queue_existing(mock_transport: Any, *maintenance_ids: int) -> None:
    for maintenance_id in maintenance_ids:
        mock_transport.add_response(
            f"/maintenances/{maintenance_id}",
            json_data={**_SNIPEIT_MAINTENANCE_17, "id": maintenance_id},
            method="GET",
        )


class TestDeletedMaintenanceReconcile:
    """A full sync forgets the records Snipe-IT no longer has.

    Seeded as production stood after the LOCAL-161 clean-up: the originals 8 and
    15-19 are still in Snipe-IT; the June retry duplicates 9-12 and the echoes
    20-29 were deleted there, but their sync rows were left behind.
    """

    async def _seed_production_shape(
        self, async_connection: AsyncConnection
    ) -> dict[str, int]:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journals: dict[str, int] = {}
        # Imports of 15 and 17 that were echoed, as 24 and 20, before #1468
        for original, echo in ((15, 24), (17, 20)):
            journal_id = await _seed_maintenance_journal(
                async_connection,
                gear_item_id=gear_item_id,
                title=f"Import of {original}",
                imported_from=original,
            )
            await _seed_import_record(
                async_connection, maintenance_id=original, version_hash="h"
            )
            await _seed_push_record(
                async_connection, journal_id=journal_id, maintenance_id=echo
            )
            journals[f"import_{original}"] = journal_id
        # 8 is held by the user's journal it was merged into
        journals["merged_8"] = await _seed_maintenance_journal(
            async_connection,
            gear_item_id=gear_item_id,
            title="Retire Harness",
            imported_from=8,
        )
        await _seed_import_record(async_connection, maintenance_id=8, version_hash="h")
        # A retry duplicate imported into a journal that has since been deleted
        await _seed_import_record(
            async_connection, maintenance_id=9, version_hash="h", age_seconds=86400
        )
        # An echo whose import journal has since been deleted
        deleted_import = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Import of 8"
        )
        await _seed_push_record(
            async_connection, journal_id=deleted_import, maintenance_id=25
        )
        await _delete_journal(async_connection, deleted_import)
        # A user's journal whose pushed record was deleted in Snipe-IT
        journals["pushed_31"] = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Rewaterproofing"
        )
        await _seed_push_record(
            async_connection, journal_id=journals["pushed_31"], maintenance_id=31
        )
        await _seed_claim(
            async_connection, journal_id=journals["pushed_31"], status="failed"
        )
        # A record the listing skipped, but which Snipe-IT still has
        await _seed_import_record(async_connection, maintenance_id=13, version_hash="h")
        return journals

    @pytest.mark.asyncio
    async def test_rows_of_deleted_records_are_removed(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        journals = await self._seed_production_shape(async_connection)
        _queue_gone(mock_transport, 9, 20, 24, 25, 31)
        _queue_existing(mock_transport, 13)

        deleted = await snipeit_sync_service.reconcile_deleted_maintenances(
            {8, 15, 17}, _joined_session_factory(async_connection)
        )

        assert deleted == 4
        assert await _maintenance_rows(async_connection) == [
            "snipeit_maint:8",
            "snipeit_maint:13",
            "snipeit_maint:15",
            "snipeit_maint:17",
            # Kept so an edit of its journal is not posted as a new record
            "snipeit_maint:31",
        ]
        links = await async_connection.execute(
            text("""
                SELECT journal_id, external_event_id
                FROM journal_external_event_links
                ORDER BY journal_id
            """)
        )
        assert sorted((row.journal_id, row.external_event_id) for row in links) == (
            sorted(
                [
                    (journals["import_15"], "snipeit_maint:15"),
                    (journals["import_17"], "snipeit_maint:17"),
                    (journals["merged_8"], "snipeit_maint:8"),
                ]
            )
        )
        assert await _claim_row(async_connection, journals["pushed_31"]) is not None
        assert _snipeit_writes(mock_transport) == []

    @pytest.mark.asyncio
    async def test_a_listed_record_is_never_looked_up(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await self._seed_production_shape(async_connection)

        deleted = await snipeit_sync_service.reconcile_deleted_maintenances(
            {8, 9, 13, 15, 17, 20, 24, 25, 31},
            _joined_session_factory(async_connection),
        )

        assert deleted == 0
        assert mock_transport.requests == []

    @pytest.mark.asyncio
    async def test_a_second_run_changes_nothing(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await self._seed_production_shape(async_connection)
        session_factory = _joined_session_factory(async_connection)
        _queue_gone(mock_transport, 9, 20, 24, 25, 31)
        _queue_existing(mock_transport, 13)
        await snipeit_sync_service.reconcile_deleted_maintenances(
            {8, 15, 17}, session_factory
        )
        rows_after_first_run = await _maintenance_rows(async_connection)
        _queue_gone(mock_transport, 31)
        _queue_existing(mock_transport, 13)

        deleted = await snipeit_sync_service.reconcile_deleted_maintenances(
            {8, 15, 17}, session_factory
        )

        assert deleted == 0
        assert await _maintenance_rows(async_connection) == rows_after_first_run
        assert _snipeit_writes(mock_transport) == []

    @pytest.mark.asyncio
    async def test_a_failed_lookup_keeps_the_row_and_carries_on(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        """Only a record Snipe-IT says it does not have is forgotten."""
        await _seed_import_record(async_connection, maintenance_id=9, version_hash="h")
        await _seed_import_record(async_connection, maintenance_id=10, version_hash="h")
        mock_transport.add_response("/maintenances/9", status_code=500, method="GET")
        _queue_gone(mock_transport, 10)

        deleted = await snipeit_sync_service.reconcile_deleted_maintenances(
            set(), _joined_session_factory(async_connection)
        )

        assert deleted == 1
        assert await _maintenance_rows(async_connection) == ["snipeit_maint:9"]


@pytest.mark.asyncio
async def test_rate_limited_maintenance_record_is_raised_for_the_batch_to_retry(
    snipeit_sync_service: Any,
    mock_transport: Any,
    async_connection: AsyncConnection,
) -> None:
    """A rate limit is not a failed record: it must reach the batch job, which
    defers the whole batch, instead of being counted as a failure."""
    from snipeit_rate_limiter import SnipeItRateLimitError

    # Still rate limited once the client's own retries are spent.
    for _ in range(3):
        mock_transport.add_response(
            "/maintenances/17", status_code=429, headers={"Retry-After": "7"}
        )

    with (
        patch("snipeit_api_client.asyncio.sleep"),
        pytest.raises(SnipeItRateLimitError),
    ):
        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17],
            session_factory=_joined_session_factory(async_connection),
        )


class TestUnsettledMaintenances:
    """A smart sync fetches only records Snipe-IT changed, plus those on an
    asset synced here that are not yet settled (#1560): an unchanged record is
    still fetched when it has no sync row (skipped while its asset was syncing),
    no live journal holds it (its journal was deleted, or the import's journal
    never arrived), or its imported journal is on another asset's gear (it was
    moved to an asset that arrived after it). A record on an asset not synced
    here, such as another user's, is never fetched."""

    async def _unsettled(
        self,
        service: Any,
        async_connection: AsyncConnection,
        *listed: tuple[int, int | None],
    ) -> set[int]:
        records = [
            ListedRecord(maintenance_id, None, asset_id=asset_id)
            for maintenance_id, asset_id in listed
        ]
        result: set[int] = await service.unsettled_maintenance_ids(
            records, _joined_session_factory(async_connection)
        )
        return result

    @pytest.mark.asyncio
    async def test_record_without_a_sync_row_is_unsettled(
        self, snipeit_sync_service: Any, async_connection: AsyncConnection
    ) -> None:
        await _seed_synced_asset(async_connection, 51)

        assert await self._unsettled(
            snipeit_sync_service, async_connection, (7, 51)
        ) == {7}

    @pytest.mark.asyncio
    async def test_record_on_an_asset_not_synced_here_is_never_unsettled(
        self, snipeit_sync_service: Any, async_connection: AsyncConnection
    ) -> None:
        """The maintenance listing is not filtered by user: another user's
        asset is never synced here, so its records would be fetched forever."""
        assert (
            await self._unsettled(
                snipeit_sync_service, async_connection, (7, 99), (8, None)
            )
            == set()
        )

    @pytest.mark.asyncio
    async def test_import_held_by_its_live_journal_is_settled(
        self, snipeit_sync_service: Any, async_connection: AsyncConnection
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="x", imported_from=7
        )
        await _seed_import_record(async_connection, maintenance_id=7, version_hash="h")

        assert (
            await self._unsettled(snipeit_sync_service, async_connection, (7, 51))
            == set()
        )

    @pytest.mark.asyncio
    async def test_import_moved_to_another_synced_asset_is_unsettled(
        self, snipeit_sync_service: Any, async_connection: AsyncConnection
    ) -> None:
        """Skipped while its new asset was syncing, it is fetched once the
        asset is here, though Snipe-IT does not date it after the cursor."""
        old_gear = await _seed_synced_asset(async_connection, 51)
        await _seed_synced_asset(async_connection, 52)
        await _seed_maintenance_journal(
            async_connection, gear_item_id=old_gear, title="x", imported_from=7
        )
        await _seed_import_record(async_connection, maintenance_id=7, version_hash="h")

        assert await self._unsettled(
            snipeit_sync_service, async_connection, (7, 52)
        ) == {7}

    @pytest.mark.asyncio
    async def test_push_of_a_live_journal_is_settled(
        self, snipeit_sync_service: Any, async_connection: AsyncConnection
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="x"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=7
        )

        assert (
            await self._unsettled(snipeit_sync_service, async_connection, (7, 51))
            == set()
        )

    @pytest.mark.asyncio
    async def test_push_whose_journal_was_deleted_is_unsettled(
        self, snipeit_sync_service: Any, async_connection: AsyncConnection
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="x"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=7
        )
        await _delete_journal(async_connection, journal_id)

        assert await self._unsettled(
            snipeit_sync_service, async_connection, (7, 51)
        ) == {7}

    @pytest.mark.asyncio
    async def test_import_awaiting_its_journal_is_unsettled(
        self, snipeit_sync_service: Any, async_connection: AsyncConnection
    ) -> None:
        await _seed_synced_asset(async_connection, 51)
        await _seed_import_record(async_connection, maintenance_id=7, version_hash="h")

        assert await self._unsettled(
            snipeit_sync_service, async_connection, (7, 51)
        ) == {7}

    @pytest.mark.asyncio
    async def test_only_listed_records_are_returned(
        self, snipeit_sync_service: Any, async_connection: AsyncConnection
    ) -> None:
        await _seed_synced_asset(async_connection, 51)
        await _seed_import_record(async_connection, maintenance_id=7, version_hash="h")

        assert await self._unsettled(
            snipeit_sync_service, async_connection, (8, 51)
        ) == {8}
        assert await self._unsettled(snipeit_sync_service, async_connection) == set()


async def _an_import_merged_away(
    async_connection: AsyncConnection, *, maintenance_id: int, age_seconds: int
) -> None:
    """Leave the state merging two Snipe-IT imports leaves behind.

    Both journals sit on the synthetic maintenance calendar, which holds one
    link per journal, so the absorbed import's link goes with its journal and
    the record is kept as a merged alias of the survivor instead. Its sync
    row — hash, no journal id — looks just like an import whose journal was
    deleted.
    """
    gear_item_id = await _seed_synced_asset(async_connection, 51)
    survivor = await _seed_maintenance_journal(
        async_connection, gear_item_id=gear_item_id, title="Service", imported_from=16
    )
    absorbed = await _seed_maintenance_journal(
        async_connection,
        gear_item_id=gear_item_id,
        title="Service",
        imported_from=maintenance_id,
    )
    await _seed_import_record(
        async_connection,
        maintenance_id=maintenance_id,
        version_hash="the-hash-it-was-imported-with",
        age_seconds=age_seconds,
    )
    await MergedAliasRepository(async_connection).record_aliases(
        journal_id=survivor,
        user_id="user-123",
        records=[
            ExternalRecord(
                integration_source="snipeit_maintenance",
                external_id=f"snipeit_maint:{maintenance_id}",
                calendar_id=uuid.UUID(_MAINTENANCE_CALENDAR_ID),
            )
        ],
    )
    await _delete_journal(async_connection, absorbed)


class TestAMergedAwayImportStaysMerged:
    """A record a journal merge absorbed is never imported again.

    Without its own link it reads as an import whose journal is gone — which,
    past the grace, is imported as a new journal: the merge undone by the sync.
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize("age_seconds", [0, 3600])
    async def test_an_edited_merged_away_record_is_skipped(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
        age_seconds: int,
    ) -> None:
        await _an_import_merged_away(
            async_connection, maintenance_id=17, age_seconds=age_seconds
        )

        result = await _sync_the_edited_record(
            snipeit_sync_service, mock_transport, async_connection, maintenance_id=17
        )

        assert result == {"synced": 0, "skipped": 1, "failed": 0}
        assert await _journal_events(async_connection) == []


def _record_17(**changes: Any) -> dict[str, Any]:
    """Maintenance 17 as last synced with its journal, with ``changes``."""
    return {
        **_SNIPEIT_MAINTENANCE_17,
        "title": "Rewaxed",
        "asset_maintenance_type": "Maintenance",
        **changes,
    }


def _record_17_version(record: dict[str, Any]) -> str:
    """The version an import of ``record`` records (the gear item is not hashed)."""
    return (
        SnipeItMaintenanceTransformer()
        .transform(
            SnipeItMaintenance.model_validate(record),
            user_id="user-123",
            gear_item_id="unused",
        )
        .version_hash
    )


async def _seed_record_17_import(
    async_connection: AsyncConnection,
    *,
    title: str,
    version_hash: str,
    pending: bool,
    queued: dict[str, list[str]] | None = None,
) -> str:
    """An imported maintenance 17 and its journal, last synced as ``_record_17()``,
    with the ``queued`` entries an earlier pull left."""
    gear_item_id = await _seed_synced_asset(async_connection, 51)
    await _seed_maintenance_journal(
        async_connection, gear_item_id=gear_item_id, title=title, imported_from=17
    )
    await _seed_import_record(
        async_connection, maintenance_id=17, version_hash=version_hash
    )
    base = maintenance_merge.base_of(_snipeit_record_payload(_record_17_model()))
    await async_connection.execute(
        text("""
            UPDATE sync_metadata SET reference_data = :reference_data
            WHERE integration_source = 'snipeit_maintenance'
              AND external_id = 'snipeit_maint:17'
        """),
        {
            "reference_data": json.dumps(
                {
                    "synced_entries": serialise_synced_entries(base),
                    "pending_import": pending,
                    "queued_entries": queued or {},
                }
            )
        },
    )
    return gear_item_id


def _record_17_model(**changes: Any) -> SnipeItMaintenance:
    return SnipeItMaintenance.model_validate(_record_17(**changes))


async def _updated_event_journal_data(async_connection: AsyncConnection) -> Any:
    """The journal data the one ``journal_event.updated`` would apply."""
    row = (
        await async_connection.execute(
            text("""
                SELECT event_data FROM outbox_events
                WHERE event_type = 'journal_event.updated'
            """)
        )
    ).one()
    event_data = row.event_data
    if isinstance(event_data, str):
        event_data = json.loads(event_data)
    return event_data["journal_data"]


async def _record_17_reference(async_connection: AsyncConnection) -> Any:
    row = (
        await async_connection.execute(
            text("""
                SELECT reference_data FROM sync_metadata
                WHERE integration_source = 'snipeit_maintenance'
                  AND external_id = 'snipeit_maint:17'
            """)
        )
    ).one()
    return json.loads(row.reference_data)


def _record_17_keys(**changes: Any) -> dict[str, list[str]]:
    """The serialised keys of maintenance 17 as last synced, with ``changes``."""
    return serialise_synced_entries(
        maintenance_merge.base_of(
            _snipeit_record_payload(
                SnipeItMaintenance.model_validate(_record_17(**changes))
            )
        )
    )


class TestMaintenancePullRecordsTheBase:
    """A pull of an imported record records what is agreed and what it queued (#1898)."""

    @pytest.mark.asyncio
    async def test_a_pending_import_is_applied_at_an_unchanged_version(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        # A push sent the journal's title and left Snipe-IT's completion date
        # for this pull, recording the record's version after it.
        completion = {"date": "2026-09-20", "formatted": "2026-09-20"}
        remote = _record_17(title="Waxed", completion_date=completion)
        await _seed_record_17_import(
            async_connection,
            title="Waxed",
            version_hash=_record_17_version(remote),
            pending=True,
        )
        mock_transport.add_response("/maintenances/17", json_data=remote)

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17],
            session_factory=_joined_session_factory(async_connection),
        )

        assert result == {"synced": 1, "skipped": 0, "failed": 0}
        journal_data = await _updated_event_journal_data(async_connection)
        assert journal_data["title"] == "Waxed"
        assert journal_data["event_date_range_end"].startswith("2026-09-20")
        reference = await _record_17_reference(async_connection)
        assert reference["pending_import"] is False
        # The journal holds the new date only once the event applies, so the
        # date is queued rather than agreed.
        assert reference["synced_entries"] == _record_17_keys(title="Waxed")
        queued = _record_17_keys(completion_date=completion)["completion_date"]
        assert reference["queued_entries"] == {"completion_date": queued}

    @pytest.mark.asyncio
    async def test_a_pull_replaces_what_an_earlier_pull_queued(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        # An earlier pull queued a title Snipe-IT has since changed back, and
        # its event never reached the journal.
        await _seed_record_17_import(
            async_connection,
            title="Rewaxed",
            version_hash="an-older-version",
            pending=False,
            queued={"name": _record_17_keys(title="Waxed remotely")["name"]},
        )
        completion = {"date": "2026-09-20", "formatted": "2026-09-20"}
        mock_transport.add_response(
            "/maintenances/17", json_data=_record_17(completion_date=completion)
        )

        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17],
            session_factory=_joined_session_factory(async_connection),
        )

        reference = await _record_17_reference(async_connection)
        queued = _record_17_keys(completion_date=completion)["completion_date"]
        assert reference["queued_entries"] == {"completion_date": queued}

    @pytest.mark.asyncio
    async def test_a_pull_that_read_the_record_before_a_push_changes_nothing(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _seed_record_17_import(
            async_connection,
            title="Waxed",
            version_hash="an-older-version",
            pending=False,
        )
        mock_transport.add_response("/maintenances/17", json_data=_record_17())
        answer = mock_transport.handle_async_request

        async def push_commits_after_the_get(request: httpx.Request) -> httpx.Response:
            response = await answer(request)
            await async_connection.execute(
                text("""
                    UPDATE sync_metadata SET reference_data = :reference_data
                    WHERE external_id = 'snipeit_maint:17'
                """),
                {
                    "reference_data": json.dumps(
                        {"synced_entries": _record_17_keys(title="Waxed")}
                    )
                },
            )
            return response

        mock_transport.handle_async_request = push_commits_after_the_get

        result = await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17],
            session_factory=_joined_session_factory(async_connection),
        )

        assert result == {"synced": 0, "skipped": 1, "failed": 0}
        assert await _journal_events(async_connection) == []


async def _journal_titled(async_connection: AsyncConnection, title: str) -> int:
    return int(
        (
            await async_connection.execute(
                text("SELECT id FROM journals WHERE title = :title"),
                {"title": title},
            )
        ).scalar_one()
    )


@dataclass(frozen=True)
class MaintenancePushCase:
    """A journal title edit pushed to imported maintenance 17, last synced as
    ``_record_17()``, which Snipe-IT may have changed too."""

    before: dict[str, Any]
    after: dict[str, Any]
    pending_import: bool


MAINTENANCE_PUSH_CASES = [
    pytest.param(
        MaintenancePushCase(
            before=_record_17(
                completion_date={"date": "2026-09-20", "formatted": "2026-09-20"}
            ),
            after=_record_17(
                title="Waxed",
                completion_date={"date": "2026-09-20", "formatted": "2026-09-20"},
            ),
            pending_import=True,
        ),
        id="a-remote-only-change-is-left-for-the-pull",
    ),
    pytest.param(
        MaintenancePushCase(
            before=_record_17(title="Retitled in Snipe-IT"),
            after=_record_17(title="Waxed"),
            pending_import=False,
        ),
        id="a-conflict-sends-the-journal-value",
    ),
]


class TestMaintenancePushMergesPerField:
    """A push sends only the fields the journal changed (#1898)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", MAINTENANCE_PUSH_CASES)
    async def test_an_import_is_patched_with_the_journal_edit_only(
        self,
        case: MaintenancePushCase,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _seed_record_17_import(
            async_connection,
            title="Waxed",
            version_hash=_record_17_version(_record_17()),
            pending=False,
        )
        journal_id = await _journal_titled(async_connection, "Waxed")
        _queue_maintenance_push(
            mock_transport, 17, before=case.before, after=case.after
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert _patch_bodies(mock_transport) == [{"name": "Waxed"}]
        reference = await _record_17_reference(async_connection)
        # A field left for the pull keeps its base, so the pull reads it as
        # Snipe-IT's change rather than an edit of the journal's.
        assert reference["synced_entries"] == serialise_synced_entries(
            maintenance_merge.base_of(
                _snipeit_record_payload(_record_17_model(title="Waxed"))
            )
        )
        assert reference["pending_import"] is case.pending_import
        version = (
            await async_connection.execute(
                text("""
                    SELECT version_hash FROM sync_metadata
                    WHERE external_id = 'snipeit_maint:17'
                """)
            )
        ).scalar_one()
        assert version == _record_17_version(case.after)

    @pytest.mark.asyncio
    async def test_a_record_pushed_from_a_journal_keeps_a_snipeit_edit(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        gear_item_id = await _seed_synced_asset(async_connection, 51)
        journal_id = await _seed_maintenance_journal(
            async_connection, gear_item_id=gear_item_id, title="Retire Frayed Harness"
        )
        await _seed_push_record(
            async_connection, journal_id=journal_id, maintenance_id=9
        )
        base = maintenance_merge.base_of(
            _snipeit_record_payload(SnipeItMaintenance.model_validate(_listed(9)))
        )
        await async_connection.execute(
            text("""
                UPDATE sync_metadata SET reference_data = :reference_data
                WHERE external_id = 'snipeit_maint:9'
            """),
            {
                "reference_data": json.dumps(
                    {"synced_entries": serialise_synced_entries(base)}
                )
            },
        )
        edited = {**_listed(9), "notes": "Checked in Snipe-IT"}
        _queue_maintenance_push(
            mock_transport,
            9,
            before=edited,
            after={**edited, "title": "Retire Frayed Harness"},
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id,
            session_factory=_joined_session_factory(async_connection),
        )

        assert _patch_bodies(mock_transport) == [{"name": "Retire Frayed Harness"}]
        row = (
            await async_connection.execute(
                text("""
                    SELECT reference_data FROM sync_metadata
                    WHERE external_id = 'snipeit_maint:9'
                """)
            )
        ).one()
        # Never pulled, so nothing is left pending for a pull.
        assert "pending_import" not in json.loads(row.reference_data)


class TestMaintenancePushRecordsTheBase:
    @pytest.mark.asyncio
    async def test_a_remote_change_after_a_push_is_pulled(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        session_factory = _joined_session_factory(async_connection)
        await _seed_record_17_import(
            async_connection,
            title="Waxed again",
            version_hash=_record_17_version(_record_17()),
            pending=False,
        )
        journal_id = await _journal_titled(async_connection, "Waxed again")
        _queue_maintenance_push(
            mock_transport,
            17,
            before=_record_17(),
            after=_record_17(title="Waxed again"),
        )

        await snipeit_sync_service.reconcile_gear_maintenance(
            journal_id=journal_id, session_factory=session_factory
        )

        mock_transport.add_response(
            "/maintenances/17", json_data=_record_17(title="Waxed remotely")
        )
        await snipeit_sync_service.sync_maintenance_batch(
            maintenance_ids=[17], session_factory=session_factory
        )

        journal_data = await _updated_event_journal_data(async_connection)
        assert journal_data["title"] == "Waxed remotely"


def _on(day: str) -> dict[str, str]:
    """A Snipe-IT date field for ``day``."""
    return {"date": day, "formatted": day}


async def _pull_17(
    service: Any,
    transport: Any,
    async_connection: AsyncConnection,
    record: dict[str, Any],
) -> None:
    transport.add_response("/maintenances/17", json_data=record)
    await service.sync_maintenance_batch(
        maintenance_ids=[17],
        session_factory=_joined_session_factory(async_connection),
    )


async def _last_journal_data(async_connection: AsyncConnection) -> Any:
    """The journal data of the latest ``journal_event.updated``."""
    row = (
        await async_connection.execute(
            text("""
                SELECT event_data FROM outbox_events
                WHERE event_type = 'journal_event.updated'
                ORDER BY id DESC LIMIT 1
            """)
        )
    ).one()
    event_data = row.event_data
    if isinstance(event_data, str):
        event_data = json.loads(event_data)
    return event_data["journal_data"]


async def _set_journal_dates(
    async_connection: AsyncConnection, start: str, end: str
) -> None:
    """The journal's dates, as the backend applying an event stores them."""
    await async_connection.execute(
        text("""
            UPDATE journals
            SET event_date_range_start = :start, event_date_range_end = :end
        """),
        {"start": datetime.fromisoformat(start), "end": datetime.fromisoformat(end)},
    )


async def _update_record_17_reference(
    async_connection: AsyncConnection, **changes: Any
) -> None:
    reference = {**await _record_17_reference(async_connection), **changes}
    await async_connection.execute(
        text("""
            UPDATE sync_metadata SET reference_data = :reference_data
            WHERE external_id = 'snipeit_maint:17'
        """),
        {"reference_data": json.dumps(reference)},
    )


async def _seed_untouched_17(async_connection: AsyncConnection) -> None:
    """Imported maintenance 17, its journal untouched since, at an older version."""
    await _seed_record_17_import(
        async_connection,
        title="Rewaxed",
        version_hash="an-older-version",
        pending=False,
    )


class TestMaintenancePullKeepsUnpushedEdits:
    """A pull of an imported record keeps the journal's edits still to push (#1898)."""

    @pytest.mark.asyncio
    async def test_a_pull_keeps_a_title_edit_still_to_push(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _seed_record_17_import(
            async_connection,
            title="Waxed again",
            version_hash="an-older-version",
            pending=False,
        )

        await _pull_17(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            _record_17(notes="Edges sharpened"),
        )

        journal_data = await _last_journal_data(async_connection)
        assert (journal_data["title"], journal_data["content"]) == (
            "Waxed again",
            "Edges sharpened",
        )
        reference = await _record_17_reference(async_connection)
        # The kept title keeps its base, so the next push still sends it.
        assert reference["synced_entries"]["name"] == _record_17_keys()["name"]
        assert set(reference["queued_entries"]) == {"notes"}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("first_event_applied", [False, True])
    async def test_a_second_remote_date_is_imported(
        self,
        first_event_applied: bool,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _seed_untouched_17(async_connection)
        await _pull_17(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            _record_17(completion_date=_on("2026-09-20")),
        )
        if first_event_applied:
            await _set_journal_dates(
                async_connection,
                "2026-09-11T00:00:00+00:00",
                "2026-09-20T00:00:00+00:00",
            )

        await _pull_17(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            _record_17(completion_date=_on("2026-09-25")),
        )

        journal_data = await _last_journal_data(async_connection)
        assert journal_data["event_date_range_end"].startswith("2026-09-25")

    @pytest.mark.asyncio
    async def test_dates_split_into_an_inverted_range_keep_the_journal_s(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _seed_untouched_17(async_connection)
        await _update_record_17_reference(
            async_connection,
            synced_entries=_record_17_keys(completion_date=_on("2026-09-20")),
        )
        await _set_journal_dates(
            async_connection, "2026-09-15T00:00:00+00:00", "2026-09-20T00:00:00+00:00"
        )

        await _pull_17(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            _record_17(completion_date=_on("2026-09-12")),
        )

        journal_data = await _last_journal_data(async_connection)
        assert journal_data["event_date_range_start"].startswith("2026-09-15")
        assert journal_data["event_date_range_end"].startswith("2026-09-20")

    @pytest.mark.asyncio
    async def test_a_record_with_no_completion_moves_its_journal_s_end(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        # The import of a record with no completion ended its journal on the
        # start day, which is no edit of the journal's.
        await _seed_untouched_17(async_connection)
        await _update_record_17_reference(
            async_connection, synced_entries=_record_17_keys(completion_date=None)
        )

        await _pull_17(
            snipeit_sync_service,
            mock_transport,
            async_connection,
            _record_17(start_date=_on("2026-09-14"), completion_date=None),
        )

        journal_data = await _last_journal_data(async_connection)
        assert journal_data["event_date_range_start"].startswith("2026-09-14")
        assert journal_data["event_date_range_end"].startswith("2026-09-14")
        reference = await _record_17_reference(async_connection)
        assert "completion_date" in reference["queued_entries"]

    @pytest.mark.asyncio
    async def test_a_change_of_zone_re_anchors_the_dates(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        # Imported while the owner was in Sydney; the owner has since cleared
        # their zone, so dates are read in UTC.
        await _seed_untouched_17(async_connection)
        await _update_record_17_reference(
            async_connection, synced_zone="Australia/Sydney"
        )
        sydney_midnight = "2026-09-10T14:00:00+00:00"
        await _set_journal_dates(async_connection, sydney_midnight, sydney_midnight)

        await _pull_17(
            snipeit_sync_service, mock_transport, async_connection, _record_17()
        )

        journal_data = await _last_journal_data(async_connection)
        assert journal_data["event_date_range_start"] == "2026-09-11T00:00:00+00:00"
        assert journal_data["event_date_range_end"] == "2026-09-11T00:00:00+00:00"
        assert (await _record_17_reference(async_connection))[
            "synced_zone"
        ] == "Australia/Sydney"

        # The backend applies the event; the next pull settles the zone and
        # sends nothing more.
        utc_midnight = "2026-09-11T00:00:00+00:00"
        await _set_journal_dates(async_connection, utc_midnight, utc_midnight)
        await _pull_17(
            snipeit_sync_service, mock_transport, async_connection, _record_17()
        )

        assert await _journal_events(async_connection) == ["journal_event.updated"]
        assert (await _record_17_reference(async_connection))["synced_zone"] == "UTC"


async def _push_17(service: Any, async_connection: AsyncConnection) -> None:
    await service.reconcile_gear_maintenance(
        journal_id=await _journal_titled(async_connection, "Waxed"),
        session_factory=_joined_session_factory(async_connection),
    )


async def _push_title_while_sharpened_notes_are_queued(
    service: Any, transport: Any, async_connection: AsyncConnection
) -> dict[str, Any]:
    """Push maintenance 17's journal, retitled ``Waxed`` after a pull queued
    Snipe-IT's new notes; returns the record after the push."""
    await _seed_record_17_import(
        async_connection, title="Rewaxed", version_hash="v", pending=False
    )
    sharpened = _record_17(notes="Edges sharpened")
    await _pull_17(service, transport, async_connection, sharpened)
    # The title is edited before the backend applies the pulled notes.
    await async_connection.execute(text("UPDATE journals SET title = 'Waxed'"))
    after = {**sharpened, "title": "Waxed"}
    _queue_maintenance_push(transport, 17, before=sharpened, after=after)
    await _push_17(service, async_connection)
    return after


class TestMaintenancePushSettlesTheBase:
    """What a push records when the journal and the record already agree, or
    are still being reconciled (#1898)."""

    @pytest.mark.asyncio
    async def test_a_retry_after_the_patch_landed_settles_the_base(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _seed_record_17_import(
            async_connection, title="Waxed", version_hash="v", pending=False
        )
        mock_transport.add_response(
            "/maintenances/17", json_data=_record_17(title="Waxed"), method="GET"
        )

        await _push_17(snipeit_sync_service, async_connection)

        assert _patch_bodies(mock_transport) == []
        reference = await _record_17_reference(async_connection)
        assert reference["synced_entries"] == _record_17_keys(title="Waxed")

    @pytest.mark.asyncio
    async def test_a_push_while_a_pull_is_queued_sends_only_the_journal_edit(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _push_title_while_sharpened_notes_are_queued(
            snipeit_sync_service, mock_transport, async_connection
        )

        assert _patch_bodies(mock_transport) == [{"name": "Waxed"}]
        reference = await _record_17_reference(async_connection)
        assert reference["queued_entries"] == {}
        assert reference["pending_import"] is True

    @pytest.mark.asyncio
    async def test_a_queued_pull_applied_while_a_push_commits_loses_no_edit(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        answer = mock_transport.handle_async_request

        async def backend_applies_the_pull_after_the_patch(
            request: httpx.Request,
        ) -> httpx.Response:
            response = await answer(request)
            if request.method == "PATCH":
                await async_connection.execute(
                    text("UPDATE journals SET content = 'Edges sharpened'")
                )
            return response

        mock_transport.handle_async_request = backend_applies_the_pull_after_the_patch

        after = await _push_title_while_sharpened_notes_are_queued(
            snipeit_sync_service, mock_transport, async_connection
        )
        await _pull_17(snipeit_sync_service, mock_transport, async_connection, after)

        journal_data = await _last_journal_data(async_connection)
        assert (journal_data["title"], journal_data["content"]) == (
            "Waxed",
            "Edges sharpened",
        )
        reference = await _record_17_reference(async_connection)
        assert reference["synced_entries"] == _record_17_keys(
            title="Waxed", notes="Edges sharpened"
        )
        assert reference["queued_entries"] == {}
        assert reference["pending_import"] is False

    @pytest.mark.asyncio
    async def test_dates_are_not_pushed_while_a_zone_change_settles(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _seed_record_17_import(
            async_connection, title="Waxed", version_hash="v", pending=False
        )
        await _update_record_17_reference(
            async_connection, synced_zone="Australia/Sydney"
        )
        sydney_midnight = "2026-09-10T14:00:00+00:00"
        await _set_journal_dates(async_connection, sydney_midnight, sydney_midnight)
        _queue_maintenance_push(
            mock_transport, 17, before=_record_17(), after=_record_17(title="Waxed")
        )

        await _push_17(snipeit_sync_service, async_connection)

        assert _patch_bodies(mock_transport) == [{"name": "Waxed"}]
        assert (await _record_17_reference(async_connection))["pending_import"] is True

    @pytest.mark.asyncio
    async def test_a_record_moved_to_another_asset_is_left_for_the_pull(
        self,
        snipeit_sync_service: Any,
        mock_transport: Any,
        async_connection: AsyncConnection,
    ) -> None:
        await _seed_record_17_import(
            async_connection, title="Waxed", version_hash="v", pending=False
        )
        moved = _record_17(asset={"id": 52, "name": "Canyoneroo 30m"})
        _queue_maintenance_push(
            mock_transport, 17, before=moved, after={**moved, "title": "Waxed"}
        )

        await _push_17(snipeit_sync_service, async_connection)

        assert _patch_bodies(mock_transport) == [{"name": "Waxed"}]
        assert (await _record_17_reference(async_connection))["pending_import"] is True
