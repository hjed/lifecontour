"""The rule for where a moved list lands among the owner's lists.

``reorder_task_lists`` takes every list the owner has — archived ones included —
with the ids of those **listed**, and answers the new order as ids. The index it
is given counts the listed ones only, because that is the view a person
reorders; the others keep their place relative to their neighbours, so a list
that is listed again returns near where it was.
"""

from datetime import UTC, datetime

import pytest
from core_shared.models.tasks import TaskList, TaskListKind, reorder_task_lists

pytestmark = pytest.mark.unit

ARCHIVED_AT = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


def _list(list_id: int, position: int, *, archived: bool = False) -> TaskList:
    return TaskList(
        id=list_id,
        user_id="user-1",
        name=f"List {list_id}",
        position=position,
        archived_at=ARCHIVED_AT if archived else None,
    )


def _template(list_id: int, position: int) -> TaskList:
    return TaskList(
        id=list_id,
        user_id="user-1",
        name=f"Template {list_id}",
        position=position,
        kind=TaskListKind.TEMPLATE,
    )


def _active(*ids: int) -> list[TaskList]:
    """Active lists in the given order, at positions 0, 1, 2…"""
    return [_list(list_id, position) for position, list_id in enumerate(ids)]


def _reorder(lists: list[TaskList], moved_id: int, index: int) -> list[int]:
    """Reorder with every active working list listed."""
    listed_ids = {
        each.id
        for each in lists
        if each.id is not None and each.is_working_list and not each.is_archived
    }
    return reorder_task_lists(lists, moved_id, index, listed_ids=listed_ids)


class TestMovingAmongActiveLists:
    def test_moves_a_list_down(self) -> None:
        assert _reorder(_active(1, 2, 3, 4), 1, 2) == [2, 3, 1, 4]

    def test_moves_a_list_up(self) -> None:
        assert _reorder(_active(1, 2, 3, 4), 4, 1) == [1, 4, 2, 3]

    def test_moves_a_list_to_the_top(self) -> None:
        assert _reorder(_active(1, 2, 3), 3, 0) == [3, 1, 2]

    def test_moves_a_list_to_the_last_index(self) -> None:
        assert _reorder(_active(1, 2, 3), 1, 2) == [2, 3, 1]

    def test_moving_to_its_own_index_changes_nothing(self) -> None:
        assert _reorder(_active(1, 2, 3), 2, 1) == [1, 2, 3]

    def test_an_index_past_the_end_moves_it_to_the_bottom(self) -> None:
        """A client with a stale view — a list deleted in another tab — still
        lands somewhere sensible rather than being refused."""
        assert _reorder(_active(1, 2, 3), 1, 99) == [2, 3, 1]

    def test_the_only_active_list_stays_where_it_is(self) -> None:
        lists = [_list(1, 0, archived=True), _list(2, 1), _list(3, 2, archived=True)]

        assert _reorder(lists, 2, 0) == [1, 2, 3]
        assert _reorder(lists, 2, 5) == [1, 2, 3]


class TestTheStoredOrderIsRespected:
    def test_lists_are_read_in_position_order_not_input_order(self) -> None:
        lists = [_list(1, 2), _list(2, 0), _list(3, 1)]

        assert _reorder(lists, 1, 0) == [1, 2, 3]

    def test_tied_positions_order_by_id(self) -> None:
        """Concurrent creates can share a position; ``(position, id)`` decides."""
        lists = [_list(3, 0), _list(1, 0), _list(2, 0)]

        assert _reorder(lists, 3, 1) == [1, 3, 2]


