"""Unit tests for the recurrence setting's value objects.

A recurrence setting is one of three modes (spec *Recurring Tasks*), each its
own type so a mode can never carry another mode's data. Only the interval has
rules of its own: its arithmetic, its suggestion, and its refusals. Whether a
series exists and is the user's needs other rows.
"""

from datetime import date, datetime
from typing import Any
from uuid import uuid4

import pytest
from core_shared.models.tasks import (
    TASK_RECURRENCE_TYPES,
    IntervalRecurrence,
    NoDateRecurrence,
    RecurrenceInterval,
    RecurrenceIntervalUnit,
    RecurrenceMode,
    SeriesRecurrence,
    TaskValidationError,
)

pytestmark = pytest.mark.unit


class TestRecurrenceInterval:
    """Days, weeks, months or years, at least one of them."""

    @pytest.mark.parametrize("unit", list(RecurrenceIntervalUnit))
    def test_every_unit_is_accepted(self, unit: RecurrenceIntervalUnit) -> None:
        interval = RecurrenceInterval(count=1, unit=unit)

        assert (interval.count, interval.unit) == (1, unit)

    def test_the_units_are_the_stored_keys(self) -> None:
        """Pinned: the keys are what the database CHECK accepts."""
        assert [unit.value for unit in RecurrenceIntervalUnit] == [
            "day",
            "week",
            "month",
            "year",
        ]

    @pytest.mark.parametrize("count", [0, -3])
    def test_a_count_below_one_is_refused(self, count: int) -> None:
        with pytest.raises(TaskValidationError) as exc_info:
            RecurrenceInterval(count=count, unit=RecurrenceIntervalUnit.WEEK)

        assert exc_info.value.field == "recurrence"

    @pytest.mark.parametrize("count", [True, 2.0, "2"])
    def test_a_count_that_is_not_an_int_is_refused(self, count: Any) -> None:
        """``bool`` subclasses ``int``, so it is refused by name."""
        with pytest.raises(TaskValidationError) as exc_info:
            RecurrenceInterval(count=count, unit=RecurrenceIntervalUnit.WEEK)

        assert exc_info.value.field == "recurrence"

    def test_a_bare_string_unit_is_refused(self) -> None:
        """Surfaces parse into the enum first, as they do for ``TaskIcon``."""
        with pytest.raises(TaskValidationError) as exc_info:
            RecurrenceInterval(count=2, unit="week")  # type: ignore[arg-type]

        assert exc_info.value.field == "recurrence"


_DAY = RecurrenceIntervalUnit.DAY
_WEEK = RecurrenceIntervalUnit.WEEK
_MONTH = RecurrenceIntervalUnit.MONTH
_YEAR = RecurrenceIntervalUnit.YEAR


class TestIntervalAfter:
    """A copy is due the completion day plus the interval."""

    @pytest.mark.parametrize(
        ("count", "unit", "expected"),
        [
            (3, _DAY, date(2026, 11, 4)),
            (2, _WEEK, date(2026, 11, 15)),
            (1, _MONTH, date(2026, 12, 1)),
            (1, _YEAR, date(2027, 11, 1)),
        ],
    )
    def test_each_unit_steps_from_an_ordinary_day(
        self, count: int, unit: RecurrenceIntervalUnit, expected: date
    ) -> None:
        interval = RecurrenceInterval(count=count, unit=unit)

        assert interval.after(date(2026, 11, 1)) == expected

    @pytest.mark.parametrize(
        ("day", "months", "expected"),
        [
            (date(2026, 1, 31), 1, date(2026, 2, 28)),
            (date(2024, 1, 31), 1, date(2024, 2, 29)),
            (date(2026, 3, 31), 1, date(2026, 4, 30)),
            (date(2026, 8, 31), 6, date(2027, 2, 28)),
            (date(2026, 11, 30), 3, date(2027, 2, 28)),
            (date(2026, 12, 15), 1, date(2027, 1, 15)),
            (date(2026, 12, 15), 13, date(2028, 1, 15)),
        ],
    )
    def test_a_month_step_keeps_the_day_or_ends_the_month(
        self, day: date, months: int, expected: date
    ) -> None:
        """A day the target month lacks lands on that month's last day."""
        interval = RecurrenceInterval(count=months, unit=_MONTH)

        assert interval.after(day) == expected

    @pytest.mark.parametrize(
        ("years", "expected"),
        [(1, date(2025, 2, 28)), (4, date(2028, 2, 29))],
    )
    def test_a_year_from_a_leap_day_follows_the_month_rule(
        self, years: int, expected: date
    ) -> None:
        """A year is twelve months, so 29 Feb ends February when it must."""
        interval = RecurrenceInterval(count=years, unit=_YEAR)

        assert interval.after(date(2024, 2, 29)) == expected

    def test_an_instant_is_refused(self) -> None:
        """An instant means the caller skipped the user's timezone."""
        interval = RecurrenceInterval(count=1, unit=_DAY)

        with pytest.raises(TypeError):
            interval.after(datetime(2026, 11, 1, 9, 0))


