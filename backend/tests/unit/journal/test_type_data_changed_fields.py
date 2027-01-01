"""Unit tests for type-specific data change diffing (ITER12-002 Phase 2).

``JournalWriteService.update_type_data`` snapshots a type-data row before and
after the update and diffs the tracked fields into ``{field: (old, new)}`` pairs,
which are published on a ``JournalUpdated`` event and projected into journal
history. The pure diff/serialisation helpers are unit-tested here against two
type-specific data tables (MoodData, FitnessData), plus value coercion for the
non-scalar EVENT calendar fields.
"""

from datetime import time
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from core_shared.models.journals import (
    FitnessData,
    JournalValidationError,
    MoodData,
    PlanData,
    PlanDocument,
)

from app.core.journal.services.journal_type_data_helpers import update_plan_type_data
from app.core.journal.services.journal_write_service import (
    diff_collection_rows,
    diff_tracked_fields,
    to_history_value,
)


class TestToHistoryValue:
    def test_none_passes_through(self) -> None:
        assert to_history_value(None) is None

    def test_scalars_pass_through(self) -> None:
        assert to_history_value("x") == "x"
        assert to_history_value(7) == 7
        assert to_history_value(True) is True

    def test_time_is_isoformatted(self) -> None:
        assert to_history_value(time(9, 30)) == "09:30:00"

    def test_uuid_is_stringified(self) -> None:
        u = UUID("12345678-1234-5678-1234-567812345678")
        assert to_history_value(u) == str(u)

    def test_a_list_of_ids_reads_as_plain_ids(self) -> None:
        rope, harness = uuid4(), uuid4()
        assert to_history_value((rope, harness)) == f"{rope}, {harness}"
        assert to_history_value(()) is None

    def test_enum_uses_value(self) -> None:
        from core_shared.models.journals.event_state import EventState

        assert to_history_value(EventState.CONFIRMED) == EventState.CONFIRMED.value


class TestDiffTrackedFieldsMood:
    fields = ("mood_value", "mood_label", "energy_level")

    def test_no_change_returns_empty(self) -> None:
        before = MoodData(journal_id=1, mood_value=5, mood_label="ok", energy_level=3)
        after = MoodData(journal_id=1, mood_value=5, mood_label="ok", energy_level=3)
        assert diff_tracked_fields(before, after, self.fields) == {}

    def test_single_field_change_is_a_pair(self) -> None:
        before = MoodData(journal_id=1, mood_value=5)
        after = MoodData(journal_id=1, mood_value=8)
        changed = diff_tracked_fields(before, after, self.fields)
        assert changed == {"mood_value": (5, 8)}

    def test_multiple_field_changes(self) -> None:
        before = MoodData(journal_id=1, mood_value=5, mood_label="ok")
        after = MoodData(journal_id=1, mood_value=8, mood_label="great")
        changed = diff_tracked_fields(before, after, self.fields)
        assert changed["mood_value"] == (5, 8)
        assert changed["mood_label"] == ("ok", "great")

    def test_setting_from_none(self) -> None:
        before = MoodData(journal_id=1)
        after = MoodData(journal_id=1, energy_level=4)
        assert diff_tracked_fields(before, after, self.fields) == {
            "energy_level": (None, 4)
        }


class TestDiffTrackedFieldsFitness:
    fields = ("distance", "duration", "calories")

    def test_distance_change(self) -> None:
        before = FitnessData(journal_id=1, distance=1000)
        after = FitnessData(journal_id=1, distance=2000)
        assert diff_tracked_fields(before, after, self.fields) == {
            "distance": (1000, 2000)
        }

    def test_no_change_returns_empty(self) -> None:
        before = FitnessData(journal_id=1, distance=1000, calories=50)
        after = FitnessData(journal_id=1, distance=1000, calories=50)
        assert diff_tracked_fields(before, after, self.fields) == {}


class TestDiffTrackedFieldsMissingRow:
    fields = ("mood_value",)

    def test_before_none_treats_all_as_new(self) -> None:
        after = MoodData(journal_id=1, mood_value=3)
        assert diff_tracked_fields(None, after, self.fields) == {
            "mood_value": (None, 3)
        }

    def test_both_none_returns_empty(self) -> None:
        assert diff_tracked_fields(None, None, self.fields) == {}


