"""Integration tests for Snipe-IT maintenance events in JournalOutboxEventProcessor.

The Snipe-IT worker tells an imported maintenance journal apart from one a
user wrote by the external event link this processor records on the synthetic
maintenance calendar. Without that link the worker would push the import back to
Snipe-IT as a new record, so these tests pin the link as a contract.
"""

import dataclasses
import json
import uuid
from datetime import UTC, datetime, time
from typing import Any

import pytest
from core_shared.integration_constants import SyntheticCalendar, synthetic_calendar_id
from core_shared.models.journals import Calendar, CalendarInfo
from core_shared.models.outbox import OutboxEvent
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.integrations.journal_outbox_event_processor import (
    JournalOutboxEventProcessingError,
    JournalOutboxEventProcessor,
)
from app.core.journal.adapters.sql.calendar_info_repository import (
    SqlCalendarInfoRepository,
)
from app.core.journal.adapters.sql.calendar_repository import SqlCalendarRepository
from app.core.journal.adapters.sql.gear_maintenance_data_repository import (
    SqlGearMaintenanceDataRepository,
)
from tests.integration.core.integrations.journal_sync_seeding import (
    USER_ID,
    build_processor,
)

# The calendar the Snipe-IT worker imports ``USER_ID``'s maintenances into.
SNIPEIT_MAINTENANCE_CALENDAR_ID = synthetic_calendar_id(
    SyntheticCalendar.SNIPEIT_MAINTENANCE, USER_ID
)
OTHER_USER_ID = "other-user-456"


async def _create_gear_item(connection: AsyncConnection, user_id: str = USER_ID) -> str:
    result = await connection.execute(
        text(
            """
            INSERT INTO gear_items (name, user_id)
            VALUES ('Canyoneroo 50m', :user_id)
            RETURNING id
            """
        ),
        {"user_id": user_id},
    )
    return str(result.scalar_one())


def _maintenance_event(
    gear_item_id: str,
    maintenance_id: int,
    *,
    maintenance_type: str = "routine maintenance",
    existing_journal_id: int | None = None,
    title: str = "Split Canyoneroo 50 -> 34 + 15",
    version_hash: str | None = None,
    user_id: str = USER_ID,
    previous_gear_item_id: str | None = None,
) -> OutboxEvent:
    """A ``journal_event.created``/``.updated`` shaped like the Snipe-IT worker's payload.

    The worker sends only what Snipe-IT records: no ``activity_types`` and no
    ``retirement_reason``.
    """
    sync_action = "created" if existing_journal_id is None else "updated"
    event_data: dict[str, Any] = {
        "integration_source": "snipeit_maintenance",
        "external_event_id": f"snipeit_maint:{maintenance_id}",
        "calendar_id": synthetic_calendar_id(
            SyntheticCalendar.SNIPEIT_MAINTENANCE, user_id
        ),
        "journal_data": {
            "user_id": user_id,
            "title": title,
            "content": "",
            "event_date_range_start": "2026-09-11T00:00:00+00:00",
            "event_date_range_end": "2026-09-11T00:00:00+00:00",
            "gear_maintenance_data": {
                "gear_item_id": gear_item_id,
                "maintenance_type": maintenance_type,
            },
            "journal_types": ["GEAR_MAINTENANCE"],
            "version_hash": version_hash or f"maintenance-hash-{sync_action}",
        },
        "calendar_info_data": {
            "calendar_id": synthetic_calendar_id(
                SyntheticCalendar.SNIPEIT_MAINTENANCE, user_id
            )
        },
        "sync_timestamp": datetime.now(UTC).isoformat(),
        "sync_action": sync_action,
        "existing_journal_id": existing_journal_id,
    }
    if previous_gear_item_id is not None:
        event_data["journal_data"]["gear_maintenance_data"]["previous_gear_item_id"] = (
            previous_gear_item_id
        )
    return OutboxEvent(
        id=uuid.uuid4(),
        event_type=f"journal_event.{sync_action}",
        aggregate_id="0",
        event_data=event_data,
        occurred_at=datetime.now(UTC),
        retry_count=0,
    )


