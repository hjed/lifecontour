"""One journal for the Snipe-IT maintenance records of a bulk."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import structlog
from core_shared.models.history import Provenance
from core_shared.repositories.integration_link_repository import (
    IntegrationLinkRepository,
)
from core_shared.repositories.maintenance_record_repository import (
    RECORD_FOLLOWED_JOURNAL_KEY,
    MaintenanceRecordRepository,
)
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAliasRepository,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.integrations.link_sources import IntegrationSource
from app.core.journal.adapters.sql.gear_maintenance_data_repository import (
    SqlGearMaintenanceDataRepository,
)
from app.core.journal.adapters.sql.journal_touch import lock_journal, touch_journal
from app.core.journal.models.events import JournalUpdated
from app.core.journal.services.journal_write_service import to_history_value
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher

logger = structlog.get_logger(__name__)


class MaintenanceBatchBusyError(Exception):
    """The batch's journal changed while its record waited; retry the event."""


@dataclass(frozen=True)
class BatchRecord:
    """A new Snipe-IT maintenance record that is one of a bulk."""

    batch_key: str
    external_id: str
    gear_item_id: UUID
    user_id: str
    calendar_id: UUID

    @classmethod
    def from_import(
        cls,
        journal_data: dict[str, Any],
        *,
        integration_source: str | None,
        external_id: str,
        calendar_id: str,
    ) -> BatchRecord | None:
        """The record an import event carries, unless it names no batch."""
        maintenance = journal_data.get("gear_maintenance_data")
        if (
            integration_source != IntegrationSource.SNIPEIT_MAINTENANCE
            or not isinstance(maintenance, dict)
            or not maintenance.get("batch_key")
            or not maintenance.get("gear_item_id")
        ):
            return None
        return cls(
            batch_key=maintenance["batch_key"],
            external_id=external_id,
            gear_item_id=UUID(str(maintenance["gear_item_id"])),
            user_id=journal_data["user_id"],
            calendar_id=UUID(calendar_id),
        )


class MaintenanceBatchJoiner:
    """Adds the later records of a bulk to the journal its first one made."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._connection = connection
        self._records = MaintenanceRecordRepository(connection)
        self._aliases = MergedAliasRepository(connection)
        self._maintenance = SqlGearMaintenanceDataRepository(connection)

    async def lock_journal(self, record: BatchRecord) -> int | None:
        """Hold the batch's journal, if it has one.

        Taken before the batch itself: a merge locks its journals first too.
        """
        journal_id = await self._find_journal(record)
        if journal_id is not None:
            await lock_journal(self._connection, journal_id)
        return journal_id

    async def join(self, record: BatchRecord, locked_journal_id: int | None) -> bool:
        """Add the record to the journal :meth:`lock_journal` held.

        Call it holding the batch's lock too, so no other record of the batch is
        creating its journal.

        Returns:
            Whether the record joined. It does not when the journal already lists
            its gear item: that is a second, identical maintenance of it.

        Raises:
            MaintenanceBatchBusyError: The batch's journal is now another one.
        """
        journal_id = await self._find_journal(record)
        if journal_id != locked_journal_id:
            raise MaintenanceBatchBusyError(
                f"The journal of {record.external_id}'s batch changed from "
                f"{locked_journal_id} to {journal_id}"
            )
        if journal_id is None:
            return False
        listed = await self._maintenance.list_gear_item_ids(journal_id)
        if record.gear_item_id in listed:
            return False

        gear = (*listed, record.gear_item_id)
        scope = {"user_id": record.user_id, "calendar_id": str(record.calendar_id)}
        edited = await self._records.is_edited_since_sync(journal_id, **scope)
        follows = (
            await self._records.find_link_batch(journal_id, **scope) == record.batch_key
        )
        await self._maintenance.replace_gear_items(journal_id, gear)
        await self._hold(record, journal_id, follows=follows)
        await touch_journal(self._connection, journal_id)
        if not edited:
            await self._records.mark_link_synced(journal_id, **scope)
        await OutboxEventPublisher(self._connection).publish(
            JournalUpdated(
                journal_id=journal_id,
                changed_fields={
                    "gear_item_ids": (to_history_value(listed), to_history_value(gear))
                },
                source=Provenance.SYSTEM,
                # The worker skips its own changes, and a record that differs from
                # its journal still has to be reconciled with it.
                changed_by=(
                    "system"
                    if edited or not follows
                    else IntegrationSource.SNIPEIT_MAINTENANCE
                ),
                transaction=self._connection,
            )
        )
        logger.info(
            "Snipe-IT maintenance joined the journal of its bulk",
            external_id=record.external_id,
            journal_id=journal_id,
            gear_items=len(gear),
        )
        return True

    async def follow_edit(
        self, journal_id: int, maintenance: object, *, user_id: str, calendar_id: str
    ) -> None:
        """Keep the batch current when the record a journal follows is edited.

        Another journal's batch is not taken: a batch has one journal. An older
        worker names no batch, which says nothing of it.
        """
        if not isinstance(maintenance, dict) or "batch_key" not in maintenance:
            return
        batch_key = maintenance["batch_key"]
        if batch_key is not None and await self._records.find_batch_journal(
            batch_key, user_id=user_id, calendar_id=calendar_id
        ) not in (None, journal_id):
            batch_key = None
        await self._records.move_link_batch(
            journal_id, batch_key, user_id=user_id, calendar_id=calendar_id
        )

    async def _find_journal(self, record: BatchRecord) -> int | None:
        return await self._records.find_batch_journal(
            record.batch_key,
            user_id=record.user_id,
            calendar_id=str(record.calendar_id),
        )

    async def _hold(
        self, record: BatchRecord, journal_id: int, *, follows: bool
    ) -> None:
        """Keep the record as the journal's.

        One that does not follow the journal is of a bulk merged into it. Left
        unmarked, its first push keeps how it differs, as for the merged ones.
        """
        await self._aliases.record_aliases(
            journal_id=journal_id,
            user_id=record.user_id,
            records=[
                ExternalRecord(
                    integration_source=IntegrationSource.SNIPEIT_MAINTENANCE,
                    external_id=record.external_id,
                    calendar_id=record.calendar_id,
                    external_identity=record.batch_key,
                )
            ],
        )
        await self._records.note_listed_gear(
            record.external_id,
            str(record.gear_item_id),
            journal_id,
            user_id=record.user_id,
        )
        if not follows:
            return
        await IntegrationLinkRepository(self._connection).patch_reference_data(
            IntegrationSource.SNIPEIT_MAINTENANCE,
            record.external_id,
            {RECORD_FOLLOWED_JOURNAL_KEY: journal_id},
            user_id=record.user_id,
        )
