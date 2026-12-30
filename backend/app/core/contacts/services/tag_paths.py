"""Ordering of the tag paths given in one request."""

from collections.abc import Sequence


def placing_paths_first(paths: Sequence[str]) -> list[str]:
    """Order paths so that a tag is placed before a path starts with it.

    ``Family/Cousins`` before ``People/Family`` would create Family at the top
    level, where the second path then conflicts with it. Paths that contradict
    each other have no such order; the rest are still ordered.
    """
    segments = {
        path: [segment.strip().lower() for segment in path.split("/")] for path in paths
    }
    visited: set[str] = set()
    ordered: list[str] = []

    def visit(path: str) -> None:
        if path in visited:
            return
        visited.add(path)
        first = segments[path][0]
        for other, (_, *placed) in segments.items():
            if first in placed:
                visit(other)
        ordered.append(path)

    for path in segments:
        visit(path)
    return ordered