async def _record_sent(connection: AsyncConnection, event: OutboxEvent) -> None:
    """Write the sync row the worker writes in the same transaction as ``event``.

    The worker never enqueues a maintenance event without recording its hash on
    the record's sync row, so the processor can rely on that row saying which
    event for the record is the latest.
    """
    event_data: dict[str, Any] = event.event_data  # type: ignore[assignment]
    await connection.execute(
        text(
            """
            INSERT INTO sync_metadata
                (user_id, integration_source, external_id, last_synced_at,
                 version_hash, sync_status, retry_count, created_at, updated_at)
            VALUES
                (:user_id, 'snipeit_maintenance', :external_id, now(),
                 :version_hash, 'success', 0, now(), now())
            ON CONFLICT (user_id, integration_source, external_id)
            DO UPDATE SET version_hash = EXCLUDED.version_hash
            """
        ),
        {
            "user_id": event_data["journal_data"]["user_id"],
            "external_id": event_data["external_event_id"],
            "version_hash": event_data["journal_data"]["version_hash"],
        },
    )


async def _send(
    processor: JournalOutboxEventProcessor,
    connection: AsyncConnection,
    event: OutboxEvent,
) -> dict[str, Any]:
    """Send ``event`` as the worker does, then process it straight away."""
    await _record_sent(connection, event)
    return await processor.process_event(event)


async def _import_edited_maintenance(
    connection: AsyncConnection,
    *,
    activity_types: list[str],
    maintenance_type: str = "routine maintenance",
    retirement_reason: str | None = None,
) -> tuple[JournalOutboxEventProcessor, str, int]:
    """Import Snipe-IT maintenance 17, then edit its row as the user would.

    Returns the processor, the gear item id and the imported journal's id.
    """
    gear_item_id = await _create_gear_item(connection)
    processor = build_processor(connection)
    created = await _send(
        processor, connection, _maintenance_event(gear_item_id, maintenance_id=17)
    )
    journal_id = int(created["journal_id"])
    await connection.execute(
        text(
            """
            UPDATE journal_gear_maintenance_data
            SET maintenance_type = :maintenance_type,
                retirement_reason = :retirement_reason,
                activity_types = CAST(:activity_types AS jsonb)
            WHERE journal_id = :journal_id
            """
        ),
        {
            "journal_id": journal_id,
            "maintenance_type": maintenance_type,
            "retirement_reason": retirement_reason,
            "activity_types": json.dumps(activity_types),
        },
    )
    return processor, gear_item_id, journal_id


async def _maintenance_row(connection: AsyncConnection, journal_id: int) -> Any:
    result = await connection.execute(
        text(
            """
            SELECT maintenance_type, activity_types, retirement_reason
            FROM journal_gear_maintenance_data
            WHERE journal_id = :journal_id
            """
        ),
        {"journal_id": journal_id},
    )
    return result.one()


