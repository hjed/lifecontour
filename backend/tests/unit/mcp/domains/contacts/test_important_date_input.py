"""The shapes of an important date an MCP request may send."""

from typing import Any

import pytest
from core_shared.models.contacts.important_date_types import (
    DatePrecision,
    ImportantDateType,
)
from pydantic import ValidationError

from app.mcp.domains.contacts.schemas import ContactUpdateRequest, ImportantDateInput


@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        ({"date": "1990-03-05"}, (1990, 3, 5, DatePrecision.FULL)),
        ({"date": "--02-29"}, (None, 2, 29, DatePrecision.DAY_MONTH)),
        ({"date": "1990"}, (1990, None, None, DatePrecision.YEAR)),
        ({"year": 1990, "month": 3, "day": 5}, (1990, 3, 5, DatePrecision.FULL)),
        ({"month": 3, "day": 5}, (None, 3, 5, DatePrecision.DAY_MONTH)),
        ({"year": 1990, "precision": "year"}, (1990, None, None, DatePrecision.YEAR)),
    ],
)
def test_a_date_is_read_with_its_precision(
    sent: dict[str, Any], expected: tuple[Any, ...]
) -> None:
    given = ImportantDateInput.model_validate({"date_type": "birthday", **sent})

    assert (*given.known_date, given.known_date.precision) == expected


@pytest.mark.parametrize(
    ("sent", "reason"),
    [
        ({"date": "1990-02-29"}, "not a real calendar date"),
        ({"date": "05/03/1990"}, "YYYY-MM-DD"),
        ({"date": "--02-30"}, "not a usable date"),
        ({"year": 1990, "month": 2, "day": 31}, "not a usable date"),
        ({"year": 1990, "month": 3, "day": 0}, "greater than or equal to 1"),
        ({"year": 1990, "month": 2**31, "day": 1}, "less than or equal to 12"),
        ({"year": 2**31}, "less than or equal to 9999"),
        ({"year": 1990, "month": 3}, "give a whole date"),
        ({}, "give a whole date"),
        ({"date": "1990-03-05", "year": 1990}, "not both"),
        ({"date": "1990", "precision": "full"}, "leave precision out"),
    ],
)
def test_an_unusable_date_is_refused_with_the_reason(
    sent: dict[str, Any], reason: str
) -> None:
    with pytest.raises(ValidationError, match=reason):
        ImportantDateInput.model_validate({"date_type": "birthday", **sent})


def test_the_date_type_ignores_case() -> None:
    given = ImportantDateInput.model_validate(
        {"date_type": "First_Met", "date": "2001-01-02"}
    )

    assert given.date_type is ImportantDateType.FIRST_MET


def test_an_unknown_date_type_is_refused_with_the_known_ones() -> None:
    with pytest.raises(ValidationError, match="marriage_anniversary"):
        ImportantDateInput.model_validate(
            {"date_type": "anniversary", "date": "2001-01-02"}
        )


def test_the_request_schema_lists_the_date_types() -> None:
    schema = ContactUpdateRequest.model_json_schema()

    assert schema["$defs"]["ImportantDateType"]["enum"] == [
        date_type.value for date_type in ImportantDateType
    ]
