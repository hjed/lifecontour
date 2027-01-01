from uuid import UUID, uuid4

import pytest

from core_shared.models.journals.exceptions import GearMaintenanceDataValidationError
from core_shared.models.journals.gear_maintenance_data import GearMaintenanceData


def test_gear_maintenance_data_valid() -> None:
    """Test successful initialization of GearMaintenanceData."""
    gear_item_id = uuid4()
    data = GearMaintenanceData(
        journal_id=1,
        gear_item_ids=(gear_item_id,),
        maintenance_type="routine maintenance",
        activity_types=["canyoning", "abseiling_trip"],
    )

    assert data.journal_id == 1
    assert data.gear_item_id == gear_item_id
    assert data.maintenance_type == "routine maintenance"
    assert data.activity_types == ["canyoning", "abseiling_trip"]
    assert data.retirement_reason is None


@pytest.mark.parametrize(
    "maintenance_type",
    [
        "upgrading gear",
        "calibration",
        "software support",
        "hardware support",
        "configuration change",
    ],
)
def test_gear_maintenance_data_accepts_snipeit_maintenance_kinds(
    maintenance_type: str,
) -> None:
    """Every Snipe-IT maintenance kind has its own type, so an import loses nothing."""
    data = GearMaintenanceData(
        gear_item_ids=(uuid4(),),
        maintenance_type=maintenance_type,
    )

    assert data.maintenance_type == maintenance_type
    assert data.retirement_reason is None


def test_gear_maintenance_data_retirement_reason_required() -> None:
    """Test that retirement_reason is required when maintenance_type is 'retiring gear'."""
    gear_item_id = uuid4()

    with pytest.raises(GearMaintenanceDataValidationError) as exc_info:
        GearMaintenanceData(
            gear_item_ids=(gear_item_id,),
            maintenance_type="retiring gear",
        )
    assert exc_info.value.field == "retirement_reason"
    assert "Required when maintenance_type is 'retiring gear'" in str(exc_info.value)

    # Empty string should also fail
    with pytest.raises(GearMaintenanceDataValidationError) as exc_info:
        GearMaintenanceData(
            gear_item_ids=(gear_item_id,),
            maintenance_type="retiring gear",
            retirement_reason="  ",
        )
    assert exc_info.value.field == "retirement_reason"


def test_gear_maintenance_data_retirement_reason_success() -> None:
    """Test successful initialization with retirement reason."""
    gear_item_id = uuid4()
    data = GearMaintenanceData(
        gear_item_ids=(gear_item_id,),
        maintenance_type="retiring gear",
        retirement_reason="Core damaged",
    )
    assert data.maintenance_type == "retiring gear"
    assert data.retirement_reason == "Core damaged"


def test_gear_maintenance_data_refuses_an_empty_gear_item_id() -> None:
    """A listed gear item must name one."""
    with pytest.raises(GearMaintenanceDataValidationError) as exc_info:
        GearMaintenanceData(
            gear_item_ids=(None,),  # type: ignore
            maintenance_type="routine maintenance",
        )
    assert exc_info.value.field == "gear_item_ids"


def test_gear_maintenance_data_refuses_the_same_gear_item_twice() -> None:
    """A gear item is listed at most once on a journal."""
    rope = uuid4()
    with pytest.raises(GearMaintenanceDataValidationError) as exc_info:
        GearMaintenanceData(
            gear_item_ids=(rope, uuid4(), rope),
            maintenance_type="routine maintenance",
        )
    assert exc_info.value.field == "gear_item_ids"
    assert "more than once" in str(exc_info.value)


def test_gear_item_id_is_the_first_listed_item() -> None:
    rope, harness = uuid4(), uuid4()

    assert _maintenance(rope, harness).gear_item_id == rope
    assert _maintenance().gear_item_id is None


def _maintenance(*gear_item_ids: UUID) -> GearMaintenanceData:
    return GearMaintenanceData(
        gear_item_ids=gear_item_ids, maintenance_type="routine maintenance"
    )


class TestWithRecordGearItem:
    """What a Snipe-IT update of the linked record does to the gear list."""

    def test_a_record_on_a_listed_item_changes_nothing(self) -> None:
        rope, harness = uuid4(), uuid4()
        data = _maintenance(rope, harness)

        assert data.with_record_gear_item(harness).gear_item_ids == (rope, harness)

    def test_a_moved_record_swaps_its_own_item_in_place(self) -> None:
        rope, harness, helmet = uuid4(), uuid4(), uuid4()
        data = _maintenance(rope, harness)

        moved = data.with_record_gear_item(helmet, previous=rope)

        assert moved.gear_item_ids == (helmet, harness)

    def test_a_record_moved_onto_a_listed_item_leaves_no_duplicate(self) -> None:
        rope, harness = uuid4(), uuid4()
        data = _maintenance(rope, harness)

        moved = data.with_record_gear_item(harness, previous=rope)

        assert moved.gear_item_ids == (harness,)

    def test_an_item_the_user_removed_is_not_added_back(self) -> None:
        rope, harness = uuid4(), uuid4()
        data = _maintenance(harness)

        assert data.with_record_gear_item(rope, previous=rope).gear_item_ids == (
            harness,
        )

    def test_an_entry_whose_gear_was_deleted_takes_the_moved_records_item(self) -> None:
        harness = uuid4()

        moved = _maintenance().with_record_gear_item(harness, previous=uuid4())

        assert moved.gear_item_ids == (harness,)

    def test_without_a_previous_item_a_single_item_is_replaced(self) -> None:
        rope, harness = uuid4(), uuid4()

        assert _maintenance(rope).with_record_gear_item(harness).gear_item_ids == (
            harness,
        )
        assert _maintenance().with_record_gear_item(harness).gear_item_ids == (harness,)

    def test_without_a_previous_item_a_longer_list_is_left_alone(self) -> None:
        rope, harness = uuid4(), uuid4()
        data = _maintenance(rope, harness)

        assert data.with_record_gear_item(uuid4()).gear_item_ids == (rope, harness)


def test_gear_maintenance_data_invalid_maintenance_type() -> None:
    """Test validation fails with invalid maintenance_type."""
    gear_item_id = uuid4()

    # Missing type
    with pytest.raises(GearMaintenanceDataValidationError) as exc_info:
        GearMaintenanceData(
            gear_item_ids=(gear_item_id,),
            maintenance_type="",
        )
    assert exc_info.value.field == "maintenance_type"

    # Invalid string value
    with pytest.raises(GearMaintenanceDataValidationError) as exc_info:
        GearMaintenanceData(
            gear_item_ids=(gear_item_id,),
            maintenance_type="cleaning",
        )
    assert exc_info.value.field == "maintenance_type"
    assert "Must be one of" in str(exc_info.value)


def test_gear_maintenance_data_invalid_activity_types() -> None:
    """Test validation fails with invalid activity_types."""
    gear_item_id = uuid4()

    # Not a list
    with pytest.raises(GearMaintenanceDataValidationError) as exc_info:
        GearMaintenanceData(
            gear_item_ids=(gear_item_id,),
            maintenance_type="routine maintenance",
            activity_types="Canyoning",  # type: ignore
        )
    assert exc_info.value.field == "activity_types"

    # List of non-strings
    with pytest.raises(GearMaintenanceDataValidationError) as exc_info:
        GearMaintenanceData(
            gear_item_ids=(gear_item_id,),
            maintenance_type="routine maintenance",
            activity_types=[123],  # type: ignore
        )
    assert exc_info.value.field == "activity_types"
    assert "All items must be strings" in str(exc_info.value)
