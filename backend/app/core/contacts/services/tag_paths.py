"""Ordering of the tag paths given in one request."""

from collections.abc import Sequence
from graphlib import CycleError, TopologicalSorter


def placing_paths_first(paths: Sequence[str]) -> list[str]:
    """Order paths so that a tag is placed before a path starts with it.

    ``Family/Cousins`` before ``People/Family`` would create Family at the top
    level, where the second path then conflicts with it. Paths that contradict
    each other have no such order and are returned as given.
    """
    segments = {
        path: [segment.strip().lower() for segment in path.split("/")] for path in paths
    }
    sorter = TopologicalSorter(
        {
            path: [
                other
                for other in segments
                if other != path and first in segments[other][1:]
            ]
            for path, (first, *_) in segments.items()
        }
    )
    try:
        return list(sorter.static_order())
    except CycleError:
        return list(paths)
