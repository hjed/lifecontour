"""A bulk maintenance in Snipe-IT, one record per asset, is imported as one journal."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from core_shared.integration_constants import SyntheticCalendar, synthetic_calendar_id
from core_shared.models.outbox import OutboxEvent
from core_shared.repositories.maintenance_record_repository import (
    MaintenanceRecordRepository,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.integrations.maintenance_batch import MaintenanceBatchBusyError
from app.core.journal.adapters.sql.gear_maintenance_data_repository import (
    SqlGearMaintenanceDataRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.services.journal_merge_service import JournalMergeService
from app.core.journal.services.journal_patch import JournalPatch
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import unit_of_work
from tests.integration.concurrency_helpers import overlap
from tests.integration.core.integrations.journal_sync_seeding import (
    USER_ID,
    build_processor,
)
from tests.integration.core.integrations.test_snipeit_maintenance_sync_processor import (
    _create_gear_item,
    _listed_gear,
    _maintenance_event,
    _send,
)
from tests.integration.journal.committed_journal import journal_service_on
from tests.journal_service_factory import build_task_journal_merge_service

BATCH = "batch-a"


def _record(
    gear_item_id: str,
    maintenance_id: int,
    *,
    batch_key: str | None = BATCH,
    user_id: str = USER_ID,
) -> OutboxEvent:
    """The event of one record of a bulk, as the worker sends it."""
    event = _maintenance_event(gear_item_id, maintenance_id, user_id=user_id)
    event_data: dict[str, Any] = event.event_data  # type: ignore[assignment]
    if batch_key is not None:
        event_data["journal_data"]["gear_maintenance_data"]["batch_key"] = batch_key
    return event


async def _import(connection: AsyncConnection, event: OutboxEvent) -> dict[str, Any]:
    return await _send(build_processor(connection), connection, event)


async def _holdings(
    connection: AsyncConnection, journal_id: int, *, user_id: str = USER_ID
) -> list[tuple[str, str]]:
    records = await MaintenanceRecordRepository(connection).list_journal_records(
        journal_id,
        user_id=user_id,
        calendar_id=synthetic_calendar_id(
            SyntheticCalendar.SNIPEIT_MAINTENANCE, user_id
        ),
    )
    return [(record.external_id, record.held_as) for record in records]


async def _merge(
    connection: AsyncConnection, target_id: int, source_id: int, user_id: str = USER_ID
) -> None:
    publisher = OutboxEventPublisher(connection)
    await JournalMergeService(
        journal_repo=SqlJournalRepository(connection),
        event_publisher=publisher,
        task_merge_service=build_task_journal_merge_service(
            connection, event_publisher=publisher
        ),
    ).merge_journals(target_id, source_id, transaction=connection)


@pytest.mark.integration
class TestABulkMaintenanceIsOneJournal:
    async def test_each_record_adds_its_gear_to_the_first_ones_journal(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(3)]

        results = [
            await _import(async_connection, _record(item, 74 + index))
            for index, item in enumerate(gear)
        ]

        journal_id = results[0]["journal_id"]
        assert [r["journal_id"] for r in results] == [journal_id] * 3
        assert await _listed_gear(async_connection, journal_id) == gear
        assert await _holdings(async_connection, journal_id) == [
            ("snipeit_maint:74", "link"),
            ("snipeit_maint:75", "alias"),
            ("snipeit_maint:76", "alias"),
        ]

    async def test_a_joined_record_remembers_its_gear_item(
        self, async_connection: AsyncConnection
    ) -> None:
        """What later tells an item the user removed from a record that moved."""
        gear = [await _create_gear_item(async_connection) for _ in range(2)]
        first = await _import(async_connection, _record(gear[0], 74))

        await _import(async_connection, _record(gear[1], 75))

        assert await _reference(async_connection, 75) == {
            "gear_item_id": gear[1],
            "listed_by_journal_id": first["journal_id"],
            "followed_journal_id": first["journal_id"],
        }

    async def test_the_added_gear_is_announced_as_a_snipeit_change(
        self, async_connection: AsyncConnection
    ) -> None:
        """The worker ignores its own source, so the gear is not pushed back."""
        gear = [await _create_gear_item(async_connection) for _ in range(2)]
        first = await _import(async_connection, _record(gear[0], 74))

        await _import(async_connection, _record(gear[1], 75))

        event = await async_connection.scalar(
            text("""
                SELECT event_data FROM outbox_events
                WHERE event_type = 'JournalUpdated' AND aggregate_id = :journal_id
            """),
            {"journal_id": first["journal_id"]},
        )
        announced = json.loads(event)
        assert announced["changed_by"] == "snipeit_maintenance"
        assert announced["changed_fields"] == {
            "gear_item_ids": [gear[0], ", ".join(gear)]
        }

    async def test_the_journals_own_edits_survive_a_later_record(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(2)]
        first = await _import(async_connection, _record(gear[0], 74))
        await async_connection.execute(
            text("UPDATE journals SET title = 'Autumn check' WHERE id = :id"),
            {"id": first["journal_id"]},
        )

        await _import(async_connection, _record(gear[1], 75))

        journal = await SqlJournalRepository(async_connection).find_by_id(
            first["journal_id"]
        )
        assert journal is not None
        assert journal.title == "Autumn check"

    async def test_a_redelivered_record_changes_nothing(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(2)]
        first = await _import(async_connection, _record(gear[0], 74))
        await _import(async_connection, _record(gear[1], 75))

        again = await _import(async_connection, _record(gear[1], 75))

        assert (again["status"], again["reason"]) == ("skipped", "merged_alias")
        assert await _listed_gear(async_connection, first["journal_id"]) == gear

    async def test_a_second_record_of_the_same_asset_gets_its_own_journal(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(2)]
        first = await _import(async_connection, _record(gear[0], 74))

        second = await _import(async_connection, _record(gear[0], 75))
        third = await _import(async_connection, _record(gear[1], 76))

        assert second["journal_id"] != first["journal_id"]
        assert third["journal_id"] == first["journal_id"]

    @pytest.mark.parametrize("batch_key", [None, "batch-b"])
    async def test_a_record_of_no_or_another_bulk_gets_its_own_journal(
        self, async_connection: AsyncConnection, batch_key: str | None
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(2)]
        first = await _import(async_connection, _record(gear[0], 74))

        other = await _import(
            async_connection, _record(gear[1], 75, batch_key=batch_key)
        )

        assert other["journal_id"] != first["journal_id"]

    async def test_another_users_identical_record_gets_its_own_journal(
        self, async_connection: AsyncConnection
    ) -> None:
        mine = await _create_gear_item(async_connection)
        theirs = await _create_gear_item(async_connection, "other-user")
        first = await _import(async_connection, _record(mine, 74))

        other = await _import(
            async_connection, _record(theirs, 75, user_id="other-user")
        )

        assert other["journal_id"] != first["journal_id"]

    async def test_a_journal_no_longer_about_maintenance_is_not_joined(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(3)]
        first = await _import(async_connection, _record(gear[0], 74))
        await SqlGearMaintenanceDataRepository(async_connection).delete(
            first["journal_id"]
        )

        second = await _import(async_connection, _record(gear[1], 75))
        third = await _import(async_connection, _record(gear[2], 76))

        assert second["journal_id"] != first["journal_id"]
        assert third["journal_id"] == second["journal_id"]

    async def test_a_late_record_joins_the_journal_a_merge_kept(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(3)]
        absorbed = await _import(async_connection, _record(gear[0], 74))
        kept = await _import(async_connection, _record(gear[1], 80, batch_key="b"))
        await _merge(async_connection, kept["journal_id"], absorbed["journal_id"])

        late = await _import(async_connection, _record(gear[2], 75))

        assert late["journal_id"] == kept["journal_id"]
        assert await _listed_gear(async_connection, kept["journal_id"]) == [
            gear[1],
            gear[0],
            gear[2],
        ]

    async def test_a_late_record_joins_after_the_first_one_was_deleted(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(3)]
        first = await _import(async_connection, _record(gear[0], 74))
        await _import(async_connection, _record(gear[1], 75))
        await MaintenanceRecordRepository(async_connection).release_record(
            "snipeit_maint:74",
            user_id=USER_ID,
            calendar_id=synthetic_calendar_id(
                SyntheticCalendar.SNIPEIT_MAINTENANCE, USER_ID
            ),
        )

        late = await _import(async_connection, _record(gear[2], 76))

        assert late["journal_id"] == first["journal_id"]

    async def test_a_bulk_is_still_found_once_its_record_becomes_the_link(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(3)]
        kept = await _import(async_connection, _record(gear[0], 80, batch_key=None))
        absorbed = await _import(async_connection, _record(gear[1], 74))
        await _merge(async_connection, kept["journal_id"], absorbed["journal_id"])
        await MaintenanceRecordRepository(async_connection).release_record(
            "snipeit_maint:80",
            user_id=USER_ID,
            calendar_id=synthetic_calendar_id(
                SyntheticCalendar.SNIPEIT_MAINTENANCE, USER_ID
            ),
        )

        late = await _import(async_connection, _record(gear[2], 75))

        assert await _holdings(async_connection, kept["journal_id"]) == [
            ("snipeit_maint:74", "link"),
            ("snipeit_maint:75", "alias"),
        ]
        assert late["journal_id"] == kept["journal_id"]

    async def test_a_second_bulk_is_still_found_once_its_record_becomes_the_link(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(3)]
        kept = await _import(async_connection, _record(gear[0], 80, batch_key="b"))
        absorbed = await _import(async_connection, _record(gear[1], 74))
        await _merge(async_connection, kept["journal_id"], absorbed["journal_id"])
        await MaintenanceRecordRepository(async_connection).release_record(
            "snipeit_maint:80",
            user_id=USER_ID,
            calendar_id=synthetic_calendar_id(
                SyntheticCalendar.SNIPEIT_MAINTENANCE, USER_ID
            ),
        )

        late = await _import(async_connection, _record(gear[2], 75))

        assert late["journal_id"] == kept["journal_id"]

    async def test_a_record_joining_a_merged_journal_keeps_its_own_details(
        self, async_connection: AsyncConnection
    ) -> None:
        """Unfollowed, its first push only notes how it differs, as for 74."""
        gear = [await _create_gear_item(async_connection) for _ in range(3)]
        kept = await _import(async_connection, _record(gear[0], 80, batch_key="b"))
        absorbed = await _import(async_connection, _record(gear[1], 74))
        await _merge(async_connection, kept["journal_id"], absorbed["journal_id"])

        await _import(async_connection, _record(gear[2], 75))

        assert "followed_journal_id" not in await _reference(async_connection, 75)

    async def test_a_record_changed_in_snipeit_leaves_its_bulk(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(3)]
        first = await _import(async_connection, _record(gear[0], 74))
        changed = _record(gear[0], 74, batch_key="b")
        changed.event_data["existing_journal_id"] = first["journal_id"]
        await _import(async_connection, changed)

        like_before = await _import(async_connection, _record(gear[1], 75))
        like_now = await _import(async_connection, _record(gear[2], 76, batch_key="b"))

        assert like_before["journal_id"] != first["journal_id"]
        assert like_now["journal_id"] == first["journal_id"]

    async def test_a_record_dated_again_takes_in_its_bulk(
        self, async_connection: AsyncConnection
    ) -> None:
        gear = [await _create_gear_item(async_connection) for _ in range(2)]
        first = await _import(async_connection, _record(gear[0], 74))
        for batch_key in (None, "b"):
            changed = _record(gear[0], 74, batch_key=batch_key)
            maintenance = changed.event_data["journal_data"]["gear_maintenance_data"]
            maintenance["batch_key"] = batch_key
            changed.event_data["existing_journal_id"] = first["journal_id"]
            await _import(async_connection, changed)

        later = await _import(async_connection, _record(gear[1], 75, batch_key="b"))

        assert later["journal_id"] == first["journal_id"]

    async def test_an_update_gives_no_key_to_a_journal_without_one(
        self, async_connection: AsyncConnection
    ) -> None:
        """One of a second, identical maintenance, or from before bulks were known."""
        gear = [await _create_gear_item(async_connection) for _ in range(2)]
        first = await _import(async_connection, _record(gear[0], 74, batch_key=None))
        await _import(async_connection, _record(gear[0], 74))

        other = await _import(async_connection, _record(gear[1], 75))

        assert other["journal_id"] != first["journal_id"]


async def _reference(connection: AsyncConnection, maintenance_id: int) -> Any:
    """What the record's sync row notes about it."""
    return await connection.scalar(
        text("""
            SELECT reference_data::jsonb FROM sync_metadata
            WHERE external_id = :external_id AND user_id = :user_id
        """),
        {"external_id": f"snipeit_maint:{maintenance_id}", "user_id": USER_ID},
    )


