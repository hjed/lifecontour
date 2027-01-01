"""One journal series taking over another, however that came about.

A series merge and a split recurrence's fold end the same way: the absorbed
series' recurrences, journals and recurring tasks go to the survivor, then its
row goes. Both hold the two series rows before they call this.
"""

from dataclasses import dataclass
from uuid import UUID

from core_shared.models.history import Provenance
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.models.journal_series import JournalSeries
from app.core.journal.models.repositories import JournalSeriesRepository
from app.core.tasks.adapters.sql.task_recurrence_repository import (
    SqlTaskRecurrenceRepository,
)
from app.core.tasks.services.task_event_cancellation_service import (
    task_event_cancellation_on,
)
from app.core.tasks.services.task_series_recurrence_service import (
    TaskSeriesRecurrenceService,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
from app.infrastructure.unit_of_work import transactional


@dataclass(frozen=True)
class AbsorbedTasks:
    """The tasks an absorbed series brought to the survivor."""

    user_id: str
    survivor_series_id: UUID
    moved_task_ids: list[int]


class SeriesAbsorber:
    """Moves everything one series holds onto another, then deletes it."""

    def __init__(
        self,
        series_repo: JournalSeriesRepository,
        task_series_recurrence: TaskSeriesRecurrenceService,
    ) -> None:
        self.series_repo = series_repo
        self.task_series_recurrence = task_series_recurrence

    @transactional
    async def absorb(
        self,
        absorbed: JournalSeries,
        into_series_id: UUID,
        *,
        settle_waiting: bool = True,
        transaction: AsyncConnection,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> AbsorbedTasks:
        """Move ``absorbed``'s recurrences, journals and tasks, then delete it.

        The alias comes first: it locks every recurrence key ``absorbed``
        answers for, so no sync can add a journal to it between the move and
        the delete, where the delete would drop it.
        """
        assert absorbed.id is not None
        await self.series_repo.alias_recurrences(absorbed, into_series_id)
        await self.series_repo.move_members(absorbed.id, into_series_id)
        moved_task_ids = await self.task_series_recurrence.follow_survivor(
            absorbed_series_id=absorbed.id,
            survivor_series_id=into_series_id,
            user_id=absorbed.user_id,
            settle_waiting=settle_waiting,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )
        await self.series_repo.delete(absorbed.id, absorbed.user_id)
        return AbsorbedTasks(absorbed.user_id, into_series_id, moved_task_ids)

    async def settle_survivor(
        self,
        absorbed: AbsorbedTasks,
        *,
        transaction: AsyncConnection,
        source: Provenance,
        changed_by: str,
    ) -> None:
        """Finish an absorption that left the survivor's settling to its caller."""
        await self.task_series_recurrence.settle_survivor(
            survivor_series_id=absorbed.survivor_series_id,
            moved_task_ids=absorbed.moved_task_ids,
            user_id=absorbed.user_id,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )

    @transactional
    async def adopt_recurrence(
        self,
        *,
        user_id: str,
        calendar_id: UUID,
        recurring_event_id: str,
        into_recurring_event_id: str,
        into_split_recurring_event_id: str | None = None,
        settle_waiting: bool = True,
        transaction: AsyncConnection,
        source: Provenance = Provenance.SYSTEM,
        changed_by: str = "system",
    ) -> AbsorbedTasks | None:
        """Fold a split-off recurrence into the old recurrence's series.

        See :meth:`JournalSeriesRepository.adopt_recurrence`. A series already
        started for the new recurrence is absorbed.
        """
        adoption = await self.series_repo.adopt_recurrence(
            user_id=user_id,
            calendar_id=calendar_id,
            recurring_event_id=recurring_event_id,
            into_recurring_event_id=into_recurring_event_id,
            into_split_recurring_event_id=into_split_recurring_event_id,
        )
        if adoption is None or adoption.to_absorb is None:
            return None
        return await self.absorb(
            adoption.to_absorb,
            adoption.into_series_id,
            settle_waiting=settle_waiting,
            transaction=transaction,
            source=source,
            changed_by=changed_by,
        )


def series_absorber_on(
    connection: AsyncConnection, event_publisher: OutboxEventPublisher
) -> SeriesAbsorber:
    """A ``SeriesAbsorber`` over real adapters on one connection, outside Dishka.

    For the inbound sync's processor, which is built by hand.
    """
    return SeriesAbsorber(
        series_repo=SqlJournalSeriesRepository(connection),
        task_series_recurrence=TaskSeriesRecurrenceService(
            task_recurrence_repo=SqlTaskRecurrenceRepository(connection),
            task_event_cancellation=task_event_cancellation_on(
                connection, event_publisher
            ),
            event_publisher=event_publisher,
        ),
    )
