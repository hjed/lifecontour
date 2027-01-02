"""The Snipe-IT maintenance records a maintenance journal holds.

Nothing here does I/O.
"""

from __future__ import annotations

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

    ``named_gear_item_id`` and ``version_hash`` are what its sync row says.
    """

    external_id: str
    held_as: RecordHold
    gear_item_id: str | None
    named_gear_item_id: str | None = None
    version_hash: str | None = None

    def already_holds(self, version_hash: str) -> bool:
        """Whether the last sync left nothing to send or to note on its row."""
        return (
            self.version_hash == version_hash
            and self.named_gear_item_id == self.gear_item_id
        )
