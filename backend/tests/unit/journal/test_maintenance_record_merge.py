"""Which journal each Snipe-IT maintenance record belongs to after a merge."""

import json

import pytest
from core_shared.repositories.maintenance_record_repository import (
    HeldRecord,
    RecordHold,
)

from app.core.journal.services.maintenance_record_merge import (
    JournalMaintenance,
    plan_record_merge,
)

TARGET_ID, SOURCE_ID = 1, 2


def _record(
    number: int,
    held_as: RecordHold = "pushed",
    gear: str | None = None,
    **reference: str | int,
) -> HeldRecord:
    named = {} if gear is None else {"gear_item_id": gear}
    return HeldRecord(
        external_id=f"snipeit_maint:{number}",
        held_as=held_as,
        version_hash="h",
        reference_data=json.dumps({**named, **reference}),
    )


def _target(
    gear: tuple[str, ...],
    *records: HeldRecord,
    removed: tuple[str, ...] = (),
    claimed: tuple[str, ...] = (),
) -> JournalMaintenance:
    return JournalMaintenance(
        TARGET_ID, gear, records, frozenset(removed), frozenset(claimed)
    )


def _source(
    gear: tuple[str, ...], *records: HeldRecord, removed: tuple[str, ...] = ()
) -> JournalMaintenance:
    return JournalMaintenance(SOURCE_ID, gear, records, frozenset(removed))