@pytest.mark.integration
class TestSnipeItMaintenanceImportLink:
    async def test_imported_maintenance_is_linked_on_the_maintenance_calendar(
        self, async_connection: AsyncConnection
    ) -> None:
        gear_item_id = await _create_gear_item(async_connection)
        processor = build_processor(async_connection)

        result = await _send(
            processor,
            async_connection,
            _maintenance_event(gear_item_id, maintenance_id=17),
        )

        links = await async_connection.execute(
            text(
                """
                SELECT calendar_id::text AS calendar_id, external_event_id
                FROM journal_external_event_links
                WHERE journal_id = :journal_id
                """
            ),
            {"journal_id": result["journal_id"]},
        )
        assert [tuple(row) for row in links] == [
            (SNIPEIT_MAINTENANCE_CALENDAR_ID, "snipeit_maint:17")
        ]
        maintenance = await async_connection.execute(
            text(
                "SELECT gear_item_id::text FROM journal_gear_maintenance_items"
                " WHERE journal_id = :journal_id"
            ),
            {"journal_id": result["journal_id"]},
        )
        assert maintenance.scalar_one() == gear_item_id

    async def test_the_maintenance_calendar_records_which_integration_owns_it(
        self, async_connection: AsyncConnection
    ) -> None:
        """The synthetic calendar is created carrying its source.

        Deleting the journal reads it back to file the record's external id
        under Snipe-IT's own key, which is the only way the worker can find the
        record an imported journal came from once the link above is gone.
        """
        gear_item_id = await _create_gear_item(async_connection)
        processor = build_processor(async_connection)

        await _send(
            processor,
            async_connection,
            _maintenance_event(gear_item_id, maintenance_id=17),
        )

        calendar = await async_connection.execute(
            text(
                "SELECT user_id, name, integration_source FROM calendars"
                " WHERE id = :calendar_id"
            ),
            {"calendar_id": SNIPEIT_MAINTENANCE_CALENDAR_ID},
        )
        assert tuple(calendar.one()) == (
            USER_ID,
            "Snipe-IT Maintenance",
            "snipeit_maintenance",
        )

    async def test_two_users_import_the_same_maintenance_id_independently(
        self, async_connection: AsyncConnection
    ) -> None:
        """Snipe-IT ids are per instance: another user's record 17 is not this
        user's, so each import creates its owner's own journal on its owner's
        maintenance calendar rather than updating the other's."""
        processor = build_processor(async_connection)
        theirs = await _send(
            processor,
            async_connection,
            _maintenance_event(
                await _create_gear_item(async_connection, OTHER_USER_ID),
                maintenance_id=17,
                title="Their maintenance",
                user_id=OTHER_USER_ID,
            ),
        )

        mine = await _send(
            processor,
            async_connection,
            _maintenance_event(
                await _create_gear_item(async_connection),
                maintenance_id=17,
                title="My maintenance",
            ),
        )

        assert mine["journal_id"] != theirs["journal_id"]
        links = await async_connection.execute(
            text(
                """
                SELECT j.user_id, j.title, l.calendar_id::text
                FROM journal_external_event_links l
                JOIN journals j ON j.id = l.journal_id
                WHERE l.external_event_id = 'snipeit_maint:17'
                ORDER BY j.user_id
                """
            )
        )
        assert [tuple(row) for row in links] == [
            (
                OTHER_USER_ID,
                "Their maintenance",
                synthetic_calendar_id(
                    SyntheticCalendar.SNIPEIT_MAINTENANCE, OTHER_USER_ID
                ),
            ),
            (USER_ID, "My maintenance", SNIPEIT_MAINTENANCE_CALENDAR_ID),
        ]


@pytest.mark.integration
class TestSnipeItMaintenanceResyncKeepsLocalFields:
    """Snipe-IT has no activity types or retirement reason, so a re-import that
    does not send them leaves the journal's own values alone."""

    async def test_resync_keeps_activity_types_and_applies_the_new_type(
        self, async_connection: AsyncConnection
    ) -> None:
        processor, gear_item_id, journal_id = await _import_edited_maintenance(
            async_connection, activity_types=["canyoning"]
        )

        await _send(
            processor,
            async_connection,
            _maintenance_event(
                gear_item_id,
                maintenance_id=17,
                maintenance_type="upgrading gear",
                existing_journal_id=journal_id,
            ),
        )

        row = await _maintenance_row(async_connection, journal_id)
        assert row.maintenance_type == "upgrading gear"
        assert row.activity_types == ["canyoning"]

    async def test_resync_keeps_the_reason_a_retired_item_was_retired(
        self, async_connection: AsyncConnection
    ) -> None:
        processor, gear_item_id, journal_id = await _import_edited_maintenance(
            async_connection,
            activity_types=["abseiling_trip"],
            maintenance_type="retiring gear",
            retirement_reason="Core shot",
        )

        await _send(
            processor,
            async_connection,
            _maintenance_event(
                gear_item_id,
                maintenance_id=17,
                maintenance_type="retiring gear",
                existing_journal_id=journal_id,
            ),
        )

        row = await _maintenance_row(async_connection, journal_id)
        assert row.maintenance_type == "retiring gear"
        assert row.retirement_reason == "Core shot"
        assert row.activity_types == ["abseiling_trip"]

    async def test_maintenance_data_the_domain_refuses_is_skipped_not_raised(
        self, async_connection: AsyncConnection
    ) -> None:
        """A retirement with no reason anywhere is logged and skipped, so the
        event cannot fail on every retry."""
        gear_item_id = await _create_gear_item(async_connection)
        processor = build_processor(async_connection)

        result = await _send(
            processor,
            async_connection,
            _maintenance_event(
                gear_item_id, maintenance_id=17, maintenance_type="retiring gear"
            ),
        )

        rows = await async_connection.execute(
            text(
                "SELECT 1 FROM journal_gear_maintenance_data"
                " WHERE journal_id = :journal_id"
            ),
            {"journal_id": result["journal_id"]},
        )
        assert rows.fetchall() == []


