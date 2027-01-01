"""Integration tests for SqlGearMaintenanceDataRepository."""

import dataclasses
from datetime import UTC, datetime
from uuid import UUID

import pytest
import pytest_asyncio
from core_shared.models.journals import (
    EventDateRange,
    GearItem,
    GearMaintenanceData,
    Journal,
    OutdoorActivitySubtype,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.gear_item_repository import SqlGearItemRepository
from app.core.journal.adapters.sql.gear_maintenance_data_repository import (
    SqlGearMaintenanceDataRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository


@pytest_asyncio.fixture
async def gear_maintenance_repository(
    async_connection: AsyncConnection,
) -> SqlGearMaintenanceDataRepository:
    """Create a gear maintenance data repository for testing."""
    return SqlGearMaintenanceDataRepository(async_connection)


@pytest_asyncio.fixture
async def gear_item_repository(
    async_connection: AsyncConnection,
) -> SqlGearItemRepository:
    """Create a gear item repository for testing."""
    return SqlGearItemRepository(async_connection)


@pytest_asyncio.fixture
async def journal_repository(
    async_connection: AsyncConnection,
) -> SqlJournalRepository:
    """Create a journal repository for testing."""
    return SqlJournalRepository(async_connection)


@pytest_asyncio.fixture
async def test_journal(
    journal_repository: SqlJournalRepository,
) -> Journal:
    """Create a test journal."""
    now = datetime.now(UTC)
    journal = Journal(
        user_id="test-user-123",
        title="Gear Maintenance",
        content="Inspected harness",
        event_date_range=EventDateRange(
            start=now,
            end=now,
        ),
    )
    return await journal_repository.save(journal)


@pytest_asyncio.fixture
async def test_gear_item(
    gear_item_repository: SqlGearItemRepository,
) -> GearItem:
    """Create a test gear item."""
    gear_item = GearItem(
        user_id="test-user-123",
        name="Test Harness",
        model="Altitude",
        manufacturer="Petzl",
    )
    return await gear_item_repository.save(gear_item)


@pytest_asyncio.fixture
async def gear(gear_item_repository: SqlGearItemRepository) -> list[UUID]:
    """A rope, a harness and a helmet."""
    ids = []
    for name in ("Rope", "Harness", "Helmet"):
        saved = await gear_item_repository.save(
            GearItem(user_id="test-user-123", name=name)
        )
        assert saved.id is not None
        ids.append(UUID(saved.id))
    return ids


@pytest.mark.integration
class TestSqlGearMaintenanceDataRepository:
    """Integration tests for SqlGearMaintenanceDataRepository."""

    async def test_save_and_find(
        self,
        gear_maintenance_repository: SqlGearMaintenanceDataRepository,
        test_journal: Journal,
        test_gear_item: GearItem,
    ) -> None:
        """Test saving and finding gear maintenance data."""
        journal_id = test_journal.id
        gear_item_id = test_gear_item.id
        assert journal_id is not None
        assert gear_item_id is not None
        gear_item_uuid = UUID(gear_item_id)

        data = GearMaintenanceData(
            journal_id=journal_id,
            gear_item_ids=(gear_item_uuid,),
            maintenance_type="routine inspection",
            activity_types=[
                OutdoorActivitySubtype.CANYONING.value,
                OutdoorActivitySubtype.CLIMBING.value,
            ],
            retirement_reason=None,
        )

        # Save data
        saved_data = await gear_maintenance_repository.save(data)

        assert saved_data.journal_id == journal_id
        assert saved_data.gear_item_id == gear_item_uuid
        assert saved_data.maintenance_type == "routine inspection"
        assert saved_data.activity_types == ["canyoning", "climbing"]
        assert saved_data.retirement_reason is None
        assert saved_data.created_at is not None
        assert saved_data.updated_at is not None

        # Find data
        found_data = await gear_maintenance_repository.find_by_journal_id(journal_id)
        assert found_data is not None
        assert found_data.journal_id == journal_id
        assert found_data.gear_item_id == gear_item_uuid
        assert found_data.maintenance_type == "routine inspection"
        assert found_data.activity_types == ["canyoning", "climbing"]
        assert found_data.retirement_reason is None

    async def test_save_updates_existing(
        self,
        gear_maintenance_repository: SqlGearMaintenanceDataRepository,
        test_journal: Journal,
        test_gear_item: GearItem,
    ) -> None:
        """Test saving updates existing gear maintenance data."""
        journal_id = test_journal.id
        gear_item_id = test_gear_item.id
        assert journal_id is not None
        assert gear_item_id is not None
        gear_item_uuid = UUID(gear_item_id)

        # Initial save
        data = GearMaintenanceData(
            journal_id=journal_id,
            gear_item_ids=(gear_item_uuid,),
            maintenance_type="routine maintenance",
            activity_types=[],
        )
        await gear_maintenance_repository.save(data)

        # Update data
        data = dataclasses.replace(
            data,
            maintenance_type="retiring gear",
            retirement_reason="Too worn out",
            activity_types=["caving"],
        )
        updated_data = await gear_maintenance_repository.save(data)

        assert updated_data.maintenance_type == "retiring gear"
        assert updated_data.retirement_reason == "Too worn out"
        assert updated_data.activity_types == ["caving"]

        # Verify update persisted
        found_data = await gear_maintenance_repository.find_by_journal_id(journal_id)
        assert found_data is not None
        assert found_data.maintenance_type == "retiring gear"
        assert found_data.retirement_reason == "Too worn out"
        assert found_data.activity_types == ["caving"]

    async def test_find_returns_none_if_not_found(
        self, gear_maintenance_repository: SqlGearMaintenanceDataRepository
    ) -> None:
        """Test finding non-existent data returns None."""
        found_data = await gear_maintenance_repository.find_by_journal_id(99999)
        assert found_data is None

    async def test_delete(
        self,
        gear_maintenance_repository: SqlGearMaintenanceDataRepository,
        test_journal: Journal,
        test_gear_item: GearItem,
    ) -> None:
        """Test deleting gear maintenance data."""
        journal_id = test_journal.id
        gear_item_id = test_gear_item.id
        assert journal_id is not None
        assert gear_item_id is not None
        gear_item_uuid = UUID(gear_item_id)

        # Initial save
        data = GearMaintenanceData(
            journal_id=journal_id,
            gear_item_ids=(gear_item_uuid,),
            maintenance_type="routine inspection",
        )
        await gear_maintenance_repository.save(data)

        # Delete data
        await gear_maintenance_repository.delete(journal_id)

        # Verify deleted
        found_data = await gear_maintenance_repository.find_by_journal_id(journal_id)
        assert found_data is None

    async def test_cascade_delete_with_journal(
        self,
        gear_maintenance_repository: SqlGearMaintenanceDataRepository,
        journal_repository: SqlJournalRepository,
        test_journal: Journal,
        test_gear_item: GearItem,
    ) -> None:
        """Test that deleting a journal cascade deletes gear maintenance data."""
        journal_id = test_journal.id
        gear_item_id = test_gear_item.id
        assert journal_id is not None
        assert gear_item_id is not None
        gear_item_uuid = UUID(gear_item_id)

        # Initial save
        data = GearMaintenanceData(
            journal_id=journal_id,
            gear_item_ids=(gear_item_uuid,),
            maintenance_type="routine inspection",
        )
        await gear_maintenance_repository.save(data)

        # Delete journal
        await journal_repository.delete(journal_id)

        # Verify deleted
        found_data = await gear_maintenance_repository.find_by_journal_id(journal_id)
        assert found_data is None

    async def test_items_keep_their_order_and_are_replaced_as_a_list(
        self,
        gear_maintenance_repository: SqlGearMaintenanceDataRepository,
        test_journal: Journal,
        gear: list[UUID],
        async_connection: AsyncConnection,
    ) -> None:
        rope, harness, helmet = gear
        data = GearMaintenanceData(
            journal_id=test_journal.id,
            gear_item_ids=(helmet, rope),
            maintenance_type="routine inspection",
        )
        saved = await gear_maintenance_repository.save(data)
        assert saved.gear_item_ids == (helmet, rope)

        await gear_maintenance_repository.save(
            dataclasses.replace(data, gear_item_ids=(rope, harness))
        )

        assert test_journal.id is not None
        found = await gear_maintenance_repository.find_by_journal_id(test_journal.id)
        assert found is not None
        assert found.gear_item_ids == (rope, harness)
        assert await _mirrored_gear_item(async_connection, test_journal.id) == rope

    @pytest.mark.parametrize("deleted", [0, 1])
    async def test_deleting_a_gear_item_keeps_the_entry_and_its_other_items(
        self,
        gear_maintenance_repository: SqlGearMaintenanceDataRepository,
        gear_item_repository: SqlGearItemRepository,
        test_journal: Journal,
        gear: list[UUID],
        deleted: int,
    ) -> None:
        listed = (gear[0], gear[1])
        await gear_maintenance_repository.save(
            GearMaintenanceData(
                journal_id=test_journal.id,
                gear_item_ids=listed,
                maintenance_type="routine inspection",
            )
        )

        await gear_item_repository.delete(str(listed[deleted]))

        assert test_journal.id is not None
        found = await gear_maintenance_repository.find_by_journal_id(test_journal.id)
        assert found is not None
        assert found.gear_item_ids == (listed[1 - deleted],)

    async def test_deleting_the_only_gear_item_leaves_an_empty_entry(
        self,
        gear_maintenance_repository: SqlGearMaintenanceDataRepository,
        gear_item_repository: SqlGearItemRepository,
        test_journal: Journal,
        gear: list[UUID],
    ) -> None:
        await gear_maintenance_repository.save(
            GearMaintenanceData(
                journal_id=test_journal.id,
                gear_item_ids=(gear[0],),
                maintenance_type="routine inspection",
            )
        )

        await gear_item_repository.delete(str(gear[0]))

        assert test_journal.id is not None
        found = await gear_maintenance_repository.find_by_journal_id(test_journal.id)
        assert found is not None
        assert found.gear_item_ids == ()
        assert found.maintenance_type == "routine inspection"


async def _mirrored_gear_item(
    connection: AsyncConnection, journal_id: int
) -> UUID | None:
    """The entry's own ``gear_item_id``, which a worker not yet upgraded reads."""
    result = await connection.execute(
        text(
            "SELECT gear_item_id FROM journal_gear_maintenance_data "
            "WHERE journal_id = :journal_id"
        ),
        {"journal_id": journal_id},
    )
    gear_item_id: UUID | None = result.scalar_one()
    return gear_item_id
