"""A task's recurrence setting: how its next copy is dated (spec *Recurring Tasks*).

A recurring task makes a new copy of itself when it is completed. The setting
is one of three modes, each its own frozen type, so a mode can never carry
another mode's data:

- :class:`NoDateRecurrence` — the copy is undated;
- :class:`IntervalRecurrence` — the copy is due a stored interval after the
  completion day;
- :class:`SeriesRecurrence` — the copy is due in the next journal of a series.

Each type names its stored :class:`RecurrenceMode`, the value of
``tasks.recurrence_mode``. Code that branches on the setting ``match``-es over
:data:`TaskRecurrence` and ends in ``assert_never``, so a new mode cannot be
missed silently. :data:`TASK_RECURRENCE_TYPES` is the same union for runtime
``isinstance`` checks, which a ``type`` alias cannot serve.

A :class:`RecurrenceInterval` does its own date arithmetic, on calendar days
already resolved in the user's timezone: :meth:`RecurrenceInterval.after`
dates a copy, and :meth:`RecurrenceInterval.suggested_between` turns a task's
creation → due gap into the interval to pre-fill. A month or year step ends the
month when the month is too short for the day, and a year is twelve months.

Only what a value alone can know is validated here. Whether a series exists and
belongs to the task's owner needs other rows, so it is the service layer's.
"""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum, unique
from typing import ClassVar, assert_never
from uuid import UUID

from .calendar_day import require_calendar_day
from .exceptions import TaskValidationError

_FIELD = "recurrence"


@unique
class RecurrenceMode(StrEnum):
    """The stored mode of a recurrence setting (``tasks.recurrence_mode``)."""

    NO_DATE = "no_date"
    INTERVAL = "interval"
    SERIES = "series"


@unique
class RecurrenceIntervalUnit(StrEnum):
    """The unit of an interval after completion (``recurrence_interval_unit``)."""

    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


@dataclass(frozen=True, kw_only=True)
class RecurrenceInterval:
    """An interval as the user entered it: "2 weeks" stays two weeks.

    Kept as a count and a unit rather than a ``timedelta``, because a month or a
    year is not a fixed number of days.
    """

    count: int
    unit: RecurrenceIntervalUnit

    def __post_init__(self) -> None:
        """Refuse a count below one and anything not already parsed."""
        if isinstance(self.count, bool) or not isinstance(self.count, int):
            raise TaskValidationError(
                _FIELD, f"Interval count must be a whole number, got {self.count!r}"
            )
        if self.count < 1:
            raise TaskValidationError(_FIELD, "Interval count must be at least 1")
        if not isinstance(self.unit, RecurrenceIntervalUnit):
            raise TaskValidationError(
                _FIELD,
                f"Interval unit must be a RecurrenceIntervalUnit, got {self.unit!r}",
            )

    @classmethod
    def suggested_between(
        cls, created_on: date, due_on: date
    ) -> RecurrenceInterval | None:
        """The interval to pre-fill for a task created and due on these days.

        The gap is given in the largest unit whose step from ``created_on``
        lands exactly on ``due_on`` — years, then months, then weeks, then
        days — so the suggestion re-dates the task to the day the user chose:
        1 Nov → 15 Nov is "2 weeks", 1 Feb → 1 Mar is "1 month". ``None`` when
        the task is not due after the day it was created.
        """
        require_calendar_day("created_on", created_on)
        require_calendar_day("due_on", due_on)
        if due_on <= created_on:
            return None
        months = _months_between(created_on, due_on)
        if months >= 1 and _step_months(created_on, months) == due_on:
            if months % 12 == 0:
                return cls(count=months // 12, unit=RecurrenceIntervalUnit.YEAR)
            return cls(count=months, unit=RecurrenceIntervalUnit.MONTH)
        days = (due_on - created_on).days
        if days % 7 == 0:
            return cls(count=days // 7, unit=RecurrenceIntervalUnit.WEEK)
        return cls(count=days, unit=RecurrenceIntervalUnit.DAY)

    def after(self, day: date) -> date:
        """The day this interval falls after ``day``: a copy completed then is due.

        A month or year step keeps the day of the month, or lands on the last
        day of a month too short for it: 31 Jan + 1 month is the end of
        February. A year is twelve months, so 29 Feb + 1 year is 28 Feb.
        """
        require_calendar_day("day", day)
        match self.unit:
            case RecurrenceIntervalUnit.DAY:
                return day + timedelta(days=self.count)
            case RecurrenceIntervalUnit.WEEK:
                return day + timedelta(weeks=self.count)
            case RecurrenceIntervalUnit.MONTH:
                return _step_months(day, self.count)
            case RecurrenceIntervalUnit.YEAR:
                return _step_months(day, 12 * self.count)
            case _:
                assert_never(self.unit)


def _month_index(day: date) -> int:
    return day.year * 12 + day.month - 1


def _months_between(start: date, end: date) -> int:
    return _month_index(end) - _month_index(start)


def _step_months(day: date, months: int) -> date:
    year, month_offset = divmod(_month_index(day) + months, 12)
    month = month_offset + 1
    _, days_in_month = calendar.monthrange(year, month)
    return date(year, month, min(day.day, days_in_month))


@dataclass(frozen=True)
class NoDateRecurrence:
    """Each copy is undated."""

    mode: ClassVar[RecurrenceMode] = RecurrenceMode.NO_DATE


@dataclass(frozen=True, kw_only=True)
class IntervalRecurrence:
    """Each copy is due ``interval`` after the day its predecessor was completed."""

    mode: ClassVar[RecurrenceMode] = RecurrenceMode.INTERVAL
    interval: RecurrenceInterval

    def __post_init__(self) -> None:
        """Refuse an interval that was not built as one."""
        if not isinstance(self.interval, RecurrenceInterval):
            raise TaskValidationError(
                _FIELD, f"Interval must be a RecurrenceInterval, got {self.interval!r}"
            )


@dataclass(frozen=True, kw_only=True)
class SeriesRecurrence:
    """Each copy is due in the next journal of the series ``series_id``."""

    mode: ClassVar[RecurrenceMode] = RecurrenceMode.SERIES
    series_id: UUID

    def __post_init__(self) -> None:
        """Refuse a series id that was not parsed into a ``UUID``."""
        if not isinstance(self.series_id, UUID):
            raise TaskValidationError(
                _FIELD, f"Series id must be a UUID, got {self.series_id!r}"
            )


type TaskRecurrence = NoDateRecurrence | IntervalRecurrence | SeriesRecurrence

TASK_RECURRENCE_TYPES: tuple[
    type[NoDateRecurrence], type[IntervalRecurrence], type[SeriesRecurrence]
] = (
    NoDateRecurrence,
    IntervalRecurrence,
    SeriesRecurrence,
)