@dataclass(frozen=True)
class Bulk:
    user_id: str
    gear: list[str]


@asynccontextmanager
async def _committed_gear(async_engine: AsyncEngine) -> AsyncIterator[Bulk]:
    """Gear of a one-off owner, really committed, for two connections to see."""
    user_id = f"race-{uuid4()}"
    async with async_engine.connect() as setup:
        gear = [await _create_gear_item(setup, user_id) for _ in range(3)]
        last_event = await setup.scalar(
            text("SELECT COALESCE(max(id), 0) FROM outbox_events")
        )
        await setup.commit()
    try:
        yield Bulk(user_id, gear)
    finally:
        async with async_engine.connect() as cleanup:
            for statement in (
                "DELETE FROM outbox_events WHERE id > :last_event",
                "DELETE FROM journals WHERE user_id = :u",
                "DELETE FROM sync_metadata WHERE user_id = :u",
                "DELETE FROM gear_items WHERE user_id = :u",
                "DELETE FROM calendars WHERE user_id = :u",
            ):
                await cleanup.execute(
                    text(statement), {"u": user_id, "last_event": last_event}
                )
            await cleanup.commit()


async def _process(connection: AsyncConnection, event: OutboxEvent) -> dict[str, Any]:
    """Process an event as the stream consumer does: one unit of work."""
    async with unit_of_work(connection):
        return await _import(connection, event)


