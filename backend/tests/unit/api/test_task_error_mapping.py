"""Unit tests for the task domain errors' JSON:API representation.

The specification requires a rejected invariant to return "a clear, actionable
error naming the constraint" on every surface. That obligation starts here: each
task error carries its own machine-readable code and the status its domain
assigned it, so the controller and MCP tool arriving in Phase 5 inherit a correct
payload rather than defining one.
"""

import datetime

import pytest
from core_shared.models.journals import JournalNotFoundError
from core_shared.models.tasks import (
    TaskAnchorJournalNotFoundError,
    TaskDomainError,
    TaskDueDateInPastError,
    TaskDueJournalNotFutureError,
    TaskJournalIsAnchorError,
    TaskListArchivedError,
    TaskListBusyError,
    TaskListChangedConcurrentlyError,
    TaskListIsTemplateError,
    TaskListJournalNotFoundError,
    TaskListRemovalNeedsJournalsError,
    TaskNotFoundError,
    TaskReopenNotAcknowledgedError,
    TaskStatus,
    TaskStatusTransitionError,
    TaskTemplateNotFoundError,
    TaskValidationError,
)

from app.api.error_handlers import create_domain_error_response


@pytest.mark.unit
class TestTaskErrorMapping:
    """Each task invariant failure is distinguishable in the response."""

    def test_anchor_journal_not_found_maps_to_its_own_code(self) -> None:
        """An unreachable anchor is a 404 with a code of its own."""
        response = create_domain_error_response(
            TaskAnchorJournalNotFoundError("due", 22)
        )

        error = response.errors[0]
        assert error.code == "TASK_ANCHOR_JOURNAL_NOT_FOUND"
        assert error.status == "404"
        assert "22" in (error.detail or "")

    def test_a_removal_without_both_journals_maps_to_its_own_conflict(
        self,
    ) -> None:
        """A 409 of its own, so a surface can offer the ways out it names."""
        response = create_domain_error_response(
            TaskListRemovalNeedsJournalsError(
                7, missing_creating=False, missing_due=True
            )
        )

        error = response.errors[0]
        assert error.code == "TASK_LIST_REMOVAL_NEEDS_JOURNALS"
        assert error.status == "409"
        assert "no due journal" in (error.detail or "")

    def test_due_journal_not_future_maps_to_its_own_code(self) -> None:
        """A past due journal is a 400 — a rejected request, not a missing one."""
        response = create_domain_error_response(
            TaskDueJournalNotFutureError(
                22, datetime.date(2026, 8, 4), datetime.date(2026, 8, 5)
            )
        )

        error = response.errors[0]
        assert error.code == "TASK_DUE_JOURNAL_NOT_FUTURE"
        assert error.status == "400"

    def test_due_date_in_past_maps_to_its_own_code(self) -> None:
        """A past due date is a 400 with a code apart from the journal rule's."""
        response = create_domain_error_response(
            TaskDueDateInPastError(datetime.date(2026, 8, 4), datetime.date(2026, 8, 5))
        )

        error = response.errors[0]
        assert error.code == "TASK_DUE_DATE_IN_PAST"
        assert error.status == "400"
        assert "2026-08-04" in (error.detail or "")

    def test_the_two_creation_failures_are_told_apart(self) -> None:
        """Distinct invariants get distinct codes, not one shared task error."""
        anchor = create_domain_error_response(
            TaskAnchorJournalNotFoundError("creating", 11)
        )
        not_future = create_domain_error_response(
            TaskDueJournalNotFutureError(
                22, datetime.date(2026, 8, 4), datetime.date(2026, 8, 5)
            )
        )

        assert anchor.errors[0].code != not_future.errors[0].code

    def test_existing_task_errors_keep_their_codes(self) -> None:
        """The errors Phases 1 and 2 shipped are mapped too, not left generic."""
        assert (
            create_domain_error_response(TaskNotFoundError(7)).errors[0].code
            == "TASK_NOT_FOUND"
        )
        assert (
            create_domain_error_response(TaskValidationError("text", "required"))
            .errors[0]
            .code
            == "TASK_VALIDATION_ERROR"
        )

    def test_an_unmapped_task_error_still_answers_generically(self) -> None:
        """The base class falls back rather than failing to render."""
        response = create_domain_error_response(TaskDomainError("something", 400))

        assert response.errors[0].code == "DOMAIN_ERROR"

    def test_an_anchor_journal_refusal_maps_to_its_own_code(self) -> None:
        """A journal already linked in an anchor role is a 409 of its own.

        Distinguishability is the point rather than tidiness: a surface that can
        tell this apart from a plain not-found can say *"that journal is already
        the due one"*, while one that cannot has only "error" to show. 409
        because the request is well formed and the journal is a real one of the
        caller's — what it conflicts with is the role that journal already holds.
        """
        response = create_domain_error_response(TaskJournalIsAnchorError(7, 22, "due"))

        error = response.errors[0]
        assert error.code == "TASK_JOURNAL_IS_ANCHOR"
        assert error.status == "409"
        assert "22" in (error.detail or "")
        assert "retarget" in (error.detail or "").lower()

    def test_the_anchor_refusal_is_told_apart_from_a_missing_journal(self) -> None:
        """The two rejections attaching can produce must not share a code.

        A journal that is not the user's and one that is already an anchor are
        different problems with different remedies — pick another journal, versus
        it is already linked — and a client can only branch on them if the codes
        differ.
        """
        anchor = create_domain_error_response(TaskJournalIsAnchorError(7, 22, "due"))
        missing = create_domain_error_response(JournalNotFoundError(22))

        assert anchor.errors[0].code != missing.errors[0].code
        assert missing.errors[0].code == "JOURNAL_NOT_FOUND"
        assert missing.errors[0].status == "404"


