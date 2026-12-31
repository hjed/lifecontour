"""Unit tests for a template's series attachment and its regeneration mode.

The attachment holds the series and the mode together, so a template can never
have one without the other. Whether the series exists and is the owner's needs
other rows, so that is a service rule.
"""

from typing import Any
from uuid import UUID

import pytest
from core_shared.models.tasks import (
    RegenerationMode,
    SeriesAttachment,
    TaskListValidationError,
)

pytestmark = pytest.mark.unit

SERIES_ID = UUID("0b8f7c1e-5d0a-4a53-9a3e-2f1f5a0c7d11")


def test_the_stored_modes_are_pinned() -> None:
    """They are ``task_lists.regeneration_mode`` values, so a renamed one would
    leave rows the entity cannot read back."""
    assert {mode.value for mode in RegenerationMode} == {
        "each_journal",
        "after_previous",
    }


@pytest.mark.parametrize("mode", list(RegenerationMode))
def test_an_attachment_carries_its_series_and_mode(mode: RegenerationMode) -> None:
    attachment = SeriesAttachment(series_id=SERIES_ID, mode=mode)

    assert attachment.series_id == SERIES_ID
    assert attachment.mode is mode


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"series_id": str(SERIES_ID)}, "attached_series_id"),
        ({"series_id": None}, "attached_series_id"),
        ({"mode": "each_journal"}, "regeneration_mode"),
        ({"mode": None}, "regeneration_mode"),
    ],
)
def test_an_unparsed_value_is_refused(overrides: dict[str, Any], field: str) -> None:
    values: dict[str, Any] = {
        "series_id": SERIES_ID,
        "mode": RegenerationMode.EACH_JOURNAL,
    }

    with pytest.raises(TaskListValidationError) as exc_info:
        SeriesAttachment(**{**values, **overrides})

    assert exc_info.value.field == field