class TestArchivedListsKeepTheirPlace:
    # Stored order: A1, X2 (archived), A3, A4, X5 (archived)
    def _lists(self) -> list[TaskList]:
        return [
            _list(1, 0),
            _list(2, 1, archived=True),
            _list(3, 2),
            _list(4, 3),
            _list(5, 4, archived=True),
        ]

    def test_the_index_counts_active_lists_only(self) -> None:
        """Index 1 is the second *active* list (3), not the archived 2."""
        assert _reorder(self._lists(), 4, 1) == [1, 2, 4, 3, 5]

    def test_moving_to_the_top_goes_before_the_first_active_list(self) -> None:
        assert _reorder(self._lists(), 4, 0) == [4, 1, 2, 3, 5]

    def test_moving_to_the_bottom_goes_after_the_last_active_list(self) -> None:
        """A trailing archived list stays below everything it was below."""
        assert _reorder(self._lists(), 1, 2) == [2, 3, 4, 1, 5]
        assert _reorder(self._lists(), 1, 50) == [2, 3, 4, 1, 5]

    def test_moving_to_its_own_place_leaves_an_archived_neighbour_alone(
        self,
    ) -> None:
        """Inserting "before the active list at the index" would hop the
        archived list below the moved one above it; a move that does not change
        the active order changes nothing at all."""
        lists = [_list(1, 0), _list(2, 1, archived=True), _list(3, 2)]

        assert _reorder(lists, 1, 0) == [1, 2, 3]
        assert _reorder(lists, 3, 1) == [1, 2, 3]
        assert _reorder(lists, 3, 9) == [1, 2, 3]

    def test_moving_down_lands_directly_below_its_new_upper_neighbour(
        self,
    ) -> None:
        """An archived list between the new neighbours stays below the moved
        list's old place, not hopped over."""
        lists = [_list(1, 0), _list(2, 1), _list(3, 2, archived=True), _list(4, 3)]

        assert _reorder(lists, 1, 1) == [2, 1, 3, 4]

    def test_moving_up_lands_directly_above_its_new_lower_neighbour(
        self,
    ) -> None:
        lists = [_list(1, 0), _list(2, 1, archived=True), _list(3, 2), _list(4, 3)]

        assert _reorder(lists, 4, 1) == [1, 2, 4, 3]

    def test_a_leading_archived_list_stays_above_a_list_moved_to_the_top(
        self,
    ) -> None:
        lists = [_list(1, 0, archived=True), _list(2, 1), _list(3, 2)]

        assert _reorder(lists, 3, 0) == [1, 3, 2]


class TestTemplatesKeepTheirPlace:
    # Stored order: 1, 2 (template), 3, 4, 5 (template)
    def _lists(self) -> list[TaskList]:
        return [
            _list(1, 0),
            _template(2, 1),
            _list(3, 2),
            _list(4, 3),
            _template(5, 4),
        ]

    def test_the_index_does_not_count_them(self) -> None:
        assert _reorder(self._lists(), 4, 1) == [1, 2, 4, 3, 5]

    def test_moving_down_counts_only_the_lists_passed(self) -> None:
        assert _reorder(self._lists(), 1, 1) == [2, 3, 1, 4, 5]

    def test_moving_past_the_end_stays_above_a_trailing_template(self) -> None:
        assert _reorder(self._lists(), 1, 50) == [2, 3, 4, 1, 5]

    def test_moving_to_its_own_place_changes_nothing(self) -> None:
        assert _reorder(self._lists(), 3, 1) == [1, 2, 3, 4, 5]


class TestUnlistedListsKeepTheirPlace:
    """An active list can be left out of the listing, as a copy for a far-off
    journal is."""

    # Stored order: 1, 2 (unlisted), 3, 4 (archived), 5, 6 (unlisted)
    LISTED = frozenset({1, 3, 5})

    def _lists(self) -> list[TaskList]:
        return [
            _list(1, 0),
            _list(2, 1),
            _list(3, 2),
            _list(4, 3, archived=True),
            _list(5, 4),
            _list(6, 5),
        ]

    def _move(self, moved_id: int, index: int) -> list[int]:
        return reorder_task_lists(
            self._lists(), moved_id, index, listed_ids=self.LISTED
        )

    def test_the_index_does_not_count_them(self) -> None:
        assert self._move(5, 1) == [1, 2, 5, 3, 4, 6]

    def test_moving_past_the_end_stays_above_a_trailing_one(self) -> None:
        assert self._move(1, 50) == [2, 3, 4, 5, 1, 6]

    def test_moving_to_its_own_place_changes_nothing(self) -> None:
        assert self._move(3, 1) == [1, 2, 3, 4, 5, 6]

    def test_an_unlisted_list_moves_up_to_its_index(self) -> None:
        assert self._move(6, 0) == [6, 1, 2, 3, 4, 5]

    def test_an_unlisted_list_moved_up_passes_an_archived_neighbour(self) -> None:
        assert self._move(6, 2) == [1, 2, 3, 4, 6, 5]

    def test_an_unlisted_list_moves_down_below_its_new_neighbour(self) -> None:
        """Counting itself, 2 is second of four; index 2 puts it below 3."""
        assert self._move(2, 2) == [1, 3, 2, 4, 5, 6]


class TestProgrammingErrors:
    """The service resolves and checks the moved list first; these guard it."""

    def test_an_absent_list_is_refused(self) -> None:
        with pytest.raises(ValueError, match="7"):
            _reorder(_active(1, 2), 7, 0)

    def test_an_archived_list_is_refused(self) -> None:
        lists = [_list(1, 0), _list(2, 1, archived=True)]

        with pytest.raises(ValueError, match="archived"):
            _reorder(lists, 2, 0)

    def test_a_template_is_refused(self) -> None:
        with pytest.raises(ValueError, match="template"):
            _reorder([_list(1, 0), _template(2, 1)], 2, 0)

    def test_a_negative_index_is_refused(self) -> None:
        with pytest.raises(ValueError, match="index"):
            _reorder(_active(1, 2), 1, -1)