@pytest.mark.unit
class TestTheUnacknowledgedReopenIsTellableApart:
    """A refusal a surface can act on, rather than one it can only display.

    Retargeting a *done* task reopens it, and the specification says the product
    must say so before it happens. That is only buildable if the refusal is
    distinguishable: a surface that can tell this apart from a validation
    failure can offer *"reopen it anyway"*, while one that cannot has only
    *"invalid"* to show — which is not a choice a user can act on.

    This is the item Phase 7 carried forward. Until the code existed, a REST
    caller saw the generic ``DOMAIN_ERROR``, which is exactly the outcome the
    phase's third acceptance criterion rules out.
    """

    def test_it_has_its_own_code(self) -> None:
        response = create_domain_error_response(TaskReopenNotAcknowledgedError(7))

        assert response.errors[0].code == "TASK_REOPEN_NOT_ACKNOWLEDGED"

    def test_it_is_a_conflict_rather_than_a_bad_request(self) -> None:
        """The body is well formed and the journal is real, future and owned.

        What it conflicts with is the state the task is in, which is 409 for the
        same reason a refused status transition is.
        """
        response = create_domain_error_response(TaskReopenNotAcknowledgedError(7))

        assert response.errors[0].status == "409"

    def test_it_does_not_fall_through_to_the_generic_domain_error(self) -> None:
        """The failure Phase 7 carried forward, pinned where it happened.

        An unmapped ``TaskDomainError`` renders as ``DOMAIN_ERROR``, which is
        precisely what this error did before it was given a code — correct while
        no endpoint raised it, and useless to the endpoint that now does.
        """
        reopen = create_domain_error_response(TaskReopenNotAcknowledgedError(7))
        unmapped = create_domain_error_response(TaskDomainError("something", 409))

        assert unmapped.errors[0].code == "DOMAIN_ERROR"
        assert reopen.errors[0].code != unmapped.errors[0].code

    def test_it_is_told_apart_from_a_refused_status_transition(self) -> None:
        """Both are 409s about a task's state, and they are not the same refusal.

        A refused transition tells the caller to retarget; this one *is* the
        retarget, and tells them to confirm. Sharing a code would send a client
        round in a circle.
        """
        reopen = create_domain_error_response(TaskReopenNotAcknowledgedError(7))
        transition = create_domain_error_response(
            TaskStatusTransitionError(TaskStatus.CANCELLED, TaskStatus.DONE)
        )

        assert reopen.errors[0].status == transition.errors[0].status == "409"
        assert reopen.errors[0].code != transition.errors[0].code

    def test_the_detail_names_the_task_and_the_way_through(self) -> None:
        """An actionable error says what to do, not merely what went wrong."""
        detail = (
            create_domain_error_response(TaskReopenNotAcknowledgedError(7))
            .errors[0]
            .detail
        )

        assert "7" in (detail or "")
        assert "acknowledge" in (detail or "").lower()