async def _deliver(async_engine: AsyncEngine, event: OutboxEvent) -> dict[str, Any]:
    async with async_engine.connect() as connection:
        return await _process(connection, event)


@pytest.mark.integration
class TestRecordsOfABulkArrivingAtOnce:
    async def test_two_first_records_still_make_one_journal(
        self, async_engine: AsyncEngine
    ) -> None:
        async with _committed_gear(async_engine) as bulk:
            one, two = (
                _record(item, 74 + index, user_id=bulk.user_id)
                for index, item in enumerate(bulk.gear[:2])
            )
            results: list[dict[str, Any]] = []

            async def first(connection: AsyncConnection) -> None:
                results.append(await _import(connection, one))

            async def second(connection: AsyncConnection) -> None:
                results.append(await _process(connection, two))

            await overlap(async_engine, first, second)

            assert results[0]["journal_id"] == results[1]["journal_id"]

    async def test_two_later_records_both_join(self, async_engine: AsyncEngine) -> None:
        async with _committed_gear(async_engine) as bulk:
            events = [
                _record(item, 74 + index, user_id=bulk.user_id)
                for index, item in enumerate(bulk.gear)
            ]
            journal_id = (await _deliver(async_engine, events[0]))["journal_id"]

            async def second(connection: AsyncConnection) -> None:
                await _import(connection, events[1])

            async def third(connection: AsyncConnection) -> None:
                await _process(connection, events[2])

            await overlap(async_engine, second, third)

            async with async_engine.connect() as check:
                assert await _listed_gear(check, journal_id) == bulk.gear

    async def test_a_record_joins_the_survivor_of_a_merge_it_overlapped(
        self, async_engine: AsyncEngine
    ) -> None:
        async with _committed_gear(async_engine) as bulk:
            absorbed = await _deliver(
                async_engine, _record(bulk.gear[0], 74, user_id=bulk.user_id)
            )
            kept = await _deliver(
                async_engine,
                _record(bulk.gear[1], 80, batch_key="b", user_id=bulk.user_id),
            )
            late = _record(bulk.gear[2], 75, user_id=bulk.user_id)

            async def merge(connection: AsyncConnection) -> None:
                await _merge(connection, kept["journal_id"], absorbed["journal_id"])

            async def join(connection: AsyncConnection) -> None:
                with pytest.raises(MaintenanceBatchBusyError):
                    await _process(connection, late)

            await overlap(async_engine, merge, join)
            retried = await _deliver(async_engine, late)

            assert retried["journal_id"] == kept["journal_id"]

    async def test_gear_the_user_is_adding_is_kept_beside_the_joined_item(
        self, async_engine: AsyncEngine
    ) -> None:
        async with _committed_gear(async_engine) as bulk:
            journal_id = (
                await _deliver(
                    async_engine, _record(bulk.gear[0], 74, user_id=bulk.user_id)
                )
            )["journal_id"]

            async def add_by_hand(connection: AsyncConnection) -> None:
                await SqlJournalRepository(connection).touch(journal_id)
                await SqlGearMaintenanceDataRepository(connection).replace_gear_items(
                    journal_id, (UUID(bulk.gear[0]), UUID(bulk.gear[1]))
                )

            async def join(connection: AsyncConnection) -> None:
                await _process(
                    connection, _record(bulk.gear[2], 75, user_id=bulk.user_id)
                )

            await overlap(async_engine, add_by_hand, join)

            async with async_engine.connect() as check:
                assert await _listed_gear(check, journal_id) == bulk.gear


