"""Unit tests for ``TaskService.link_contact`` and ``unlink_contact``.

The specification's stance on contacts is deliberately thin: *"a plain
reference"* with no relationship type, role or attendance status, editable *"at
any time, in any status"*. Almost everything under test here is therefore a rule
about what the service does **not** do.

- No status is read and none is written, so a link works on a done or cancelled
  task exactly as it does on an open one.
- No journal is involved, so neither the journal nor the settings repository is
  touched on any path — asserted on ``mock_calls`` rather than on named methods,
  the Phase 6 idiom, so a method added to either port later cannot slip through.
- Linking is idempotent and unlinking is too. The service reports *whether a row
  moved*, which is what lets a surface answer the same way either time without
  losing the information an agent might want.

The one asymmetry is deliberate: **linking proves the contact exists, unlinking
does not.** A link whose contact was deleted is already gone through the
``ON DELETE CASCADE`` on ``task_contacts.contact_id``, so demanding that the
contact still exist would make cleanup fail in exactly the case the phase's
fourth acceptance criterion is about.

Repositories are mocked. The SQL these methods lean on — the idempotent insert,
the owner-scoped guard, the cascade — is proved against a real database in
``tests/integration/tasks/test_task_contact_links_integration.py``.
"""

from unittest.mock import AsyncMock

import pytest
from core_shared.models.history import Provenance
from core_shared.models.tasks import Task, TaskNotFoundError, TaskStatus
from sqlalchemy.exc import IntegrityError

from app.core.contacts.models.exceptions import ContactNotFoundError
from app.core.journal.services.journal_date_resolver import JournalDateResolver
from app.core.tasks.models.events import contact_field_name
from app.core.tasks.services.task_service import TaskService
from tests.unit.tasks.task_doubles import make_task_list_repo, published_events

USER_ID = "test-user-123"
OTHER_USER_ID = "other-user-456"

TASK_ID = 7
CREATING_JOURNAL_ID = 11
DUE_JOURNAL_ID = 22
CONTACT_ID = 3


def make_task(status: TaskStatus = TaskStatus.NOT_DONE) -> Task:
    """A persisted task in ``status``, as the repository would hand it back."""
    return Task(
        id=TASK_ID,
        user_id=USER_ID,
        text="return Sarah's book",
        creating_journal_id=CREATING_JOURNAL_ID,
        due_journal_id=DUE_JOURNAL_ID,
        status=status,
    )


def integrity_error(constraint: str) -> IntegrityError:
    """An ``IntegrityError`` shaped like the driver's, naming ``constraint``.

    The driver's own message is what the service matches on, so the fabricated
    ``orig`` carries the constraint name and the statement carries the full
    column list — the shape that caught the ``str(error)`` bug in Phase 4.
    """
    return IntegrityError(
        statement="INSERT INTO task_contacts (task_id, contact_id) VALUES (...)",
        params=None,
        orig=Exception(f'violates foreign key constraint "{constraint}"'),
    )


@pytest.fixture
def mock_task_repo() -> AsyncMock:
    """A task repository that finds the task and links and unlinks successfully.

    The task is journal-only, so the archived-list guard has no list to read.
    """
    repo = AsyncMock()
    repo.find_by_id_for_share.return_value = make_task()
    repo.add_contacts.return_value = [CONTACT_ID]
    repo.remove_contact.return_value = True
    return repo


@pytest.fixture
def mock_journal_repo() -> AsyncMock:
    """A journal repository no contact link may touch."""
    return AsyncMock()


@pytest.fixture
def mock_contact_repo() -> AsyncMock:
    """A contact repository that knows the contact under test."""
    repo = AsyncMock()
    repo.find_names_by_ids.return_value = {CONTACT_ID: ("Sarah", None, None)}
    return repo


@pytest.fixture
def mock_settings_repo() -> AsyncMock:
    """A settings repository; a contact link never needs a timezone."""
    repo = AsyncMock()
    repo.get_timezone.return_value = "UTC"
    return repo