_SUGGESTIONS = [
    pytest.param(date(2026, 11, 1), date(2026, 11, 15), 2, _WEEK, id="spec-example"),
    pytest.param(date(2026, 11, 1), date(2026, 11, 20), 19, _DAY, id="days"),
    pytest.param(date(2026, 11, 1), date(2026, 11, 8), 1, _WEEK, id="one-week"),
    pytest.param(
        date(2026, 2, 1), date(2026, 3, 1), 1, _MONTH, id="month-over-four-weeks"
    ),
    pytest.param(date(2026, 1, 29), date(2026, 2, 28), 1, _MONTH, id="29-jan"),
    pytest.param(date(2026, 1, 30), date(2026, 2, 28), 1, _MONTH, id="30-jan"),
    pytest.param(date(2026, 1, 31), date(2026, 2, 28), 1, _MONTH, id="31-jan"),
    pytest.param(
        date(2026, 1, 31), date(2026, 3, 1), 29, _DAY, id="past-the-month-end"
    ),
    pytest.param(
        date(2026, 2, 28), date(2026, 3, 31), 31, _DAY, id="no-end-of-month-anchor"
    ),
    pytest.param(date(2026, 1, 15), date(2026, 3, 15), 2, _MONTH, id="months"),
    pytest.param(
        date(2026, 1, 15), date(2027, 3, 15), 14, _MONTH, id="months-over-a-year"
    ),
    pytest.param(date(2026, 11, 1), date(2028, 11, 1), 2, _YEAR, id="years"),
    pytest.param(date(2024, 2, 29), date(2025, 2, 28), 1, _YEAR, id="leap-day"),
]


class TestSuggestedInterval:
    """The creation → due gap, in the largest unit that lands on the due day."""

    @pytest.mark.parametrize(("created_on", "due_on", "count", "unit"), _SUGGESTIONS)
    def test_the_gap_is_suggested_in_its_largest_exact_unit(
        self,
        created_on: date,
        due_on: date,
        count: int,
        unit: RecurrenceIntervalUnit,
    ) -> None:
        suggestion = RecurrenceInterval.suggested_between(created_on, due_on)

        assert suggestion == RecurrenceInterval(count=count, unit=unit)

    @pytest.mark.parametrize(("created_on", "due_on", "count", "unit"), _SUGGESTIONS)
    def test_the_suggestion_dates_a_copy_on_the_due_day(
        self,
        created_on: date,
        due_on: date,
        count: int,
        unit: RecurrenceIntervalUnit,
    ) -> None:
        """Pre-filled, the interval re-dates the task to the day the user chose."""
        suggestion = RecurrenceInterval.suggested_between(created_on, due_on)

        assert suggestion is not None
        assert suggestion.after(created_on) == due_on

    @pytest.mark.parametrize(
        "due_on",
        [date(2026, 11, 1), date(2026, 10, 31)],
        ids=["same-day", "before-creation"],
    )
    def test_no_gap_suggests_nothing(self, due_on: date) -> None:
        assert RecurrenceInterval.suggested_between(date(2026, 11, 1), due_on) is None

    def test_an_instant_is_refused(self) -> None:
        """The creation time must be converted to the user's day first."""
        with pytest.raises(TypeError):
            RecurrenceInterval.suggested_between(
                datetime(2026, 11, 1, 9, 0), date(2026, 11, 15)
            )


class TestRecurrenceModes:
    """Each value object names its own stored mode."""

    def test_each_type_has_its_own_mode(self) -> None:
        modes = [recurrence_type.mode for recurrence_type in TASK_RECURRENCE_TYPES]

        assert sorted(modes) == sorted(RecurrenceMode)

    def test_the_modes_are_the_stored_keys(self) -> None:
        """Pinned: the keys are what the database CHECK accepts."""
        assert NoDateRecurrence.mode == "no_date"
        assert IntervalRecurrence.mode == "interval"
        assert SeriesRecurrence.mode == "series"

    def test_series_mode_carries_its_series(self) -> None:
        series_id = uuid4()

        assert SeriesRecurrence(series_id=series_id).series_id == series_id

    def test_interval_mode_carries_its_interval(self) -> None:
        interval = RecurrenceInterval(count=3, unit=RecurrenceIntervalUnit.MONTH)

        assert IntervalRecurrence(interval=interval).interval == interval

    def test_a_series_id_must_be_a_uuid(self) -> None:
        """A string id here means a caller skipped parsing it."""
        with pytest.raises(TaskValidationError) as exc_info:
            SeriesRecurrence(series_id=str(uuid4()))  # type: ignore[arg-type]

        assert exc_info.value.field == "recurrence"

    def test_interval_mode_needs_a_recurrence_interval(self) -> None:
        with pytest.raises(TaskValidationError) as exc_info:
            IntervalRecurrence(interval=(2, "week"))  # type: ignore[arg-type]

        assert exc_info.value.field == "recurrence"
