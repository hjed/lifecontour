"""Unit tests for ``TaskService.list_intermediate_journal_ids``.

The method exists so a surface can answer with a task's journal trail without
reaching past the service into a repository. It is deliberately the thinnest
thing in this service, and the tests are about the three properties that make it
safe to be that thin.

**It is a read, so it opens no unit of work.** The transaction rules in
``CLAUDE.md`` put writes inside an explicit unit of work and leave reads outside
one, and this method has nothing to commit. Asserted rather than assumed,
because a ``@transactional`` added here later would take a connection parameter
this signature does not have and would silently commit whatever a caller had
open.

**Ownership is the repository's**, decided by the query rather than by a check
above it — which is what makes another user's task indistinguishable from an
absent one, exactly as every other task read is.

**Order is the repository's too.** The port promises oldest link first, and the
service does not re-sort: a trail whose order came from two places would drift
the moment one of them changed.
"""

import datetime
import inspect
from unittest.mock import AsyncMock

import pytest
from core_shared.models.history import Provenance
from core_shared.models.journals import EventDateRange, Journal
from core_shared.models.tasks import Task, TaskNotFoundError, TaskStatus

from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.tasks.services.task_service import TaskService
from tests.unit.tasks.task_doubles import make_task_list_repo, published_events

USER_ID = "test-user-123"
OTHER_USER_ID = "other-user-456"

TASK_ID = 7
# Somewhere to retarget *to*. Far enough ahead that the future-dated rule holds
# against the real clock, which is what the retarget wrapper's own test needs —
# it is about provenance surviving the hop, not about date arithmetic, so it
# takes the clock rather than an injected instant.
NEW_DUE_JOURNAL_ID = 33
A_WEEK_AHEAD = datetime.datetime.now(tz=datetime.UTC) + datetime.timedelta(days=7)


def _task(status: TaskStatus = TaskStatus.NOT_DONE) -> Task:
    """A persisted task for the wrapper tests to change."""
    return Task(
        id=TASK_ID,
        user_id=USER_ID,
        text="return Sarah's book",
        creating_journal_id=1,
        due_journal_id=3,
        status=status,
    )


@pytest.fixture
def mock_task_repo() -> AsyncMock:
    """A task repository holding a two-journal trail.

    A retarget reads the task twice — a non-locking peek that names the journals
    to lock, then the locking read every rule is decided from — so the peek is
    wired to report whatever the locking read is configured to return. The tests
    below are about the wrappers, not about the two disagreeing.
    """
    repo = AsyncMock()
    repo.list_intermediate_journal_ids.return_value = [11, 22]

    async def peek(_task_id: int, _user_id: str) -> Task | None:
        found = repo.find_by_id_for_update.return_value
        return found if isinstance(found, Task) else None

    repo.find_by_id.side_effect = peek
    return repo


@pytest.fixture
def service(mock_task_repo: AsyncMock, mock_event_publisher: AsyncMock) -> TaskService:
    """The service under test; nothing but the task repository is reachable.

    ``mock_event_publisher`` comes from ``conftest.py``. A trail read announces
    nothing — it is a read — but the service requires a publisher to construct.
    """
    return TaskService(
        task_repo=mock_task_repo,
        task_list_repo=make_task_list_repo(),
        journal_repo=AsyncMock(),
        recurring_copier=AsyncMock(),
        contact_repo=AsyncMock(),
        date_resolver=JournalDateResolver(AsyncMock()),
        event_publisher=mock_event_publisher,
    )


@pytest.fixture
def retargeting_service(
    mock_task_repo: AsyncMock, mock_event_publisher: AsyncMock
) -> TaskService:
    """A service that can complete a **real** retarget, not just the no-op.

    The fixture above leaves the journal repository and the timezone lookup
    unconfigured, which is right for a trail read and for the same-journal
    no-op — neither reads a journal. Asserting that the retarget wrapper
    forwards provenance needs the path that actually publishes, so this one
    resolves a future-dated journal and a timezone.
    """
    settings_repo = AsyncMock()
    settings_repo.get_timezone.return_value = "UTC"

    journal_repo = AsyncMock()
    journal_repo.find_and_lock_by_ids_for_user.return_value = [
        Journal(
            id=NEW_DUE_JOURNAL_ID,
            user_id=USER_ID,
            title="Where it matters now",
            content="content",
            event_date_range=EventDateRange(start=A_WEEK_AHEAD, end=A_WEEK_AHEAD),
        )
    ]

    mock_task_repo.find_by_id_for_update.return_value = _task()
    mock_task_repo.save.side_effect = lambda task: task
    mock_task_repo.add_intermediate_journal.return_value = True

    return TaskService(
        task_repo=mock_task_repo,
        task_list_repo=make_task_list_repo(),
        journal_repo=journal_repo,
        recurring_copier=AsyncMock(),
        contact_repo=AsyncMock(),
        date_resolver=JournalDateResolver(settings_repo),
        event_publisher=mock_event_publisher,
    )


