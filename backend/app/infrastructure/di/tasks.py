"""Dependency injection providers for the tasks domain."""

from dishka import Provider, Scope, provide
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.models.repositories import ContactRepository
from app.core.history.models import FieldHistoryRepository
from app.core.history.services.task_history_service import TaskHistoryService
from app.core.history.services.task_list_history_service import (
    TaskListHistoryService,
)
from app.core.journal.models.repositories import (
    CalendarInfoRepository,
    JournalRepository,
    JournalSeriesRepository,
)
from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository
from app.core.tasks.adapters.sql.waiting_task_repository import SqlWaitingTaskRepository
from app.core.tasks.models.repositories import (
    TaskListRepository,
    TaskRepository,
    WaitingTaskRepository,
)
from app.core.tasks.services.recurring_task_copier import RecurringTaskCopier
from app.core.tasks.services.task_event_cancellation_service import (
    TaskEventCancellationService,
)
from app.core.tasks.services.task_list_read_service import TaskListReadService
from app.core.tasks.services.task_list_service import TaskListService
from app.core.tasks.services.task_read_service import TaskReadService
from app.core.tasks.services.task_service import TaskService
from app.core.tasks.services.task_template_read_service import TaskTemplateReadService
from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher


class TaskProvider(Provider):
    """Provides the tasks domain's dependencies.

    Callers depend on the ``TaskRepository`` port; the SQL adapter is what they
    actually receive. The repository is request-scoped because it holds the
    request's ``AsyncConnection``, and it opens no transaction of its own —
    writes are committed by the ``@transactional`` service methods.

    ``TaskService`` reaches across domains for the data its invariants need — a
    journal repository, a contact repository and the journal domain's date
    resolver — so this provider no longer stands alone. Dishka validates the
    whole graph at container construction, not lazily, so a container holding
    this provider also needs ``JournalProvider``, ``ContactProvider``,
    ``SettingsProvider``, ``InfrastructureProvider`` (for ``Settings``) and
    ``IntegrationProvider`` (which ``ContactProvider``'s merge service reaches
    for) — the last two are not dependencies of anything the tasks domain
    resolves. Both the application container and the integration-test container
    register all of them; tests use
    ``tests/integration/tasks/task_seeding.make_task_container``.

    **The requirement is now mutual.** ``JournalProvider``'s daily-summary input
    assembler consumes ``TaskReadService`` from here, because the summary's
    forward-looking input *is* the upcoming-task listing. Providers may depend
    on each other in both directions — Dishka validates a graph of types, and
    that graph is still acyclic, since everything the tasks domain reaches for
    is a journal **port** and none of it reaches back. What it does mean is that
    a container holding either provider holds both.
    """

    @provide(scope=Scope.REQUEST)
    def task_repository(self, connection: AsyncConnection) -> TaskRepository:
        """Provide a TaskRepository instance."""
        return SqlTaskRepository(connection)

    @provide(scope=Scope.REQUEST)
    def task_list_repository(self, connection: AsyncConnection) -> TaskListRepository:
        """Provide a TaskListRepository instance on the request connection."""
        return SqlTaskListRepository(connection)

    @provide(scope=Scope.REQUEST)
    def task_list_service(
        self,
        task_list_repo: TaskListRepository,
        task_repo: TaskRepository,
        journal_repo: JournalRepository,
        date_resolver: JournalDateResolver,
        event_publisher: OutboxEventPublisher,
    ) -> TaskListService:
        """Provide the task list write service.

        Its publisher is bound to the request connection the repositories hold,
        as ``TaskService``'s is, so a list write and its event share one unit
        of work. It takes the task repository too, because deleting a list
        deletes or keeps its tasks in that same unit, and the journal
        repository, because associating a list checks and locks its journal. The
        date resolver gives a move the days its listing is judged by.
        """
        return TaskListService(
            task_list_repo=task_list_repo,
            task_repo=task_repo,
            journal_repo=journal_repo,
            date_resolver=date_resolver,
            event_publisher=event_publisher,
        )

    @provide(scope=Scope.REQUEST)
    def task_list_read_service(
        self,
        task_list_repo: TaskListRepository,
        task_repo: TaskRepository,
        journal_repo: JournalRepository,
        calendar_info_repo: CalendarInfoRepository,
        date_resolver: JournalDateResolver,
    ) -> TaskListReadService:
        """Provide the task list read service, which writes nothing."""
        return TaskListReadService(
            task_list_repo=task_list_repo,
            task_repo=task_repo,
            journal_repo=journal_repo,
            calendar_info_repo=calendar_info_repo,
            date_resolver=date_resolver,
        )

    @provide(scope=Scope.REQUEST)
    def task_template_read_service(
        self,
        task_list_repo: TaskListRepository,
        task_repo: TaskRepository,
        contact_repo: ContactRepository,
        series_repo: JournalSeriesRepository,
    ) -> TaskTemplateReadService:
        """Provide the template read service, which writes nothing."""
        return TaskTemplateReadService(
            task_list_repo=task_list_repo,
            task_repo=task_repo,
            contact_repo=contact_repo,
            series_repo=series_repo,
        )

    @provide(scope=Scope.REQUEST)
    def recurring_task_copier(
        self,
        task_repo: TaskRepository,
        journal_repo: JournalRepository,
        series_repo: JournalSeriesRepository,
        waiting_repo: WaitingTaskRepository,
        contact_repo: ContactRepository,
        date_resolver: JournalDateResolver,
        event_publisher: OutboxEventPublisher,
    ) -> RecurringTaskCopier:
        """Provide the copier that carries a recurring task on."""
        return RecurringTaskCopier(
            task_repo=task_repo,
            journal_repo=journal_repo,
            series_repo=series_repo,
            waiting_repo=waiting_repo,
            contact_repo=contact_repo,
            date_resolver=date_resolver,
            event_publisher=event_publisher,
        )

    @provide(scope=Scope.REQUEST)
    def waiting_task_repository(
        self, connection: AsyncConnection
    ) -> WaitingTaskRepository:
        """Provide a WaitingTaskRepository instance on the request connection."""
        return SqlWaitingTaskRepository(connection)

    @provide(scope=Scope.REQUEST)
    def task_event_cancellation_service(
        self,
        waiting_repo: WaitingTaskRepository,
        task_repo: TaskRepository,
        task_list_repo: TaskListRepository,
        journal_repo: JournalRepository,
        series_repo: JournalSeriesRepository,
        recurring_copier: RecurringTaskCopier,
        event_publisher: OutboxEventPublisher,
    ) -> TaskEventCancellationService:
        """Provide the service that follows an event's state into its tasks."""
        return TaskEventCancellationService(
            waiting_repo=waiting_repo,
            task_repo=task_repo,
            task_list_repo=task_list_repo,
            journal_repo=journal_repo,
            series_repo=series_repo,
            recurring_copier=recurring_copier,
            event_publisher=event_publisher,
        )

    @provide(scope=Scope.REQUEST)
    def task_service(
        self,
        task_repo: TaskRepository,
        task_list_repo: TaskListRepository,
        journal_repo: JournalRepository,
        recurring_copier: RecurringTaskCopier,
        contact_repo: ContactRepository,
        date_resolver: JournalDateResolver,
        event_publisher: OutboxEventPublisher,
    ) -> TaskService:
        """Provide a TaskService instance.

        The outbox publisher comes from ``InfrastructureProvider`` and is bound
        to the same request connection the repositories hold, which is what lets
        a task write and its domain event share one unit of work.
        """
        return TaskService(
            task_repo=task_repo,
            task_list_repo=task_list_repo,
            journal_repo=journal_repo,
            recurring_copier=recurring_copier,
            contact_repo=contact_repo,
            date_resolver=date_resolver,
            event_publisher=event_publisher,
        )

    @provide(scope=Scope.REQUEST)
    def task_read_service(
        self,
        task_repo: TaskRepository,
        journal_repo: JournalRepository,
        contact_repo: ContactRepository,
        calendar_info_repo: CalendarInfoRepository,
        task_list_repo: TaskListRepository,
        date_resolver: JournalDateResolver,
    ) -> TaskReadService:
        """Provide a TaskReadService instance.

        Separate from ``TaskService`` rather than more methods on it: this one
        writes nothing, so it takes no event publisher and opens no unit of
        work, and a caller that only needs to read a task should not be handed
        the ability to change one. It is the only consumer of
        ``CalendarInfoRepository`` outside the journal domain, which is where
        the cancelled-journal lapse cause comes from.
        """
        return TaskReadService(
            task_repo=task_repo,
            journal_repo=journal_repo,
            contact_repo=contact_repo,
            calendar_info_repo=calendar_info_repo,
            task_list_repo=task_list_repo,
            date_resolver=date_resolver,
        )

    @provide(scope=Scope.REQUEST)
    def task_history_service(
        self,
        history_repo: FieldHistoryRepository,
        task_repo: TaskRepository,
    ) -> TaskHistoryService:
        """Provide the task history read service.

        ``FieldHistoryRepository`` comes from ``JournalProvider``, which is
        already in this container for the reasons the class docstring gives.
        The task repository is here because a task's history read authorises
        itself, and its fallback — for a task whose events have not been
        projected yet — is the live row.
        """
        return TaskHistoryService(
            history_repo=history_repo,
            task_repo=task_repo,
        )

    @provide(scope=Scope.REQUEST)
    def task_list_history_service(
        self,
        history_repo: FieldHistoryRepository,
        task_list_repo: TaskListRepository,
    ) -> TaskListHistoryService:
        """Provide the task list history read service.

        Authorises itself as the task history read does, with the live list
        row as the fallback for a list whose events have not been projected.
        """
        return TaskListHistoryService(
            history_repo=history_repo,
            task_list_repo=task_list_repo,
        )