class TestDiffCollectionRows:
    """Per-row diff of a nested child collection (PLAN documents) into prefixed
    ``{prefix}:{key}:{field}`` history pairs (ITER12-002 Phase 4)."""

    fields = ("url", "title", "description", "order")

    def _doc(self, doc_id: UUID, *, url: str, title: str, order: int = 0):
        return PlanDocument(id=doc_id, journal_id=1, url=url, title=title, order=order)

    def test_no_change_returns_empty(self) -> None:
        doc_id = uuid4()
        before = [self._doc(doc_id, url="u", title="t")]
        after = [self._doc(doc_id, url="u", title="t")]
        assert (
            diff_collection_rows(
                before,
                after,
                key=lambda d: str(d.id),
                prefix="plan:doc",
                fields=self.fields,
            )
            == {}
        )

    def test_edited_row_yields_field_pair(self) -> None:
        doc_id = uuid4()
        before = [self._doc(doc_id, url="u", title="Old")]
        after = [self._doc(doc_id, url="u", title="New")]
        changed = diff_collection_rows(
            before,
            after,
            key=lambda d: str(d.id),
            prefix="plan:doc",
            fields=self.fields,
        )
        assert changed == {f"plan:doc:{doc_id}:title": ("Old", "New")}

    def test_added_row_is_created(self) -> None:
        doc_id = uuid4()
        after = [self._doc(doc_id, url="u", title="t")]
        changed = diff_collection_rows(
            [],
            after,
            key=lambda d: str(d.id),
            prefix="plan:doc",
            fields=self.fields,
        )
        assert changed[f"plan:doc:{doc_id}:url"] == (None, "u")
        assert changed[f"plan:doc:{doc_id}:title"] == (None, "t")

    def test_removed_row_is_deleted(self) -> None:
        doc_id = uuid4()
        before = [self._doc(doc_id, url="u", title="t")]
        changed = diff_collection_rows(
            before,
            [],
            key=lambda d: str(d.id),
            prefix="plan:doc",
            fields=self.fields,
        )
        assert changed[f"plan:doc:{doc_id}:url"] == ("u", None)
        assert changed[f"plan:doc:{doc_id}:title"] == ("t", None)

    def test_field_name_stays_within_history_column_length(self) -> None:
        doc_id = uuid4()
        after = [self._doc(doc_id, url="u", title="t")]
        changed = diff_collection_rows(
            [],
            after,
            key=lambda d: str(d.id),
            prefix="plan:doc",
            fields=self.fields,
        )
        # field_history.field_name is VARCHAR(100); short surrogate keys must fit.
        assert all(len(name) <= 100 for name in changed)


class TestAbseilPitchCollectionSpec:
    """The registered ABSEILING_TRIP collection spec diffs pitches into
    ``abseil:pitch:<pitch_number>:<field>`` history pairs (ITER12-002 Phase 4)."""

    def _spec(self):
        from core_shared.models.journals import JournalType

        from app.core.journal.services.journal_write_service import (
            _TYPE_DATA_COLLECTIONS,
        )

        (spec,) = _TYPE_DATA_COLLECTIONS[JournalType.ABSEILING_TRIP]
        return spec

    def _pitch(self, pitch_number: int, *, height: int):
        from core_shared.models.journals import AbseilPitch

        return AbseilPitch(journal_id=1, pitch_number=pitch_number, height=height)

    def test_edited_pitch_keys_by_pitch_number(self) -> None:
        spec = self._spec()
        before = [self._pitch(1, height=20)]
        after = [self._pitch(1, height=25)]
        changed = diff_collection_rows(
            before, after, key=spec.key, prefix=spec.prefix, fields=spec.fields
        )
        assert changed == {"abseil:pitch:1:height": (20, 25)}

    def test_no_change_returns_empty(self) -> None:
        spec = self._spec()
        before = [self._pitch(1, height=20)]
        after = [self._pitch(1, height=20)]
        changed = diff_collection_rows(
            before, after, key=spec.key, prefix=spec.prefix, fields=spec.fields
        )
        assert changed == {}


class TestUpdatePlanTypeDataValidation:
    """update_plan_type_data validates the free-form payload shape and surfaces
    clean JournalValidationErrors (400) rather than 500s (ITER12-002 P4 review)."""

    def _repo(self) -> AsyncMock:
        repo = AsyncMock()
        repo.find_by_journal_id = AsyncMock(return_value=PlanData(journal_id=1))
        repo.get_documents = AsyncMock(return_value=[])
        repo.save = AsyncMock(return_value=None)
        repo.save_document = AsyncMock(return_value=None)
        repo.delete_document = AsyncMock(return_value=None)
        return repo

    @pytest.mark.asyncio
    async def test_documents_must_be_a_list(self) -> None:
        with pytest.raises(JournalValidationError):
            await update_plan_type_data(1, {"documents": {"url": "u"}}, self._repo())

    @pytest.mark.asyncio
    async def test_each_document_must_be_an_object(self) -> None:
        with pytest.raises(JournalValidationError):
            await update_plan_type_data(
                1, {"documents": ["not-an-object"]}, self._repo()
            )

    @pytest.mark.asyncio
    async def test_document_requires_string_url(self) -> None:
        with pytest.raises(JournalValidationError):
            await update_plan_type_data(
                1, {"documents": [{"title": "t"}]}, self._repo()
            )

    @pytest.mark.asyncio
    async def test_non_string_title_is_rejected(self) -> None:
        with pytest.raises(JournalValidationError):
            await update_plan_type_data(
                1, {"documents": [{"url": "u", "title": 5}]}, self._repo()
            )

    @pytest.mark.asyncio
    async def test_duplicate_urls_in_payload_are_rejected(self) -> None:
        with pytest.raises(JournalValidationError):
            await update_plan_type_data(
                1,
                {"documents": [{"url": "u", "title": "a"}, {"url": "u", "title": "b"}]},
                self._repo(),
            )

    @pytest.mark.asyncio
    async def test_valid_documents_are_saved(self) -> None:
        repo = self._repo()
        await update_plan_type_data(
            1, {"documents": [{"url": "https://x", "title": "X"}]}, repo
        )
        repo.save_document.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_missing_documents_key_is_a_noop(self) -> None:
        repo = self._repo()
        await update_plan_type_data(1, {}, repo)
        repo.save_document.assert_not_awaited()
        repo.delete_document.assert_not_awaited()
