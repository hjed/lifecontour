"""The Snipe-IT maintenance records a maintenance journal holds, one per gear item.

Nothing here does I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from core_shared.repositories.maintenance_record_repository import RecordHold


@dataclass(frozen=True)
class JournalGear:
    """A gear item a journal lists; ``asset_id`` is None when Snipe-IT has none."""

    gear_item_id: str
    asset_id: int | None


@dataclass(frozen=True)
class MaintenanceRecord:
    """A record of a journal; ``gear_item_id`` is None when it cannot be told.

    ``named_gear_item_id`` and ``version_hash`` are what its sync row says,
    ``was_listed`` whether it says this journal listed that item, and
    ``removal_started`` whether an earlier push may have deleted the record.
    """

    external_id: str
    held_as: RecordHold
    gear_item_id: str | None
    named_gear_item_id: str | None = None
    version_hash: str | None = None
    was_listed: bool = False
    removal_started: bool = False

    def already_holds(self, version_hash: str) -> bool:
        """Whether the last sync left nothing to send or to note on its row."""
        return (
            self.version_hash == version_hash
            and self.named_gear_item_id == self.gear_item_id
        )


@dataclass(frozen=True)
class MaintenancePlan:
    update: tuple[MaintenanceRecord, ...]
    create_on: tuple[JournalGear, ...]
    remove: tuple[MaintenanceRecord, ...]


def plan_maintenance(
    gear: Sequence[JournalGear], records: Sequence[MaintenanceRecord]
) -> MaintenancePlan:
    """What brings a journal's records in line with the gear it lists.

    A record of unknown gear may be any item's, so none is created beside it. One
    is removed only when this journal listed its item and no longer does, or when
    its item is listed again after a removal that may not have finished.
    """
    listed = {item.gear_item_id for item in gear}
    remove = tuple(
        record
        for record in records
        if record.gear_item_id is not None
        and (
            record.removal_started
            if record.gear_item_id in listed
            else record.was_listed
        )
    )
    recorded = {record.gear_item_id for record in records}
    return MaintenancePlan(
        update=tuple(record for record in records if record not in remove),
        create_on=()
        if None in recorded
        else tuple(
            item
            for item in gear
            if item.asset_id is not None and item.gear_item_id not in recorded
        ),
        remove=remove,
    )
