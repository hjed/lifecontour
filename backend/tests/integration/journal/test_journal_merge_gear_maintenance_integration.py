"""Merging two GEAR_MAINTENANCE journals never drops gear from a longer list."""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from core_shared.models.journals import (
    EventDateRange,
    GearItem,
    GearMaintenanceData,
    Journal,
)
from core_shared.models.journals.exceptions import JournalValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.gear_item_repository import SqlGearItemRepository
from app.core.journal.adapters.sql.gear_maintenance_data_repository import (
    SqlGearMaintenanceDataRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.services.journal_merge_service import (
    JournalMergeService,
    surviving_maintained_gear,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from tests.journal_service_factory import build_task_journal_merge_service

USER_ID = "user123"
_WHEN = datetime(2026, 3, 20, 8, 0, tzinfo=UTC)


@pytest.mark.integration
class TestMergeGearMaintenance:
    @pytest.fixture
    def merge_service(self, clean_database: AsyncConnection) -> JournalMergeService:
        return JournalMergeService(
            journal_repo=SqlJournalRepository(clean_database),
            event_publisher=OutboxEventPublisher(clean_database),
            task_merge_service=build_task_journal_merge_service(clean_database),
        )

    @pytest.fixture
    async def gear(self, clean_database: AsyncConnection) -> list[UUID]:
        repo = SqlGearItemRepository(clean_database)
        ids = []
        for name in ("Rope", "Harness", "Helmet", "Pulley"):
            saved = await repo.save(GearItem(user_id=USER_ID, name=name))
            assert saved.id is not None
            ids.append(UUID(saved.id))
        return ids

    async def _journal(self, connection: AsyncConnection, *gear_item_ids: UUID) -> int:
        """A journal; a GEAR_MAINTENANCE one when it is given gear."""
        journal = await SqlJournalRepository(connection).save(
            Journal(
                user_id=USER_ID,
                title="Check",
                content="",
                event_date_range=EventDateRange(start=_WHEN, end=_WHEN),
            )
        )
        assert journal.id is not None
        if gear_item_ids:
            await SqlGearMaintenanceDataRepository(connection).save(
                GearMaintenanceData(
                    journal_id=journal.id,
                    gear_item_ids=gear_item_ids,
                    maintenance_type="routine maintenance",
                )
            )
        return journal.id

    async def _gear_of(
        self, connection: AsyncConnection, journal_id: int
    ) -> tuple[UUID, ...]:
        stored = await SqlGearMaintenanceDataRepository(connection).find_by_journal_id(
            journal_id
        )
        assert stored is not None
        return stored.gear_item_ids

    async def test_a_longer_list_keeps_the_gear_of_both(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
    ) -> None:
        rope, harness, helmet, _ = gear
        target_id = await self._journal(clean_database, rope, harness)
        source_id = await self._journal(clean_database, helmet)

        await merge_service.merge_journals(target_id, source_id, clean_database)

        assert await self._gear_of(clean_database, target_id) == (
            rope,
            harness,
            helmet,
        )
        changed = await clean_database.execute(
            text("""
                SELECT event_data::jsonb -> 'changed_fields' FROM outbox_events
                WHERE event_type = 'JournalUpdated'
            """)
        )
        assert "journal_gear_maintenance_data_updated" in changed.scalar_one()

    @pytest.mark.parametrize("target_has_gear", [True, False])
    async def test_chosen_gear_leads_the_list_of_both(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
        target_has_gear: bool,
    ) -> None:
        rope, harness, helmet, _ = gear
        target_gear = (rope,) * target_has_gear
        target_id = await self._journal(clean_database, *target_gear)
        source_id = await self._journal(clean_database, harness, helmet)

        await merge_service.merge_journals(
            target_id, source_id, clean_database, overrides=_choosing(harness)
        )

        assert await self._gear_of(clean_database, target_id) == (
            harness,
            *target_gear,
            helmet,
        )

    @pytest.mark.parametrize("target_has_gear", [True, False])
    async def test_choosing_gear_neither_lists_first_keeps_only_that(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
        target_has_gear: bool,
    ) -> None:
        rope, harness, _, pulley = gear
        target_gear = (rope,) * target_has_gear
        target_id = await self._journal(clean_database, *target_gear)
        source_id = await self._journal(clean_database, harness)

        await merge_service.merge_journals(
            target_id, source_id, clean_database, overrides=_choosing(pulley)
        )

        assert await self._gear_of(clean_database, target_id) == (pulley,)

    async def test_sides_sharing_their_first_item_list_it_once(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
    ) -> None:
        rope, harness, helmet, _ = gear
        target_id = await self._journal(clean_database, rope, harness)
        source_id = await self._journal(clean_database, rope, helmet)

        await merge_service.merge_journals(target_id, source_id, clean_database)

        assert await self._gear_of(clean_database, target_id) == (
            rope,
            harness,
            helmet,
        )

    async def test_the_target_keeps_its_list_after_its_first_item_was_deleted(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
    ) -> None:
        rope, harness, helmet, _ = gear
        target_id = await self._journal(clean_database, rope, harness)
        source_id = await self._journal(clean_database, helmet)
        await SqlGearItemRepository(clean_database).delete(str(rope))

        await merge_service.merge_journals(target_id, source_id, clean_database)

        assert await self._gear_of(clean_database, target_id) == (harness,)

    async def _record_listed_by(
        self,
        connection: AsyncConnection,
        journal_id: int,
        maintenance_id: int,
        gear_item_id: UUID,
    ) -> None:
        await connection.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, integration_source, external_id, last_synced_at,
                     version_hash, sync_status, retry_count, reference_data,
                     created_at, updated_at)
                VALUES (:user_id, 'snipeit_maintenance', :external_id, now(), 'h',
                        'success', 0, :reference_data, now(), now())
            """),
            {
                "user_id": USER_ID,
                "external_id": f"snipeit_maint:{maintenance_id}",
                "reference_data": json.dumps(
                    {
                        "gear_item_id": str(gear_item_id),
                        "listed_by_journal_id": journal_id,
                    }
                ),
            },
        )

    async def _listings(self, connection: AsyncConnection) -> list[dict[str, Any]]:
        references = await connection.execute(
            text("""
                SELECT reference_data FROM sync_metadata
                WHERE integration_source = 'snipeit_maintenance'
                ORDER BY external_id
            """)
        )
        return [json.loads(row.reference_data) for row in references]

    async def test_gear_the_merge_drops_is_not_gear_the_user_removed(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
    ) -> None:
        """The helmet the user did remove, before the merge."""
        rope, harness, helmet, _ = gear
        target_id = await self._journal(clean_database, rope)
        source_id = await self._journal(clean_database, harness)
        await self._record_listed_by(clean_database, target_id, 8, rope)
        await self._record_listed_by(clean_database, target_id, 9, helmet)

        await merge_service.merge_journals(
            target_id, source_id, clean_database, overrides=_choosing(harness)
        )

        assert await self._gear_of(clean_database, target_id) == (harness,)
        assert await self._listings(clean_database) == [
            {"gear_item_id": str(rope)},
            {"gear_item_id": str(helmet), "listed_by_journal_id": target_id},
        ]

    @pytest.mark.parametrize("target_has_gear", [True, False])
    async def test_gear_the_merge_keeps_is_gear_the_merged_journal_listed(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
        target_has_gear: bool,
    ) -> None:
        """So it can be removed before the worker has next seen the journal."""
        rope, harness, helmet, axe = gear
        target_id = await self._journal(
            clean_database, *(rope, harness) * target_has_gear
        )
        source_id = await self._journal(clean_database, helmet)
        await self._record_listed_by(clean_database, source_id, 8, helmet)
        await self._record_listed_by(clean_database, source_id, 9, axe)

        await merge_service.merge_journals(target_id, source_id, clean_database)

        assert await self._listings(clean_database) == [
            {"gear_item_id": str(helmet), "listed_by_journal_id": target_id},
            {"gear_item_id": str(axe), "listed_by_journal_id": source_id},
        ]

    async def test_choosing_no_gear_is_refused(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
    ) -> None:
        target_id = await self._journal(clean_database, gear[0])
        source_id = await self._journal(clean_database, gear[1])

        with pytest.raises(JournalValidationError, match="gear_item_id"):
            await merge_service.merge_journals(
                target_id, source_id, clean_database, overrides=_choosing(None)
            )

    async def test_choosing_gear_the_user_does_not_have_is_refused(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
    ) -> None:
        target_id = await self._journal(clean_database, gear[0])
        source_id = await self._journal(clean_database, gear[1])

        with pytest.raises(JournalValidationError, match="Unknown gear item"):
            await merge_service.merge_journals(
                target_id, source_id, clean_database, overrides=_choosing(uuid4())
            )

    @pytest.mark.parametrize("source_has_gear", [True, False])
    async def test_choosing_a_whole_list_is_refused(
        self,
        merge_service: JournalMergeService,
        gear: list[UUID],
        clean_database: AsyncConnection,
        source_has_gear: bool,
    ) -> None:
        """Accepting the override without applying it would lose gear unnoticed."""
        target_id = await self._journal(clean_database, gear[0])
        source_id = await self._journal(clean_database, *((gear[1],) * source_has_gear))

        with pytest.raises(JournalValidationError, match="gear_item_ids"):
            await merge_service.merge_journals(
                target_id,
                source_id,
                clean_database,
                overrides={
                    "type_data": {"gear_maintenance": {"gear_item_ids": [str(gear[1])]}}
                },
            )


class TestSurvivingMaintainedGear:
    """The gear a merged maintenance entry lists."""

    ROPE, HARNESS, HELMET = uuid4(), uuid4(), uuid4()

    def test_an_item_both_sides_list_appears_once(self) -> None:
        assert surviving_maintained_gear(
            (self.ROPE,), (self.ROPE, self.HARNESS), source_wins=True, chosen=None
        ) == (self.ROPE, self.HARNESS)

    def test_a_side_without_gear_gives_way(self) -> None:
        assert surviving_maintained_gear(
            (self.ROPE,), (), source_wins=True, chosen=None
        ) == (self.ROPE,)

    def test_the_survivors_gear_comes_before_the_others(self) -> None:
        assert surviving_maintained_gear(
            (self.ROPE, self.HELMET),
            (self.ROPE, self.HARNESS),
            source_wins=True,
            chosen=self.ROPE,
        ) == (self.ROPE, self.HARNESS, self.HELMET)


def _choosing(gear_item_id: UUID | None) -> dict[str, Any]:
    return {
        "type_data": {
            "gear_maintenance": {"gear_item_id": gear_item_id and str(gear_item_id)}
        }
    }