@pytest.mark.integration
async def test_an_update_does_not_bring_back_a_removed_event_type(
    async_connection: AsyncConnection,
) -> None:
    gear_item_id = await _create_gear_item(async_connection)
    processor = build_processor(async_connection)
    created = await _send(
        processor, async_connection, _maintenance_event(gear_item_id, maintenance_id=17)
    )
    journal_id = int(created["journal_id"])
    calendar_info = SqlCalendarInfoRepository(async_connection)
    await calendar_info.delete(journal_id)

    await _send(
        processor,
        async_connection,
        _maintenance_event(
            gear_item_id,
            maintenance_id=17,
            title="Waxed",
            existing_journal_id=journal_id,
        ),
    )

    assert await _journal_titles(async_connection) == ["Waxed"]
    assert await calendar_info.find_by_journal_id(journal_id) is None


@pytest.mark.integration
async def test_an_update_leaves_the_event_on_the_calendar_it_was_moved_to_alone(
    async_connection: AsyncConnection,
) -> None:
    gear_item_id = await _create_gear_item(async_connection)
    processor = build_processor(async_connection)
    created = await _send(
        processor, async_connection, _maintenance_event(gear_item_id, maintenance_id=17)
    )
    journal_id = int(created["journal_id"])
    trips = await SqlCalendarRepository(async_connection).save(
        Calendar(user_id=USER_ID, name="Trips", color="#336699")
    )
    assert trips.id is not None
    calendar_info = SqlCalendarInfoRepository(async_connection)
    moved = CalendarInfo(
        journal_id=journal_id,
        calendar_id=trips.id,
        is_all_day=False,
        location="Workshop",
        start_time=time(9, 0),
        end_time=time(10, 30),
        timezone="Australia/Sydney",
    )
    await calendar_info.save(moved)

    await _send(
        processor,
        async_connection,
        _maintenance_event(
            gear_item_id,
            maintenance_id=17,
            title="Waxed",
            existing_journal_id=journal_id,
        ),
    )

    assert await _journal_titles(async_connection) == ["Waxed"]
    kept = await calendar_info.find_by_journal_id(journal_id)
    assert kept is not None
    assert (
        kept.calendar_id,
        kept.is_all_day,
        kept.location,
        kept.start_time,
        kept.end_time,
        kept.timezone,
    ) == (
        trips.id,
        False,
        "Workshop",
        time(9, 0),
        time(10, 30),
        "Australia/Sydney",
    )


async def _import_with_gear(
    connection: AsyncConnection, gear_count: int
) -> tuple[JournalOutboxEventProcessor, list[str], int]:
    """Import Snipe-IT maintenance 17, then list ``gear_count`` items on its journal.

    Returns the processor, the gear item ids in order and the journal's id. The
    record is on the first item.
    """
    gear = [await _create_gear_item(connection) for _ in range(gear_count)]
    processor = build_processor(connection)
    created = await _send(
        processor, connection, _maintenance_event(gear[0], maintenance_id=17)
    )
    journal_id = int(created["journal_id"])
    repo = SqlGearMaintenanceDataRepository(connection)
    stored = await repo.find_by_journal_id(journal_id)
    assert stored is not None
    await repo.save(
        dataclasses.replace(stored, gear_item_ids=tuple(uuid.UUID(g) for g in gear))
    )
    return processor, gear, journal_id


async def _listed_gear(connection: AsyncConnection, journal_id: int) -> list[str]:
    stored = await SqlGearMaintenanceDataRepository(connection).find_by_journal_id(
        journal_id
    )
    assert stored is not None
    return [str(gear_item_id) for gear_item_id in stored.gear_item_ids]