class TestTheTrailIsReadThroughTheOwnerScopedPort:
    """What the method asks the repository for."""

    async def test_the_ids_come_back_in_the_order_the_repository_gave_them(
        self, service: TaskService
    ) -> None:
        """Oldest link first is the port's promise; the service does not re-sort."""
        ids = await service.list_intermediate_journal_ids(
            user_id=USER_ID, task_id=TASK_ID
        )

        assert ids == [11, 22]

    async def test_the_read_is_scoped_to_the_acting_user(
        self, service: TaskService, mock_task_repo: AsyncMock
    ) -> None:
        """Ownership is decided by the query, as every other task read is."""
        await service.list_intermediate_journal_ids(user_id=USER_ID, task_id=TASK_ID)

        mock_task_repo.list_intermediate_journal_ids.assert_awaited_once_with(
            TASK_ID, USER_ID
        )

    async def test_a_task_with_no_trail_reads_as_an_empty_list(
        self, service: TaskService, mock_task_repo: AsyncMock
    ) -> None:
        """A task that has never been retargeted has passed through nothing.

        Empty is a fact about that task rather than an absence of an answer, so
        it is returned as one instead of ``None``.
        """
        mock_task_repo.list_intermediate_journal_ids.return_value = []

        assert (
            await service.list_intermediate_journal_ids(
                user_id=USER_ID, task_id=TASK_ID
            )
            == []
        )

    async def test_an_unreachable_task_raises_the_domains_not_found(
        self, service: TaskService, mock_task_repo: AsyncMock
    ) -> None:
        """Propagated untouched: another user's task is not found, not empty.

        Swallowing it into ``[]`` would let a surface render somebody else's
        task as one with no trail rather than as one that is not there.
        """
        mock_task_repo.list_intermediate_journal_ids.side_effect = TaskNotFoundError(
            TASK_ID
        )

        with pytest.raises(TaskNotFoundError):
            await service.list_intermediate_journal_ids(
                user_id=OTHER_USER_ID, task_id=TASK_ID
            )


