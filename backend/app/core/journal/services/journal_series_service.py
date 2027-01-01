"""Service layer for journal series operations.

Wraps series create/update/delete and journal<->series membership in explicit
units of work so each write commits before the response is sent, keeping
transaction ownership in the service layer rather than the controller.
"""

from datetime import datetime
from uuid import UUID

from core_shared.models.history import Provenance
from core_shared.models.journals import (
    JournalNotFoundError,
    JournalSeriesNotFoundError,
    JournalValidationError,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.models.journal_series import JournalSeries, ListedSeries
from app.core.journal.models.repositories import (
    JournalRepository,
    JournalSeriesRepository,
)
from app.core.journal.services.journal_date_resolver import (
    JournalDateResolver,
    local_day_window,
    today_in,
)
from app.core.tasks.services.task_event_cancellation_service import (
    TaskEventCancellationService,
)
from app.core.tasks.services.task_series_recurrence_service import (
    TaskSeriesRecurrenceService,
)
from app.infrastructure.unit_of_work import transactional


def parse_series_id(series_id: str) -> UUID:
    """Parse a series id string, mapping malformed input to not-found.

    Shared by the REST controller and MCP tools: a syntactically invalid id
    can't refer to an existing series, so it surfaces as a 404 rather than a
    parse error.
    """
    try:
        return UUID(series_id)
    except ValueError as e:
        raise JournalSeriesNotFoundError(series_id) from e


class JournalSeriesService:
    """Service for persisting journal series as committed units of work."""

    def __init__(
        self,
        series_repo: JournalSeriesRepository,
        journal_repo: JournalRepository,
        date_resolver: JournalDateResolver,
        task_series_recurrence: TaskSeriesRecurrenceService,
        task_event_cancellation: TaskEventCancellationService,
    ) -> None:
        self.series_repo = series_repo
        self.journal_repo = journal_repo
        self.date_resolver = date_resolver
        self.task_series_recurrence = task_series_recurrence
        self.task_event_cancellation = task_event_cancellation

    async def get_series(self, series_id: UUID, user_id: str) -> JournalSeries:
        """Get a series by ID.

        Raises:
            JournalSeriesNotFoundError: If the series doesn't exist for the user.
        """
        series = await self.series_repo.find_by_id(series_id, user_id)
        if series is None:
            raise JournalSeriesNotFoundError(str(series_id))
        return series

    async def list_series(
        self, user_id: str, now: datetime | None = None
    ) -> list[ListedSeries]:
        """List all series for a user, ordered by name, each active or not today."""
        tz = await self.date_resolver.timezone_for(user_id)
        active_ids = await self.series_repo.find_active_ids(
            user_id, today_start=local_day_window(today_in(tz, now), tz).start
        )
        return [
            ListedSeries(series=series, is_active=series.id in active_ids)
            for series in await self.series_repo.find_all(user_id)
        ]

    async def get_series_for_journal(
        self, journal_id: int, user_id: str
    ) -> list[JournalSeries]:
        """List all series a journal belongs to."""
        return await self.series_repo.get_series_for_journal(journal_id, user_id)

    async def get_member_journal_ids(self, series_id: UUID, user_id: str) -> list[int]:
        """Get member journal IDs for a series the user owns.

        Raises:
            JournalSeriesNotFoundError: If the series doesn't exist for the user.
        """
        await self.get_series(series_id, user_id)
        return await self.series_repo.get_member_journal_ids(series_id)

    @transactional
    async def create_series(
        self,
        series: JournalSeries,
        transaction: AsyncConnection,
    ) -> JournalSeries:
        """Persist a new journal series."""
        return await self.series_repo.save(series)

    @transactional
    async def update_series(
        self,
        series_id: UUID,
        user_id: str,
        name: str,
        description: str | None,
        transaction: AsyncConnection,
    ) -> JournalSeries:
        """Rename/re-describe a series.

        Raises:
            JournalSeriesNotFoundError: If the series doesn't exist for the user.
            JournalValidationError: If the new name is blank or too long.
        """
        series = await self.get_series(series_id, user_id)
        try:
            series.rename(name=name, description=description)
        except ValueError as e:
            raise JournalValidationError("name", str(e)) from e
        return await self.series_repo.save(series)

    @transactional
    async def delete_series(
        self,
        series_id: UUID,
        user_id: str,
        transaction: AsyncConnection,
        *,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> None:
        """Delete a series. Memberships cascade; member journals are untouched.

        Tasks that recur in it stay on their journals and stop recurring, each
        recording the change as made by ``source`` and ``changed_by``.

        Raises:
            JournalSeriesNotFoundError: If the series doesn't exist for the user.
        """
        if not await self.series_repo.lock_series([series_id], user_id):
            raise JournalSeriesNotFoundError(str(series_id))
        await self.task_series_recurrence.stop_recurring(
            series_id=series_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )
        await self.series_repo.delete(series_id, user_id)

    @transactional
    async def add_journal_to_series(
        self,
        series_id: UUID,
        journal_id: int,
        user_id: str,
        transaction: AsyncConnection,
        *,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> None:
        """Add a journal to a series after validating ownership of both.

        A recurring task waiting since its event was cancelled may carry on in
        the new journal, recorded as made by ``source`` and ``changed_by``.

        Raises:
            JournalSeriesNotFoundError: If the series doesn't exist for the user.
            JournalNotFoundError: If the journal doesn't exist or belongs to
                another user (not distinguished, to avoid leaking existence).
        """
        await self.get_series(series_id, user_id)
        journal = await self.journal_repo.find_by_id(journal_id)
        if journal is None or journal.user_id != user_id:
            raise JournalNotFoundError(journal_id)
        if await self.series_repo.add_member(series_id, journal_id):
            await self.task_event_cancellation.settle(
                [series_id],
                user_id=user_id,
                transaction=transaction,
                source=source,
                changed_by=changed_by,
            )

    @transactional
    async def remove_journal_from_series(
        self,
        series_id: UUID,
        journal_id: int,
        user_id: str,
        transaction: AsyncConnection,
    ) -> None:
        """Remove a journal from a series (idempotent).

        Raises:
            JournalSeriesNotFoundError: If the series doesn't exist for the user.
        """
        await self.get_series(series_id, user_id)
        await self.series_repo.remove_member(series_id, journal_id)