class TestPlanRecordMerge:
    def test_records_of_different_gear_all_go_to_the_survivor(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope")),
            _source(("harness",), _record(9, gear="harness")),
        )

        assert (plan.kept, plan.given_up, plan.as_aliases) == (
            ("snipeit_maint:9",),
            (),
            False,
        )

    def test_a_second_record_of_the_same_gear_stays_with_the_absorbed_journal(
        self,
    ) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope")),
            _source(("rope",), _record(9, gear="rope")),
        )

        assert (plan.kept, plan.given_up, plan.as_aliases) == ((), (), False)

    def test_an_import_absorbed_by_an_app_written_journal_makes_aliases(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope")),
            _source(("harness",), _record(9, "link", "harness")),
        )

        assert (plan.kept, plan.given_up, plan.as_aliases) == (
            ("snipeit_maint:8",),
            (),
            True,
        )

    def test_an_absorbed_import_replaces_the_survivors_record_of_its_gear(
        self,
    ) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope")),
            _source(("rope",), _record(9, "link", "rope")),
        )

        assert (plan.kept, plan.given_up, plan.as_aliases) == (
            (),
            ("snipeit_maint:8",),
            True,
        )

    def test_an_absorbed_alias_counts_as_a_record_of_its_gear(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(7, gear="rope")),
            _source(
                ("harness", "rope"),
                _record(8, "link", "harness"),
                _record(9, "alias", "rope"),
            ),
        )

        assert plan.given_up == ("snipeit_maint:7",)

    def test_a_stray_copy_of_an_absorbed_import_stays_behind(self) -> None:
        plan = plan_record_merge(
            _target(("rope",)),
            _source(("harness",), _record(8, "link", "harness"), _record(9)),
        )

        assert plan.kept == ()

    def test_an_imported_survivors_own_rows_are_left_alone(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(7, "link", "rope"), _record(8)),
            _source(("harness",), _record(9, gear="harness")),
        )

        assert (plan.kept, plan.given_up, plan.as_aliases) == (
            ("snipeit_maint:9",),
            (),
            True,
        )

    def test_the_record_of_gear_the_user_removed_stays_to_be_deleted(self) -> None:
        plan = plan_record_merge(
            _target(("rope",)),
            _source(
                ("harness",),
                _record(9, gear="helmet", listed_by_journal_id=SOURCE_ID),
                removed=("helmet",),
            ),
        )

        assert plan.kept == ()

    @pytest.mark.parametrize("still_listed", [(), ("harness",)])
    def test_the_record_of_gear_deleted_in_the_app_is_kept(
        self, still_listed: tuple[str, ...]
    ) -> None:
        plan = plan_record_merge(
            _target(("rope",)),
            _source(
                still_listed, _record(9, gear="helmet", listed_by_journal_id=SOURCE_ID)
            ),
        )

        assert plan.kept == ("snipeit_maint:9",)

    def test_an_import_awaiting_deletion_does_not_replace_a_live_record(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope")),
            _source(
                ("helmet",),
                _record(9, "link", "rope", listed_by_journal_id=SOURCE_ID),
                removed=("rope",),
            ),
        )

        assert plan.kept == ("snipeit_maint:8",)
        assert plan.given_up == ()

    def test_a_live_record_replaces_the_survivors_one_awaiting_deletion(self) -> None:
        plan = plan_record_merge(
            _target(
                ("helmet",),
                _record(8, gear="rope", listed_by_journal_id=TARGET_ID),
                removed=("rope",),
            ),
            _source(("rope",), _record(9, gear="rope")),
        )

        assert plan.kept == ("snipeit_maint:9",)
        assert plan.given_up == ("snipeit_maint:8",)

    def test_an_alias_the_app_created_gives_way_to_an_import_of_its_gear(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(7, "link", "rope")),
            _source(
                ("helmet", "rope"),
                _record(9, "link", "helmet"),
                _record(10, "alias", "rope", created_by_app=True),
            ),
        )

        assert plan.kept == ()
        assert plan.given_up == ("snipeit_maint:10",)

    def test_an_alias_the_app_created_takes_the_survivors_edits(self) -> None:
        plan = plan_record_merge(
            _target(("harness",), _record(7, "link", "harness")),
            _source(
                ("helmet", "rope"),
                _record(9, "link", "helmet"),
                _record(10, "alias", "rope", created_by_app=True),
            ),
        )

        assert plan.kept == ("snipeit_maint:10",)

    def test_a_record_found_in_snipeit_is_kept_beside_the_survivors(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope")),
            _source(("rope",), _record(9, gear="rope", created_by_app=False)),
        )

        assert plan.kept == ("snipeit_maint:9",)

    def test_an_import_does_not_replace_a_record_found_in_snipeit(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope", created_by_app=False)),
            _source(("rope",), _record(9, "link", "rope")),
        )

        assert plan.kept == ("snipeit_maint:8",)
        assert plan.given_up == ()

    def test_an_alias_found_in_snipeit_moves_as_an_import_does(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(7, "link", "rope")),
            _source(
                ("helmet", "rope"),
                _record(9, "link", "helmet"),
                _record(10, "alias", "rope", created_by_app=False),
            ),
        )

        assert (plan.kept, plan.given_up) == ((), ())

    def test_no_second_record_joins_one_the_survivor_is_still_creating(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), claimed=("rope",)),
            _source(("rope",), _record(9, gear="rope")),
        )

        assert plan.kept == ()

    def test_a_record_whose_gear_left_without_the_user_removing_it_is_kept(
        self,
    ) -> None:
        plan = plan_record_merge(
            _target(("rope",)), _source(("harness",), _record(9, gear="helmet"))
        )

        assert plan.kept == ("snipeit_maint:9",)

    def test_a_record_moved_in_snipeit_counts_for_the_gear_it_moved_to(self) -> None:
        plan = plan_record_merge(
            _target(("harness",), _record(8, gear="harness")),
            _source(
                ("harness",),
                _record(
                    9,
                    gear="rope",
                    pulled_gear_item_id="harness",
                ),
            ),
        )

        assert plan.kept == ()

    def test_an_unnamed_record_is_of_the_only_gear_its_journal_lists(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope")),
            _source(("rope",), _record(9)),
        )

        assert plan.kept == ()

    def test_an_unnamed_record_is_named_before_the_list_grows(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8)),
            _source(("harness", "helmet"), _record(9, gear="harness"), _record(10)),
        )

        assert plan.named == {"snipeit_maint:8": "rope"}

    def test_an_unnamed_record_of_a_longer_list_is_kept(self) -> None:
        plan = plan_record_merge(
            _target(("rope",), _record(8, gear="rope")),
            _source(("rope", "harness"), _record(9)),
        )

        assert plan.kept == ("snipeit_maint:9",)

    def test_a_journal_that_lists_no_gear_passes_nothing_on(self) -> None:
        plan = plan_record_merge(_target(("rope",)), _source((), _record(9)))

        assert plan.kept == ()