class TestTheTrailIsReadInsideTheWritesUnitOfWork:
    """The four ``*_with_trail`` wrappers, and why they exist.

    Reading the trail *after* the write's unit of work has committed lets a
    concurrent write on the same task land in between, so a response could pair
    an older ``due_journal_id`` and status with a newer set of links — a task
    representation that never existed as one version. Raised by the pull
    request's automated review. ``@transactional`` is re-entrant, so a wrapper
    that calls the write and then the read has both inside one unit of work.
    """

    @pytest.mark.parametrize(
        "method",
        [
            "create_task_with_trail",
            "update_task_with_trail",
            "set_status_with_trail",
            "retarget_due_journal_with_trail",
        ],
    )
    def test_each_wrapper_owns_a_unit_of_work(self, method: str) -> None:
        """Without the decorator the two halves are two transactions again.

        Asserted on the marker ``functools.wraps`` leaves, which is the same
        signal the read below is checked *not* to carry.
        """
        assert hasattr(getattr(TaskService, method), "__wrapped__"), (
            f"{method} must be @transactional, or its read leaves the write's "
            f"unit of work"
        )

    @pytest.mark.parametrize(
        "method",
        [
            "create_task_with_trail",
            "update_task_with_trail",
            "set_status_with_trail",
            "retarget_due_journal_with_trail",
        ],
    )
    def test_each_wrapper_takes_the_transaction_it_joins(self, method: str) -> None:
        parameters = inspect.signature(
            inspect.unwrap(getattr(TaskService, method))
        ).parameters

        assert "transaction" in parameters

    async def test_the_retarget_wrapper_returns_the_task_and_its_trail(
        self, service: TaskService, mock_task_repo: AsyncMock
    ) -> None:
        """Both halves come back together, which is the whole point."""
        task = Task(
            id=TASK_ID,
            user_id=USER_ID,
            text="return Sarah's book",
            creating_journal_id=1,
            due_journal_id=3,
            status=TaskStatus.NOT_DONE,
        )
        mock_task_repo.find_by_id_for_update.return_value = task
        mock_task_repo.save.return_value = task

        retargeted, trail = await service.retarget_due_journal_with_trail(
            user_id=USER_ID,
            task_id=TASK_ID,
            due_journal_id=3,
            transaction=AsyncMock(),
        )

        # Retargeting onto the journal it is already due in is the no-op path,
        # which keeps this test about the *pairing* rather than about Phase 7's
        # rules — those have their own file.
        assert retargeted is task
        assert trail == [11, 22]

    @pytest.mark.parametrize(
        "method",
        [
            "create_task_with_trail",
            "update_task_with_trail",
            "set_status_with_trail",
            "retarget_due_journal_with_trail",
        ],
    )
    def test_each_wrapper_over_a_publishing_write_takes_provenance(
        self, method: str
    ) -> None:
        """A wrapper that swallowed these would relabel every change ``SYSTEM``.

        The surfaces call the wrappers, not the writes beneath them, so the
        wrapper is now the hop where provenance is lost — and losing it is a
        *silent success*: the task still changes, an event is still published,
        and the only symptom is that a person's edit and an assistant's edit
        become indistinguishable in the user's own history.

        **All four wrappers are on this list.** The retarget one was excluded
        while retargeting published nothing and had nothing to carry provenance
        *for*; the phase that gave it an event put it here.
        """
        parameters = inspect.signature(
            inspect.unwrap(getattr(TaskService, method))
        ).parameters

        assert "source" in parameters
        assert "changed_by" in parameters

    async def test_the_update_wrapper_carries_provenance_to_the_event(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_event_publisher: AsyncMock,
    ) -> None:
        """The signature is necessary but not sufficient — this is the behaviour.

        A wrapper could take both arguments and forward neither, which the
        signature test above would not catch.
        """
        mock_task_repo.find_by_id_for_update.return_value = _task()
        mock_task_repo.save.side_effect = lambda task: task

        await service.update_task_with_trail(
            user_id=USER_ID,
            task_id=TASK_ID,
            text="return Sarah's book and the DVD",
            transaction=AsyncMock(),
            source=Provenance.MCP,
            changed_by="mcp",
        )

        (event,) = published_events(mock_event_publisher)
        assert event.event_data["source"] == Provenance.MCP.value
        assert event.event_data["changed_by"] == "mcp"

    async def test_the_status_wrapper_carries_provenance_across_both_hops(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_event_publisher: AsyncMock,
    ) -> None:
        """Wrapper → ``set_status`` → ``update_task``, which is what publishes.

        Three methods, two hops, and either one dropping the pair is invisible
        from everywhere except the stored event.
        """
        mock_task_repo.find_by_id_for_update.return_value = _task()
        mock_task_repo.save.side_effect = lambda task: task

        await service.set_status_with_trail(
            user_id=USER_ID,
            task_id=TASK_ID,
            status=TaskStatus.DONE,
            transaction=AsyncMock(),
            source=Provenance.UI,
            changed_by="ui",
        )

        (event,) = published_events(mock_event_publisher)
        assert event.event_data["source"] == Provenance.UI.value
        assert event.event_data["changed_by"] == "ui"

    async def test_the_retarget_wrapper_carries_provenance_to_the_event(
        self,
        retargeting_service: TaskService,
        mock_event_publisher: AsyncMock,
    ) -> None:
        """The fourth wrapper, over the write this phase gave an event.

        The signature test above would wave through a wrapper that accepts both
        arguments and forwards neither — which is the exact shape the merge that
        landed these wrappers produced for the other three. Retargeting is the
        write where losing provenance costs most: it is the only way a done task
        is reopened, so an assistant undoing somebody's completion would be
        recorded as the system having done it.

        A retarget publishes **two** events — the journal it retains, then the
        anchor move — and the provenance is asserted on *both*, because they are
        two lines of one person's history and a wrapper that dropped the argument
        on only one of them would still read as half correct.
        """
        await retargeting_service.retarget_due_journal_with_trail(
            user_id=USER_ID,
            task_id=TASK_ID,
            due_journal_id=NEW_DUE_JOURNAL_ID,
            transaction=AsyncMock(),
            source=Provenance.MCP,
            changed_by="mcp",
        )

        events = published_events(mock_event_publisher)
        assert [event.event_type for event in events] == [
            "TaskJournalLinked",
            "TaskDueJournalRetargeted",
        ]
        for event in events:
            assert event.event_data["source"] == Provenance.MCP.value
            assert event.event_data["changed_by"] == "mcp"

    async def test_the_wrapper_reads_the_trail_owner_scoped(
        self, service: TaskService, mock_task_repo: AsyncMock
    ) -> None:
        task = Task(
            id=TASK_ID,
            user_id=USER_ID,
            text="return Sarah's book",
            creating_journal_id=1,
            due_journal_id=3,
            status=TaskStatus.NOT_DONE,
        )
        mock_task_repo.find_by_id_for_update.return_value = task

        await service.retarget_due_journal_with_trail(
            user_id=USER_ID,
            task_id=TASK_ID,
            due_journal_id=3,
            transaction=AsyncMock(),
        )

        mock_task_repo.list_intermediate_journal_ids.assert_awaited_once_with(
            TASK_ID, USER_ID
        )


class TestTheReadOpensNoUnitOfWork:
    """A read commits nothing, so it takes no transaction and owns no boundary."""

    def test_the_signature_takes_no_transaction(self) -> None:
        """The absence *is* the guarantee, so it is asserted rather than described.

        Every writing method on this service takes ``transaction`` and is
        decorated ``@transactional``. This one takes neither, so it cannot
        commit a caller's open work as a side effect of being asked a question.
        """
        parameters = inspect.signature(
            TaskService.list_intermediate_journal_ids
        ).parameters

        assert "transaction" not in parameters
        assert set(parameters) == {"self", "user_id", "task_id"}

    def test_the_method_is_not_transactional(self) -> None:
        """``@transactional`` leaves a marker; a read must not carry one."""
        assert not hasattr(TaskService.list_intermediate_journal_ids, "__wrapped__"), (
            "a read must not be wrapped in a unit of work"
        )
