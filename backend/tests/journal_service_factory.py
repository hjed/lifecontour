"""One way for tests to build a real ``JournalService`` — and the tasks domain's
half of a journal merge — by hand.

Production resolves the service from Dishka (``JournalProvider``). Tests that
drive it on their own connection used to spell out its collaborators at every
site, so each new required collaborator meant editing every one of them. This
factory is that spelling, once: real adapters over the given connection unless
a test overrides one to stage a race or isolate a failure.

**The delete's tasks-domain half defaults to the real thing**, built over the
same anchor repository and publisher the service holds. A test that stages the
guard with a double therefore gets a deletion service over that double too, so
the two halves of a delete can never be reading different ports.
"""

from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.calendar_info_repository import (
    SqlCalendarInfoRepository,
)
from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository
from app.core.journal.adapters.sql.journal_series_repository import (
    SqlJournalSeriesRepository,
)
from app.core.journal.models.repositories import (
    JournalContactRelationshipRepository,
    JournalRepository,
)
from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.journal.services.journal_merge_service import journal_merge_service_on
from app.core.journal.services.journal_series_merge_service import (
    JournalSeriesMergeService,
)
from app.core.journal.services.journal_series_service import JournalSeriesService
from app.core.journal.services.journal_service import JournalService
from app.core.journal.services.journal_tag_hierarchy_service import (
    JournalTagHierarchyService,
)
from app.core.journal.services.series_absorber import series_absorber_on
from app.core.settings.adapters.sql.user_settings_repository import (
    SqlUserSettingsRepository,
)
from app.core.tasks.adapters.sql.task_anchor_repository import SqlTaskAnchorRepository
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_recurrence_repository import (
    SqlTaskRecurrenceRepository,
)
from app.core.tasks.models.repositories import TaskAnchorRepository, TaskListRepository
from app.core.tasks.services.task_event_cancellation_service import (
    task_event_cancellation_on,
)
from app.core.tasks.services.task_journal_deletion_service import (
    TaskJournalDeletionService,
)
from app.core.tasks.services.task_journal_merge_service import (
    TaskJournalMergeService,
)
from app.core.tasks.services.task_series_recurrence_service import (
    TaskSeriesRecurrenceService,
)
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher


def build_journal_service(
    connection: AsyncConnection,
    *,
    journal_repo: JournalRepository | None = None,
    event_publisher: OutboxEventPublisher | None = None,
    contact_relationship_repo: JournalContactRelationshipRepository | None = None,
    tag_hierarchy: JournalTagHierarchyService | None = None,
    task_anchor_repo: TaskAnchorRepository | None = None,
    task_journal_deletion: TaskJournalDeletionService | None = None,
) -> JournalService:
    """A ``JournalService`` over real adapters on ``connection``.

    Each argument replaces one collaborator; anything left out is the real
    adapter on the same connection, so the service and everything it writes
    share the test's unit of work.
    """
    publisher = event_publisher or OutboxEventPublisher(connection)
    anchors = task_anchor_repo or SqlTaskAnchorRepository(connection)
    return JournalService(
        journal_repo=journal_repo or SqlJournalRepository(connection),
        event_publisher=publisher,
        contact_relationship_repo=contact_relationship_repo,
        tag_hierarchy=tag_hierarchy,
        task_anchor_repo=anchors,
        task_journal_deletion=task_journal_deletion
        or TaskJournalDeletionService(
            task_anchor_repo=anchors,
            task_list_repo=SqlTaskListRepository(connection),
            event_publisher=publisher,
        ),
    )


def build_task_journal_merge_service(
    connection: AsyncConnection,
    *,
    task_anchor_repo: TaskAnchorRepository | None = None,
    task_list_repo: TaskListRepository | None = None,
    event_publisher: OutboxEventPublisher | None = None,
) -> TaskJournalMergeService:
    """The tasks domain's half of a merge over real adapters on ``connection``.

    Each argument replaces one collaborator, for a test that stages a race or
    reads what was published; anything left out is the real adapter.
    """
    return TaskJournalMergeService(
        task_anchor_repo=task_anchor_repo or SqlTaskAnchorRepository(connection),
        task_list_repo=task_list_repo or SqlTaskListRepository(connection),
        task_event_cancellation=task_event_cancellation_on(
            connection, event_publisher or OutboxEventPublisher(connection)
        ),
        event_publisher=event_publisher or OutboxEventPublisher(connection),
    )


def build_journal_series_service(connection: AsyncConnection) -> JournalSeriesService:
    """A ``JournalSeriesService`` over real adapters on ``connection``."""
    return JournalSeriesService(
        series_repo=SqlJournalSeriesRepository(connection),
        journal_repo=SqlJournalRepository(connection),
        date_resolver=JournalDateResolver(SqlUserSettingsRepository(connection)),
        task_series_recurrence=TaskSeriesRecurrenceService(
            task_recurrence_repo=SqlTaskRecurrenceRepository(connection),
            task_event_cancellation=task_event_cancellation_on(
                connection, OutboxEventPublisher(connection)
            ),
            event_publisher=OutboxEventPublisher(connection),
        ),
        task_event_cancellation=task_event_cancellation_on(
            connection, OutboxEventPublisher(connection)
        ),
    )


def build_journal_series_merge_service(
    connection: AsyncConnection,
) -> JournalSeriesMergeService:
    """A ``JournalSeriesMergeService`` over real adapters on ``connection``."""
    publisher = OutboxEventPublisher(connection)
    return JournalSeriesMergeService(
        series_repo=SqlJournalSeriesRepository(connection),
        journal_repo=SqlJournalRepository(connection),
        calendar_info_repo=SqlCalendarInfoRepository(connection),
        date_resolver=JournalDateResolver(SqlUserSettingsRepository(connection)),
        journal_merge_service=journal_merge_service_on(connection, publisher),
        series_absorber=series_absorber_on(connection, publisher),
    )