async def _announced_by(async_engine: AsyncEngine, journal_id: int) -> list[str]:
    """Who each change of the journal's gear was announced as made by."""
    async with async_engine.connect() as check:
        events = await check.execute(
            text("""
                SELECT event_data FROM outbox_events
                WHERE event_type = 'JournalUpdated' AND aggregate_id = :journal_id
                ORDER BY id
            """),
            {"journal_id": journal_id},
        )
        announced = [json.loads(event) for event in events.scalars()]
    return [
        e["changed_by"] for e in announced if "gear_item_ids" in e["changed_fields"]
    ]


@pytest.mark.integration
class TestTheJournalStillFollowsItsFirstRecord:
    """Committed for real: edits are told from syncs by when each was made."""

    async def _renamed_in_snipeit(
        self, async_engine: AsyncEngine, bulk: Bulk, journal_id: int
    ) -> str:
        """The journal's title once record 74 is given another in Snipe-IT."""
        renamed = _maintenance_event(
            bulk.gear[0],
            74,
            title="Renamed in Snipe-IT",
            existing_journal_id=journal_id,
            user_id=bulk.user_id,
        )
        await _deliver(async_engine, renamed)
        async with async_engine.connect() as check:
            journal = await SqlJournalRepository(check).find_by_id(journal_id)
        assert journal is not None
        return journal.title

    async def test_a_joined_record_does_not_read_as_an_edit(
        self, async_engine: AsyncEngine
    ) -> None:
        async with _committed_gear(async_engine) as bulk:
            first, second = (
                _record(item, 74 + index, user_id=bulk.user_id)
                for index, item in enumerate(bulk.gear[:2])
            )
            journal_id = (await _deliver(async_engine, first))["journal_id"]
            await _deliver(async_engine, second)

            title = await self._renamed_in_snipeit(async_engine, bulk, journal_id)

            assert title == "Renamed in Snipe-IT"
            assert await _announced_by(async_engine, journal_id) == [
                "snipeit_maintenance"
            ]

    async def test_an_edit_before_a_record_joins_is_kept_and_sent_to_it(
        self, async_engine: AsyncEngine
    ) -> None:
        """The worker acts on no change announced as its own."""
        async with _committed_gear(async_engine) as bulk:
            first, second = (
                _record(item, 74 + index, user_id=bulk.user_id)
                for index, item in enumerate(bulk.gear[:2])
            )
            journal_id = (await _deliver(async_engine, first))["journal_id"]
            async with async_engine.connect() as edit:
                await journal_service_on(edit).patch_journal(
                    journal_id, JournalPatch(title="Autumn check"), edit
                )
            await _deliver(async_engine, second)

            title = await self._renamed_in_snipeit(async_engine, bulk, journal_id)

            assert title == "Autumn check"
            assert await _announced_by(async_engine, journal_id) == ["system"]
