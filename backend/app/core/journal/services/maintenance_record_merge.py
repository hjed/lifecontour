"""Which journal each Snipe-IT maintenance record belongs to after a merge."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

import structlog
from core_shared.integration_constants import SyntheticCalendar, synthetic_calendar_id
from core_shared.repositories.maintenance_record_repository import (
    HeldRecord,
    MaintenanceRecordRepository,
)
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAliasRepository,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.integrations.link_sources import IntegrationSource

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class JournalMaintenance:
    """The gear a journal lists and the Snipe-IT records it holds.

    ``removed_gear`` are items of its records the user took off it, and
    ``claimed_gear`` items whose record its push is still creating.
    """

    journal_id: int
    gear: tuple[str, ...]
    records: tuple[HeldRecord, ...]
    removed_gear: frozenset[str] = frozenset()
    claimed_gear: frozenset[str] = frozenset()

    def gear_of(self, record: HeldRecord) -> str | None:
        """The item a record is for. An unnamed one is of the only item listed."""
        named = record.followed_gear_item(self.gear)
        if named is None and len(self.gear) == 1:
            return self.gear[0]
        return named

    @property
    def link(self) -> HeldRecord | None:
        """The record the journal was imported from."""
        return next((r for r in self.records if r.held_as == "link"), None)

    @property
    def created(self) -> tuple[HeldRecord, ...]:
        """The records the app created, without stray copies of an import."""
        stray = set() if self.link is None else {None, self.gear_of(self.link)}
        return tuple(
            r
            for r in self.records
            if r.created_by_app
            and not (r.held_as == "pushed" and self.gear_of(r) in stray)
        )

    def awaits_deletion(self, record: HeldRecord) -> bool:
        """Whether the user removed the record's item from this journal."""
        return (
            self.gear_of(record) in self.removed_gear
            and record.listed_by == self.journal_id
        )

    def gear_recorded_by(self, records: Iterable[HeldRecord]) -> set[str]:
        """The items these records are for, but for those awaiting deletion."""
        return {
            item
            for r in records
            if not self.awaits_deletion(r) and (item := self.gear_of(r)) is not None
        }

    @property
    def imported_gear(self) -> set[str]:
        return self.gear_recorded_by(r for r in self.records if not r.created_by_app)

    @property
    def inferred_gear(self) -> dict[str, str]:
        """The item of each record that does not name its own."""
        return {
            r.external_id: item
            for r in self.records
            if r.followed_gear_item(self.gear) is None
            and (item := self.gear_of(r)) is not None
        }


@dataclass(frozen=True)
class RecordMerge:
    """Who keeps the records two merged journals hold, by external id.

    ``kept`` are records the app created that the survivor holds, as aliases when
    ``as_aliases``. ``given_up`` go to the absorbed journal: like every record left
    with it, they are deleted along with it. ``named`` is the item of each record
    that does not name its own, which a longer list would leave unknown.
    """

    kept: tuple[str, ...]
    given_up: tuple[str, ...]
    as_aliases: bool
    named: dict[str, str]


def plan_record_merge(
    target: JournalMaintenance, source: JournalMaintenance
) -> RecordMerge:
    """Keep one record of each gear item, an imported one over a created one.

    A record found in Snipe-IT is kept beside another: nobody here created it.
    """
    becomes_imported = target.link is None and source.link is not None
    source_gear = source.gear_recorded_by(source.records)
    replaced = tuple(
        r
        for r in target.created
        if target.gear_of(r)
        in (
            source_gear
            if target.awaits_deletion(r)
            else set()
            if r.found_in_snipeit
            else source.imported_gear
        )
    )
    staying = tuple(r for r in target.created if r not in replaced)
    recorded = (
        target.imported_gear
        | source.imported_gear
        | target.gear_recorded_by(staying)
        | target.claimed_gear
    )
    carried = tuple(
        r
        for r in source.created
        if not source.awaits_deletion(r)
        and (r.found_in_snipeit or source.gear_of(r) not in recorded)
        and (source.gear or source.gear_of(r) is not None)
    )
    left_aliases = tuple(
        r for r in source.created if r.held_as == "alias" and r not in carried
    )
    return RecordMerge(
        kept=tuple(
            r.external_id for r in (*(staying if becomes_imported else ()), *carried)
        ),
        given_up=tuple(r.external_id for r in (*replaced, *left_aliases)),
        as_aliases=target.link is not None or source.link is not None,
        named=target.inferred_gear | source.inferred_gear,
    )


class MaintenanceRecordMerge:
    """Moves the Snipe-IT records two merged journals created.

    Their imported records move with the merge's links and aliases.
    """

    def __init__(self, transaction: AsyncConnection, *, user_id: str) -> None:
        self._records = MaintenanceRecordRepository(transaction)
        self._aliases = MergedAliasRepository(transaction)
        self._user_id = user_id
        self._calendar_id = synthetic_calendar_id(
            SyntheticCalendar.SNIPEIT_MAINTENANCE, user_id
        )

    async def plan(self, target_id: int, source_id: int) -> RecordMerge:
        """Decide from what both journals hold, before the merge moves any of it."""
        return plan_record_merge(
            await self._maintenance_of(target_id), await self._maintenance_of(source_id)
        )

    async def apply(self, plan: RecordMerge, target_id: int, source_id: int) -> None:
        """Move the records, once the absorbed journal's links and gear have."""
        for external_id, gear_item_id in plan.named.items():
            await self._records.note_listed_gear(
                external_id, gear_item_id, target_id, user_id=self._user_id
            )
        if plan.given_up:
            await self._aliases.drop_aliases(
                user_id=self._user_id,
                integration_source=IntegrationSource.SNIPEIT_MAINTENANCE,
                external_ids=plan.given_up,
            )
            await self._records.assign_records(
                plan.given_up,
                pushed_by=source_id,
                followed=source_id,
                user_id=self._user_id,
            )
        if plan.kept:
            await self._records.assign_records(
                plan.kept,
                pushed_by=None if plan.as_aliases else target_id,
                followed=target_id,
                user_id=self._user_id,
            )
        if plan.kept and plan.as_aliases:
            records = [
                ExternalRecord(
                    integration_source=IntegrationSource.SNIPEIT_MAINTENANCE,
                    external_id=external_id,
                    calendar_id=UUID(self._calendar_id),
                )
                for external_id in plan.kept
            ]
            await self._aliases.lock_records(user_id=self._user_id, records=records)
            await self._aliases.record_aliases(
                journal_id=target_id, user_id=self._user_id, records=records
            )
        if plan.kept or plan.given_up:
            logger.info(
                "Merge moved the Snipe-IT maintenances its journals created",
                target_id=target_id,
                source_id=source_id,
                kept=plan.kept,
                given_up=plan.given_up,
                as_aliases=plan.as_aliases,
            )

    async def _maintenance_of(self, journal_id: int) -> JournalMaintenance:
        gear = await self._records.list_journal_gear(journal_id, user_id=self._user_id)
        records = await self._records.list_journal_records(
            journal_id, user_id=self._user_id, calendar_id=self._calendar_id
        )
        unlisted = {r.followed_gear_item(gear) for r in records} - {None, *gear}
        return JournalMaintenance(
            journal_id=journal_id,
            gear=tuple(gear),
            records=tuple(records),
            removed_gear=frozenset(
                [
                    item
                    for item in unlisted
                    if item is not None
                    and await self._records.is_gear_removed(
                        item, journal_id, user_id=self._user_id
                    )
                ]
            ),
            claimed_gear=frozenset(
                await self._records.list_claimed_gear(journal_id, user_id=self._user_id)
            ),
        )
