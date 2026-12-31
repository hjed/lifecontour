"""A template list's attachment to a series (spec *Series Template Lists*).

The series and the regeneration mode are one value, so a template cannot have
one without the other. Whether the series exists and belongs to the template's
owner needs other rows, so it is the service layer's.
"""

from dataclasses import dataclass
from enum import StrEnum, unique
from uuid import UUID

from .exceptions import TaskListValidationError


@unique
class RegenerationMode(StrEnum):
    """When an attached template is copied (``task_lists.regeneration_mode``)."""

    EACH_JOURNAL = "each_journal"
    AFTER_PREVIOUS = "after_previous"


@dataclass(frozen=True, kw_only=True)
class SeriesAttachment:
    """The one series a template is attached to, and when it is copied for it.

    Attributes:
        series_id: The series whose journals get copies
        mode: For each journal when it is created, or for the next journal
            once the previous one has passed
    """

    series_id: UUID
    mode: RegenerationMode

    def __post_init__(self) -> None:
        """Refuse a series id or a mode that was not parsed."""
        if not isinstance(self.series_id, UUID):
            raise TaskListValidationError(
                "attached_series_id",
                f"Series id must be a UUID, got {self.series_id!r}",
            )
        if not isinstance(self.mode, RegenerationMode):
            raise TaskListValidationError(
                "regeneration_mode",
                f"Mode must be a RegenerationMode, got {self.mode!r}",
            )