@pytest.mark.unit
class TestAnArchivedListRefusalIsTellableApart:
    """An archived list exists and is the caller's; what it refuses is writing.

    So it is neither a 404 nor a 400 but a 409 of its own, which lets a surface
    say *"unarchive it first"* rather than *"not found"*.
    """

    def test_it_has_its_own_code_and_a_conflict_status(self) -> None:
        response = create_domain_error_response(TaskListArchivedError(12))

        error = response.errors[0]
        assert error.code == "TASK_LIST_ARCHIVED"
        assert error.status == "409"
        assert "12" in (error.detail or "")
        assert "unarchive" in (error.detail or "").lower()


@pytest.mark.unit
class TestATemplateIsNotAWorkingList:
    """The template exists and is the caller's, so a write to its tasks is a
    409 of its own rather than *"not found"*."""

    def test_it_has_its_own_code_and_a_conflict_status(self) -> None:
        response = create_domain_error_response(TaskListIsTemplateError(12))

        error = response.errors[0]
        assert error.code == "TASK_LIST_IS_TEMPLATE"
        assert error.status == "409"
        assert "12" in (error.detail or "")
        assert "template" in (error.detail or "")


@pytest.mark.unit
class TestAMissingTemplate:
    def test_it_has_its_own_code_and_names_the_id(self) -> None:
        response = create_domain_error_response(TaskTemplateNotFoundError(12))

        error = response.errors[0]
        assert error.code == "TASK_TEMPLATE_NOT_FOUND"
        assert error.status == "404"
        assert error.detail == "Task template with ID 12 not found"


@pytest.mark.unit
class TestABusyListIsARetryableConflict:
    """A list delete that meets another writer on the same list refuses rather
    than deadlocking; the refusal is the reorder race's own 409, so a surface
    that already re-reads on ``TASK_LIST_CHANGED`` handles it unchanged."""

    def test_it_is_a_list_changed_conflict(self) -> None:
        assert issubclass(TaskListBusyError, TaskListChangedConcurrentlyError)

        response = create_domain_error_response(TaskListBusyError(12))

        error = response.errors[0]
        assert error.code == "TASK_LIST_CHANGED"
        assert error.status == "409"

    def test_its_message_names_the_list_and_says_to_retry(self) -> None:
        error = TaskListBusyError(12)

        assert error.task_list_id == 12
        assert "Task list 12" in error.message
        assert "retry" in error.message.lower()


@pytest.mark.unit
class TestAnUnreachableAssociatedJournalIsTellableApart:
    """A list's journal that is missing or somebody else's is a 404 of its own,
    naming the field, so the picker that chose it can be marked rather than the
    list being reported as missing."""

    def test_it_has_its_own_code_and_names_the_field(self) -> None:
        response = create_domain_error_response(TaskListJournalNotFoundError(31))

        error = response.errors[0]
        assert error.code == "TASK_LIST_JOURNAL_NOT_FOUND"
        assert error.status == "404"
        assert "31" in (error.detail or "")
        assert error.meta == {"field": "associated_journal_id"}

    def test_its_message_says_nothing_about_whose_journal_it_is(self) -> None:
        error = TaskListJournalNotFoundError(31)

        assert error.journal_id == 31
        assert error.message == (
            "Journal with ID 31 not found. A list can only be associated with "
            "a journal that exists and belongs to you."
        )
