"""The guard every pure task date rule puts on the days it is given.

The task date rules take calendar days already resolved in the acting user's
timezone, never instants, so each refuses an instant at the door.
"""

import datetime

__all__ = ["require_calendar_day"]


def require_calendar_day(name: str, value: object) -> None:
    """Refuse anything but a calendar date, ``datetime`` included.

    ``datetime`` subclasses ``date``, so it is refused by name, as
    ``Task._validate_due_date`` does: an instant here means a caller skipped
    converting into the user's timezone, and comparing it with a ``date`` would
    raise anyway — later, and further from the mistake.
    """
    if isinstance(value, datetime.datetime) or not isinstance(value, datetime.date):
        raise TypeError(f"{name} must be a calendar date, got {value!r}")
