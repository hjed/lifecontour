"""The order in which one request's tag paths are resolved."""

from itertools import permutations

import pytest

from app.core.contacts.services.tag_paths import placing_paths_first


@pytest.mark.parametrize(
    ("placing", "starting"),
    [
        ("Family/Cousins", "Cousins"),
        ("People/Family", "Family/Cousins"),
        ("People/Family", "family/Cousins"),
        ("People/Family/Cousins", "Cousins/Second"),
    ],
)
def test_a_path_that_places_a_tag_precedes_one_that_starts_with_it(
    placing: str, starting: str
) -> None:
    for paths in permutations([placing, starting, "Work"]):
        ordered = placing_paths_first(paths)

        assert sorted(ordered) == sorted(paths)
        assert ordered.index(placing) < ordered.index(starting)


def test_paths_that_contradict_each_other_keep_their_order() -> None:
    assert placing_paths_first(["A/B", "B/A"]) == ["A/B", "B/A"]