@pytest.mark.integration
class TestUpdatesKeepTheGearList:
    """A record is one item of its journal's list, so its update never replaces it."""

    async def test_an_update_on_the_same_item_keeps_the_others(
        self, async_connection: AsyncConnection
    ) -> None:
        processor, gear, journal_id = await _import_with_gear(async_connection, 3)

        await _send(
            processor,
            async_connection,
            _maintenance_event(
                gear[0],
                maintenance_id=17,
                maintenance_type="upgrading gear",
                existing_journal_id=journal_id,
            ),
        )

        assert await _listed_gear(async_connection, journal_id) == gear
        row = await _maintenance_row(async_connection, journal_id)
        assert row.maintenance_type == "upgrading gear"

    async def test_a_record_moved_to_another_asset_swaps_its_item(
        self, async_connection: AsyncConnection
    ) -> None:
        processor, gear, journal_id = await _import_with_gear(async_connection, 2)
        moved_to = await _create_gear_item(async_connection)

        await _send(
            processor,
            async_connection,
            _maintenance_event(
                moved_to,
                maintenance_id=17,
                existing_journal_id=journal_id,
                previous_gear_item_id=gear[0],
            ),
        )

        assert await _listed_gear(async_connection, journal_id) == [moved_to, gear[1]]

    async def test_an_update_restores_a_removed_entry_with_the_records_item(
        self, async_connection: AsyncConnection
    ) -> None:
        processor, gear, journal_id = await _import_with_gear(async_connection, 1)
        await SqlGearMaintenanceDataRepository(async_connection).delete(journal_id)

        await _send(
            processor,
            async_connection,
            _maintenance_event(
                gear[0],
                maintenance_id=17,
                existing_journal_id=journal_id,
                previous_gear_item_id=gear[0],
            ),
        )

        assert await _listed_gear(async_connection, journal_id) == gear

    async def test_an_older_workers_move_still_reaches_a_single_item_journal(
        self, async_connection: AsyncConnection
    ) -> None:
        processor, _, journal_id = await _import_with_gear(async_connection, 1)
        moved_to = await _create_gear_item(async_connection)

        await _send(
            processor,
            async_connection,
            _maintenance_event(
                moved_to, maintenance_id=17, existing_journal_id=journal_id
            ),
        )

        assert await _listed_gear(async_connection, journal_id) == [moved_to]


@pytest.mark.integration
async def test_the_journal_listing_a_records_gear_is_noted_as_it_is_saved(
    async_connection: AsyncConnection,
) -> None:
    """Without it the worker could not tell the user removed the item, and another
    record of an item Snipe-IT moved the journal off would read as removed."""

    async def noted(maintenance_id: int = 17) -> Any:
        reference = await async_connection.scalar(
            text("""
                SELECT reference_data FROM sync_metadata
                WHERE external_id = :external_id
            """),
            {"external_id": f"snipeit_maint:{maintenance_id}"},
        )
        return json.loads(reference)

    rope, harness = [await _create_gear_item(async_connection) for _ in range(2)]
    processor = build_processor(async_connection)
    created = await _send(
        processor, async_connection, _maintenance_event(rope, maintenance_id=17)
    )
    journal_id = int(created["journal_id"])
    listed = {"gear_item_id": rope, "listed_by_journal_id": journal_id}
    assert listed.items() <= (await noted()).items()
    await async_connection.execute(
        text("""
            INSERT INTO sync_metadata
                (user_id, integration_source, external_id, last_synced_at,
                 version_hash, sync_status, retry_count, reference_data,
                 created_at, updated_at)
            VALUES (:user_id, 'snipeit_maintenance', 'snipeit_maint:18', now(),
                    'h', 'success', 0, :reference_data, now(), now())
        """),
        {"user_id": USER_ID, "reference_data": json.dumps(listed)},
    )

    await _send(
        processor,
        async_connection,
        _maintenance_event(
            harness,
            maintenance_id=17,
            existing_journal_id=journal_id,
            previous_gear_item_id=rope,
        ),
    )

    assert (await noted())["gear_item_id"] == harness
    assert await noted(18) == {"gear_item_id": rope}


async def _journal_titles(connection: AsyncConnection) -> list[str]:
    """The titles of every journal imported from a Snipe-IT maintenance."""
    result = await connection.execute(
        text(
            """
            SELECT j.title
            FROM journals j
            JOIN journal_external_event_links l ON l.journal_id = j.id
            WHERE l.calendar_id = :calendar_id
            ORDER BY j.id
            """
        ),
        {"calendar_id": SNIPEIT_MAINTENANCE_CALENDAR_ID},
    )
    return [row.title for row in result]