@pytest.fixture
def mock_transaction() -> AsyncMock:
    """A stand-in connection; ``@transactional`` runs unwrapped for a non-real one."""
    return AsyncMock()


@pytest.fixture
def service(
    mock_task_repo: AsyncMock,
    mock_journal_repo: AsyncMock,
    mock_contact_repo: AsyncMock,
    mock_settings_repo: AsyncMock,
    mock_event_publisher: AsyncMock,
) -> TaskService:
    """The service under test.

    ``mock_event_publisher`` comes from ``conftest.py``. Both methods here now
    reach it: a link and an unlink each publish a ``TaskUpdated`` naming the
    contact, because membership is a field of the task like its text.
    """
    return TaskService(
        task_repo=mock_task_repo,
        task_list_repo=make_task_list_repo(),
        journal_repo=mock_journal_repo,
        recurring_copier=AsyncMock(),
        contact_repo=mock_contact_repo,
        date_resolver=JournalDateResolver(mock_settings_repo),
        event_publisher=mock_event_publisher,
    )


async def link(
    service: TaskService,
    transaction: AsyncMock,
    *,
    user_id: str = USER_ID,
    task_id: int = TASK_ID,
    contact_id: int = CONTACT_ID,
    source: Provenance = Provenance.SYSTEM,
    changed_by: str = "system",
) -> bool:
    """Call ``link_contact`` with the ordinary arguments, overriding as needed.

    Provenance defaults to what the *service* defaults to, so a test that says
    nothing about it exercises the same path a caller who says nothing does.
    """
    return await service.link_contact(
        user_id=user_id,
        task_id=task_id,
        contact_id=contact_id,
        transaction=transaction,
        source=source,
        changed_by=changed_by,
    )


async def unlink(
    service: TaskService,
    transaction: AsyncMock,
    *,
    user_id: str = USER_ID,
    task_id: int = TASK_ID,
    contact_id: int = CONTACT_ID,
    source: Provenance = Provenance.SYSTEM,
    changed_by: str = "system",
) -> bool:
    """Call ``unlink_contact`` with the ordinary arguments, overriding as needed."""
    return await service.unlink_contact(
        user_id=user_id,
        task_id=task_id,
        contact_id=contact_id,
        transaction=transaction,
        source=source,
        changed_by=changed_by,
    )


