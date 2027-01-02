"""Which of a journal's Snipe-IT maintenance records a push updates and creates."""

import pytest

from maintenance_records import (
    JournalGear,
    MaintenanceRecord,
    plan_maintenance,
)

ROPE, HARNESS, HELMET = (
    JournalGear("rope", 51),
    JournalGear("harness", 52),
    JournalGear("helmet", 53),
)


def _record(gear_item_id: str | None, maintenance_id: int = 9) -> MaintenanceRecord:
    return MaintenanceRecord(
        external_id=f"snipeit_maint:{maintenance_id}",
        held_as="pushed",
        gear_item_id=gear_item_id,
    )


@pytest.mark.parametrize(
    ("gear", "records", "create_on"),
    [
        pytest.param((ROPE, HARNESS), (), (ROPE, HARNESS), id="nothing recorded"),
        pytest.param(
            (ROPE, HARNESS, HELMET),
            (_record("harness"),),
            (ROPE, HELMET),
            id="an item was added",
        ),
        pytest.param((ROPE,), (_record("rope"),), (), id="every item recorded"),
        pytest.param(
            (JournalGear("tent", None), ROPE), (), (ROPE,), id="an item not linked"
        ),
        pytest.param(
            (ROPE,), (_record("harness"),), (ROPE,), id="an item was replaced"
        ),
        pytest.param(
            (ROPE, HARNESS),
            (_record("rope"), _record(None, 10)),
            (),
            id="a record of unknown gear could be any item's",
        ),
    ],
)
def test_creates_a_record_for_each_item_without_one(
    gear: tuple[JournalGear, ...],
    records: tuple[MaintenanceRecord, ...],
    create_on: tuple[JournalGear, ...],
) -> None:
    plan = plan_maintenance(gear, records)

    assert plan.create_on == create_on
    assert plan.update == records