@pytest.mark.integration
class TestOnlyTheLatestSnipeItEventApplies:
    """An event a newer one for the same record has replaced is not applied.

    The worker records each event's hash on the record's sync row in the same
    transaction it enqueues the event, so the row always names the latest. The
    stream cannot promise delivery in that order: a create delivered and not
    acknowledged before its consumer died sits in the pending list, and the
    consumer reads new events before it reclaims pending ones. Applying such an
    event late put a record's older state over the journal, and nothing
    corrected it — the row's hash said the journal was already current.
    """

    async def test_an_event_overtaken_by_a_newer_one_is_skipped(
        self, async_connection: AsyncConnection
    ) -> None:
        """The order a consumer outage delivers them in: newest first."""
        gear_item_id = await _create_gear_item(async_connection)
        processor = build_processor(async_connection)
        original = _maintenance_event(
            gear_item_id, maintenance_id=17, version_hash="as-first-imported"
        )
        recovery = _maintenance_event(
            gear_item_id,
            maintenance_id=17,
            title="Re-taped the sheath",
            version_hash="as-edited-in-snipeit",
        )
        # Both were sent, in order; the row names the later one.
        await _record_sent(async_connection, original)
        await _record_sent(async_connection, recovery)

        await processor.process_event(recovery)
        late = await processor.process_event(original)

        assert late["status"] == "skipped"
        assert await _journal_titles(async_connection) == ["Re-taped the sheath"]

    async def test_an_event_for_a_record_no_longer_synced_is_skipped(
        self, async_connection: AsyncConnection
    ) -> None:
        """A record whose row has gone was deleted after its event was sent.

        Applying the event would bring back a journal for a record that is no
        longer in Snipe-IT.
        """
        gear_item_id = await _create_gear_item(async_connection)
        processor = build_processor(async_connection)
        event = _maintenance_event(gear_item_id, maintenance_id=17)
        await _record_sent(async_connection, event)
        await async_connection.execute(
            text(
                "DELETE FROM sync_metadata"
                " WHERE integration_source = 'snipeit_maintenance'"
                "   AND external_id = 'snipeit_maint:17'"
            )
        )

        result = await processor.process_event(event)

        assert result["status"] == "skipped"
        assert await _journal_titles(async_connection) == []

    async def test_another_owners_sync_row_does_not_vouch_for_this_event(
        self, async_connection: AsyncConnection
    ) -> None:
        """Snipe-IT ids are per instance: the same maintenance id recorded by
        another user's instance says nothing about this owner's record."""
        gear_item_id = await _create_gear_item(async_connection)
        processor = build_processor(async_connection)
        event = _maintenance_event(gear_item_id, maintenance_id=17)
        event_data: dict[str, Any] = event.event_data  # type: ignore[assignment]
        await async_connection.execute(
            text(
                """
                INSERT INTO sync_metadata
                    (user_id, integration_source, external_id, last_synced_at,
                     version_hash, sync_status, retry_count, created_at, updated_at)
                VALUES
                    ('other-user-456', 'snipeit_maintenance', 'snipeit_maint:17',
                     now(), :version_hash, 'success', 0, now(), now())
                """
            ),
            {"version_hash": event_data["journal_data"]["version_hash"]},
        )

        result = await processor.process_event(event)

        assert result["status"] == "skipped"
        assert await _journal_titles(async_connection) == []

    async def test_an_event_naming_no_owner_fails(
        self, async_connection: AsyncConnection
    ) -> None:
        """Whose sync row vouches for the event cannot be guessed."""
        gear_item_id = await _create_gear_item(async_connection)
        processor = build_processor(async_connection)
        event = _maintenance_event(gear_item_id, maintenance_id=18)
        await _record_sent(async_connection, event)
        event_data: dict[str, Any] = event.event_data  # type: ignore[assignment]
        del event_data["journal_data"]["user_id"]

        with pytest.raises(JournalOutboxEventProcessingError, match="no owner"):
            await processor.process_event(event)

        assert await _journal_titles(async_connection) == []