@pytest.mark.unit
class TestLinkingAContact:
    """One contact, one batched write, no relationship data of any kind."""

    @pytest.mark.asyncio
    async def test_writes_the_link_through_the_batched_call(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """The single-link surface reuses the batch write rather than a second path."""
        assert await link(service, mock_transaction) is True

        mock_task_repo.add_contacts.assert_awaited_once_with(
            TASK_ID, [CONTACT_ID], USER_ID
        )

    @pytest.mark.asyncio
    async def test_linking_again_is_accepted_and_reports_no_change(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """Idempotency: the repeat succeeds, and says a row was already there.

        The boolean is the *only* difference between the two calls. A surface is
        free to ignore it — an idempotent operation should look identical to its
        caller — but an agent that wants to know whether it changed anything can.
        """
        mock_task_repo.add_contacts.return_value = []

        assert await link(service, mock_transaction) is False

    @pytest.mark.asyncio
    async def test_proves_the_contact_exists_before_writing(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_contact_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """An unknown contact fails the link rather than being written blindly."""
        mock_contact_repo.find_names_by_ids.return_value = {}

        with pytest.raises(ContactNotFoundError) as exc_info:
            await link(service, mock_transaction, contact_id=404)

        assert exc_info.value.contact_id == 404
        assert exc_info.value.status_code == 404
        mock_task_repo.add_contacts.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_no_journal_or_timezone_is_involved(
        self,
        service: TaskService,
        mock_journal_repo: AsyncMock,
        mock_settings_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """A contact link is not a journal link and needs no local day.

        Asserted on ``mock_calls`` rather than on named methods: naming them
        would pass for any method somebody adds to either port later, which is
        the opposite of what "no journal is involved" is meant to guarantee.
        """
        await link(service, mock_transaction)

        assert mock_journal_repo.mock_calls == []
        assert mock_settings_repo.mock_calls == []

    @pytest.mark.asyncio
    async def test_no_status_is_read_or_written(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """Links are editable in any status, so no status is consulted at all.

        The task is read — the archived-list guard needs its list — through the
        share lock that waits for a move, and nothing is decided from its status.
        """
        await link(service, mock_transaction)

        mock_task_repo.save.assert_not_awaited()
        mock_task_repo.find_by_id_for_update.assert_not_awaited()


@pytest.mark.unit
class TestUnlinkingAContact:
    """Removal is idempotent and asks nothing of the contact."""

    @pytest.mark.asyncio
    async def test_removes_the_link(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        assert await unlink(service, mock_transaction) is True

        mock_task_repo.remove_contact.assert_awaited_once_with(
            TASK_ID, CONTACT_ID, USER_ID
        )

    @pytest.mark.asyncio
    async def test_unlinking_again_reports_no_change(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """A link that was not there is not an error — ``DELETE`` is idempotent."""
        mock_task_repo.remove_contact.return_value = False

        assert await unlink(service, mock_transaction) is False

    @pytest.mark.asyncio
    async def test_does_not_require_the_contact_to_still_exist(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_contact_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """The deliberate asymmetry with linking.

        ``task_contacts.contact_id`` cascades, so a deleted contact's links are
        already gone; requiring the contact here would make the cleanup path
        fail for the one case the phase's fourth criterion exists to protect.
        """
        mock_task_repo.remove_contact.return_value = False

        assert await unlink(service, mock_transaction, contact_id=404) is False

        assert mock_contact_repo.mock_calls == []

    @pytest.mark.asyncio
    async def test_no_journal_or_timezone_is_involved(
        self,
        service: TaskService,
        mock_journal_repo: AsyncMock,
        mock_settings_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        await unlink(service, mock_transaction)

        assert mock_journal_repo.mock_calls == []
        assert mock_settings_repo.mock_calls == []


# The "editable in any status" rule has **no unit test here, deliberately.**
# A parametrised one would have to stub a status somewhere the service never
# reads — it calls no status-bearing method at all — so the three runs would be
# byte-identical and the test would pass however the rule regressed. What the
# rule really rests on is the *absence* of a status read, which
# ``test_no_status_is_read_or_written`` asserts directly, and the three real
# matrices against a database in
# ``tests/integration/tasks/test_task_contact_links_integration.py``,
# ``tests/integration/api/test_task_endpoints.py`` and
# ``tests/integration/mcp/test_task_tools_mcp.py``, each of which seeds a task in
# every status and checks the stored status is unmoved afterwards.


@pytest.mark.unit
class TestUnreachableTasks:
    """Somebody else's task and a nonexistent one are one answer, on both calls.

    These are narrow on purpose. Ownership itself belongs to the owner-scoped
    repository, which is where it is tested against a real second user's rows;
    what is asserted here is only that the service **passes the acting user
    through and adds no branch of its own** — it never re-wraps, softens or
    enriches the repository's answer, which is what would let a message start
    saying whether a task was absent or somebody else's.

    The archived-list guard now reads the task before the write, through the
    same owner-scoped repository and with the same ``TaskNotFoundError`` for a
    task that is not found, so it adds no new answer either. Here that read
    finds the task, so the write's own answer is what is under test.
    """

    @pytest.mark.asyncio
    async def test_link_reports_an_unknown_task_as_not_found(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """Ownership is the repository's, so the service adds no branch of its own."""
        mock_task_repo.add_contacts.side_effect = TaskNotFoundError(TASK_ID)

        with pytest.raises(TaskNotFoundError) as exc_info:
            await link(service, mock_transaction)

        assert exc_info.value.task_id == TASK_ID

    @pytest.mark.asyncio
    async def test_link_to_another_users_task_is_indistinguishable(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """The owner-scoped guard returns nothing, so the message cannot leak."""
        mock_task_repo.add_contacts.side_effect = TaskNotFoundError(TASK_ID)

        with pytest.raises(TaskNotFoundError) as exc_info:
            await link(service, mock_transaction, user_id=OTHER_USER_ID)

        assert str(exc_info.value) == str(TaskNotFoundError(TASK_ID))
        mock_task_repo.add_contacts.assert_awaited_once_with(
            TASK_ID, [CONTACT_ID], OTHER_USER_ID
        )

    @pytest.mark.asyncio
    async def test_unlink_reports_an_unknown_task_as_not_found(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        mock_task_repo.remove_contact.side_effect = TaskNotFoundError(TASK_ID)

        with pytest.raises(TaskNotFoundError) as exc_info:
            await unlink(service, mock_transaction, user_id=OTHER_USER_ID)

        assert str(exc_info.value) == str(TaskNotFoundError(TASK_ID))


@pytest.mark.unit
class TestAVanishedContact:
    """The Phase 4 race, kept alive through the batched write."""

    @pytest.mark.asyncio
    async def test_a_contact_deleted_after_the_check_keeps_its_404(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_contact_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """The contact existed a statement ago; the caller was promised a 404.

        The insert runs inside a ``SAVEPOINT`` precisely so this recovery read is
        possible: a foreign-key violation aborts the enclosing transaction in
        PostgreSQL, and without the savepoint the lookup that names *which*
        contact vanished could not run at all.
        """
        mock_task_repo.add_contacts.side_effect = integrity_error(
            "task_contacts_contact_id_fkey"
        )
        mock_contact_repo.find_names_by_ids.side_effect = [
            {CONTACT_ID: ("Sarah", None, None)},
            {},
        ]

        with pytest.raises(ContactNotFoundError) as exc_info:
            await link(service, mock_transaction)

        assert exc_info.value.contact_id == CONTACT_ID

    @pytest.mark.asyncio
    async def test_a_violation_naming_anything_else_is_re_raised(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """A genuine bug must not be dressed up as an actionable rejection."""
        mock_task_repo.add_contacts.side_effect = integrity_error("task_contacts_pkey")

        with pytest.raises(IntegrityError):
            await link(service, mock_transaction)

    @pytest.mark.asyncio
    async def test_a_contact_violation_with_nothing_missing_is_re_raised(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_contact_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """If every contact is still there, the 404 would be a lie.

        Mapping unconditionally would name an arbitrary id and send the caller
        looking for a contact that exists. The violation is re-raised instead, so
        whatever really went wrong is visible.
        """
        mock_task_repo.add_contacts.side_effect = integrity_error(
            "task_contacts_contact_id_fkey"
        )

        with pytest.raises(IntegrityError):
            await link(service, mock_transaction)

        # The recovery read ran and found the contact still there, which is what
        # makes re-raising the honest answer rather than a guess at an id.
        assert mock_contact_repo.find_names_by_ids.await_count == 2


@pytest.mark.unit
class TestAContactChangeIsAnnounced:
    """What a link and an unlink publish, and in what shape.

    **A ``TaskUpdated``, not a type of their own.** Contact membership is a field
    of the task — the specification calls the link *"a plain reference"* carrying
    no relationship type, role or attendance status — so it travels in
    ``changed_fields`` beside text and status rather than as an aggregate-level
    event. The phase's criterion is worded as though there would be two new
    classes; the divergence is recorded in the iteration document and in the
    events module, and it is the same one the text/status phase made.

    ``field_history`` still gets a distinct row per person, because
    ``HistoryService._rows_from_changed_fields`` fans the dict out one row per
    key — which is the whole of what dedicated types would have bought.
    """

    @pytest.mark.asyncio
    async def test_a_link_publishes_one_event_naming_that_contact(
        self,
        service: TaskService,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        await link(service, mock_transaction)

        (event,) = published_events(mock_event_publisher)
        assert event.event_type == "TaskUpdated"
        assert event.aggregate_id == TASK_ID
        assert event.event_data["changed_fields"] == {
            contact_field_name(CONTACT_ID): (None, CONTACT_ID)
        }

    @pytest.mark.asyncio
    async def test_an_unlink_publishes_the_pair_the_other_way_round(
        self,
        service: TaskService,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """The direction is carried by position, and nothing else carries it.

        ``_rows_from_changed_fields`` reads ``change[0]`` as the old value and
        ``change[1]`` as the new one and never looks at the key. A pair built the
        wrong way round would render somebody being added to a task as their
        removal from it, in the user's own history, with nothing downstream able
        to tell.
        """
        await unlink(service, mock_transaction)

        (event,) = published_events(mock_event_publisher)
        assert event.event_type == "TaskUpdated"
        assert event.event_data["changed_fields"] == {
            contact_field_name(CONTACT_ID): (CONTACT_ID, None)
        }

    @pytest.mark.asyncio
    async def test_the_payload_names_the_task_and_its_owner(
        self,
        service: TaskService,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """``user_id`` travels for the reason it does on every task event.

        A task-scoped history read has to answer "is this yours?" for a task that
        may since have been hard-deleted, and the event is where that answer has
        to come from.
        """
        await link(service, mock_transaction)

        (event,) = published_events(mock_event_publisher)
        assert event.event_data["task_id"] == TASK_ID
        assert event.event_data["user_id"] == USER_ID

    @pytest.mark.asyncio
    async def test_no_contact_name_is_read_to_decorate_the_event(
        self,
        service: TaskService,
        mock_contact_repo: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """The unlink path performs no contact read at all, event included.

        Linking proves the contact exists and so reads it anyway; unlinking
        deliberately does not, and an event wanting a display name would undo
        that — failing on exactly the contact somebody had just deleted, which is
        the case ``unlink_contact`` exists to keep working.
        """
        await unlink(service, mock_transaction)

        assert mock_contact_repo.mock_calls == []

    @pytest.mark.asyncio
    async def test_the_event_carries_the_callers_transaction(
        self,
        service: TaskService,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """Protocol conformance, and only that.

        ``OutboxEventPublisher`` inserts on the connection *it* holds and never
        reads this field. What actually makes the link row and the outbox row
        commit together is DI handing both the same request connection, and that
        is asserted where it can be observed — against a real database in
        ``test_task_events_integration.py``.
        """
        await link(service, mock_transaction)

        (event,) = published_events(mock_event_publisher)
        assert event.transaction is mock_transaction


@pytest.mark.unit
class TestAContactChangeThatDidNotHappenIsSilent:
    """No row moved, so there was no write, so there is nothing to announce."""

    @pytest.mark.asyncio
    async def test_linking_a_contact_already_linked_publishes_nothing(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """The idempotent repeat, which must not write a second history line.

        ``add_contacts`` is ``ON CONFLICT DO NOTHING`` and reports the ids it
        actually created, so the repeat returns an empty list. Publishing anyway
        would tell the user they added the same person twice.
        """
        mock_task_repo.add_contacts.return_value = []

        assert await link(service, mock_transaction) is False

        assert published_events(mock_event_publisher) == []

    @pytest.mark.asyncio
    async def test_unlinking_a_contact_that_was_not_linked_publishes_nothing(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        mock_task_repo.remove_contact.return_value = False

        assert await unlink(service, mock_transaction) is False

        assert published_events(mock_event_publisher) == []

    @pytest.mark.asyncio
    async def test_a_link_refused_for_an_unknown_contact_publishes_nothing(
        self,
        service: TaskService,
        mock_contact_repo: AsyncMock,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        mock_contact_repo.find_names_by_ids.return_value = {}

        with pytest.raises(ContactNotFoundError):
            await link(service, mock_transaction, contact_id=404)

        assert published_events(mock_event_publisher) == []

    @pytest.mark.asyncio
    async def test_a_link_to_an_unreachable_task_publishes_nothing(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        mock_task_repo.add_contacts.side_effect = TaskNotFoundError(TASK_ID)

        with pytest.raises(TaskNotFoundError):
            await link(service, mock_transaction, user_id=OTHER_USER_ID)

        assert published_events(mock_event_publisher) == []

    @pytest.mark.asyncio
    async def test_an_unlink_from_an_unreachable_task_publishes_nothing(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        mock_task_repo.remove_contact.side_effect = TaskNotFoundError(TASK_ID)

        with pytest.raises(TaskNotFoundError):
            await unlink(service, mock_transaction, user_id=OTHER_USER_ID)

        assert published_events(mock_event_publisher) == []

    @pytest.mark.asyncio
    async def test_publishing_follows_the_write_rather_than_preceding_it(
        self,
        service: TaskService,
        mock_task_repo: AsyncMock,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """Shown by breaking the write, which is a claim a comment cannot make.

        If the publish came first, the event would already have been handed over
        by the time the failure surfaced — and the event announces a change that
        finished, not one that was attempted.
        """
        mock_task_repo.add_contacts.side_effect = RuntimeError("link write failed")

        with pytest.raises(RuntimeError):
            await link(service, mock_transaction)

        assert published_events(mock_event_publisher) == []


@pytest.mark.unit
class TestContactChangeProvenance:
    """Who linked, and from where, travels with the change.

    Both surfaces reaching these methods passed **nothing** before this phase, so
    every contact change a person made would have been filed under "system" in
    their own history. The default below is what makes that a silent success
    rather than a crash, which is why it is asserted per origin here and again
    per surface in the integration tests.
    """

    @pytest.mark.asyncio
    async def test_a_link_defaults_to_system_when_the_caller_says_nothing(
        self,
        service: TaskService,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        """Defaults to ``SYSTEM``, never to a surface.

        A caller that forgets to say where it is calling from must not be
        mistaken for a person acting in the browser.
        """
        await service.link_contact(
            user_id=USER_ID,
            task_id=TASK_ID,
            contact_id=CONTACT_ID,
            transaction=mock_transaction,
        )

        (event,) = published_events(mock_event_publisher)
        assert event.event_data["source"] == Provenance.SYSTEM.value
        assert event.event_data["changed_by"] == "system"

    @pytest.mark.asyncio
    async def test_an_unlink_defaults_to_system_when_the_caller_says_nothing(
        self,
        service: TaskService,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
    ) -> None:
        await service.unlink_contact(
            user_id=USER_ID,
            task_id=TASK_ID,
            contact_id=CONTACT_ID,
            transaction=mock_transaction,
        )

        (event,) = published_events(mock_event_publisher)
        assert event.event_data["source"] == Provenance.SYSTEM.value
        assert event.event_data["changed_by"] == "system"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("source", "changed_by"),
        [(Provenance.UI, "ui"), (Provenance.MCP, "mcp")],
    )
    async def test_a_link_records_the_origin_the_caller_named(
        self,
        service: TaskService,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
        source: Provenance,
        changed_by: str,
    ) -> None:
        await link(service, mock_transaction, source=source, changed_by=changed_by)

        (event,) = published_events(mock_event_publisher)
        assert event.event_data["source"] == source.value
        assert event.event_data["changed_by"] == changed_by

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("source", "changed_by"),
        [(Provenance.UI, "ui"), (Provenance.MCP, "mcp")],
    )
    async def test_an_unlink_records_the_origin_the_caller_named(
        self,
        service: TaskService,
        mock_event_publisher: AsyncMock,
        mock_transaction: AsyncMock,
        source: Provenance,
        changed_by: str,
    ) -> None:
        await unlink(service, mock_transaction, source=source, changed_by=changed_by)

        (event,) = published_events(mock_event_publisher)
        assert event.event_data["source"] == source.value
        assert event.event_data["changed_by"] == changed_by
