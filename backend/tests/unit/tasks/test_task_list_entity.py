"""Unit tests for the TaskList domain entity.

Construction-time validation covers what the entity alone can know: the owner,
the name, the icon and the position — ``ensure_writable`` holds the one
read-only rule of an archived list, and ``ensure_tasks_writable`` adds that a
template holds no work. Ownership of the list needs the repository
and the acting user, so that rule lives in the service layer.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from core_shared.models.tasks import (
    MAX_TASK_LIST_NAME_LENGTH,
    RegenerationMode,
    SeriesAttachment,
    TaskIcon,
    TaskList,
    TaskListArchivedError,
    TaskListIsTemplateError,
    TaskListKind,
    TaskListValidationError,
    TaskValidationError,
)

USER_ID = "test-user-123"
ARCHIVED_AT = datetime(2026, 11, 1, 9, 30, tzinfo=UTC)
ATTACHMENT = SeriesAttachment(
    series_id=UUID("0b8f7c1e-5d0a-4a53-9a3e-2f1f5a0c7d11"),
    mode=RegenerationMode.AFTER_PREVIOUS,
)


def _task_list(**overrides: Any) -> TaskList:
    """Build a valid list, overriding individual fields per test."""
    kwargs: dict[str, Any] = {"user_id": USER_ID, "name": "Packing"}
    kwargs.update(overrides)
    return TaskList(**kwargs)


@pytest.mark.unit
class TestTaskListConstruction:
    """Valid TaskList construction."""

    def test_a_list_needs_only_an_owner_and_a_name(self) -> None:
        task_list = _task_list()

        assert task_list.user_id == USER_ID
        assert task_list.name == "Packing"
        assert task_list.icon is None
        assert task_list.position is None
        assert task_list.archived_at is None
        assert task_list.associated_journal_id is None
        assert task_list.kind is TaskListKind.ORDINARY
        assert task_list.copied_from_template_id is None
        assert task_list.series_attachment is None
        assert task_list.auto_archived is False
        assert task_list.id is None
        assert task_list.created_at is None
        assert task_list.updated_at is None

    def test_a_list_carries_its_icon_position_and_archive_time(self) -> None:
        task_list = _task_list(
            icon=TaskIcon.LUGGAGE, position=3, archived_at=ARCHIVED_AT, id=7
        )

        assert task_list.icon is TaskIcon.LUGGAGE
        assert task_list.position == 3
        assert task_list.archived_at == ARCHIVED_AT
        assert task_list.id == 7

    def test_a_list_carries_its_associated_journal(self) -> None:
        assert _task_list(associated_journal_id=12).associated_journal_id == 12

    def test_position_zero_is_the_top(self) -> None:
        assert _task_list(position=0).position == 0

    def test_a_name_at_the_length_bound_is_accepted(self) -> None:
        name = "x" * MAX_TASK_LIST_NAME_LENGTH

        assert _task_list(name=name).name == name

    def test_fields_are_keyword_only(self) -> None:
        """Later phases add fields; positional construction would break then."""
        with pytest.raises(TypeError):
            TaskList(USER_ID, "Packing")  # type: ignore[call-arg]


@pytest.mark.unit
class TestTaskListArchivedState:
    """Archived is derived from the archive time, never stored separately."""

    def test_a_list_without_an_archive_time_is_not_archived(self) -> None:
        assert _task_list().is_archived is False

    def test_a_list_with_an_archive_time_is_archived(self) -> None:
        assert _task_list(archived_at=ARCHIVED_AT).is_archived is True


@pytest.mark.unit
class TestTaskListValidation:
    """Each refusal names the field it is about."""

    @pytest.mark.parametrize("user_id", ["", "   "])
    def test_an_owner_is_required(self, user_id: str) -> None:
        with pytest.raises(TaskListValidationError) as exc_info:
            _task_list(user_id=user_id)

        assert exc_info.value.field == "user_id"

    @pytest.mark.parametrize("name", ["", "   ", "\t\n"])
    def test_a_name_is_required(self, name: str) -> None:
        with pytest.raises(TaskListValidationError) as exc_info:
            _task_list(name=name)

        assert exc_info.value.field == "name"

    def test_a_name_over_the_length_bound_is_refused(self) -> None:
        with pytest.raises(TaskListValidationError) as exc_info:
            _task_list(name="x" * (MAX_TASK_LIST_NAME_LENGTH + 1))

        assert exc_info.value.field == "name"

    @pytest.mark.parametrize("icon", ["plane", "not-an-icon"])
    def test_an_icon_must_come_from_the_fixed_set(self, icon: str) -> None:
        """A bare string is refused even when it spells a real key: the
        surfaces parse into ``TaskIcon`` before the entity sees it."""
        with pytest.raises(TaskListValidationError) as exc_info:
            _task_list(icon=icon)

        assert exc_info.value.field == "icon"

    def test_a_negative_position_is_refused(self) -> None:
        with pytest.raises(TaskListValidationError) as exc_info:
            _task_list(position=-1)

        assert exc_info.value.field == "position"

    @pytest.mark.parametrize("journal_id", [0, -1])
    def test_an_associated_journal_must_be_a_real_journal_id(
        self, journal_id: int
    ) -> None:
        with pytest.raises(TaskListValidationError) as exc_info:
            _task_list(associated_journal_id=journal_id)

        assert exc_info.value.field == "associated_journal_id"


@pytest.mark.unit
class TestTaskListKinds:
    """What each kind may carry, mirroring the CHECKs of migration 0155."""

    def test_the_stored_kinds_are_pinned(self) -> None:
        """They are ``task_lists.kind`` values, so a renamed one would leave
        rows the entity cannot read back."""
        assert {kind.value for kind in TaskListKind} == {
            "ordinary",
            "template",
            "instance",
        }

    def test_an_ordinary_list_may_be_made_from_a_template(self) -> None:
        task_list = _task_list(copied_from_template_id=4, associated_journal_id=12)

        assert task_list.kind is TaskListKind.ORDINARY
        assert task_list.copied_from_template_id == 4

    def test_an_instance_carries_its_template_journal_and_marker(self) -> None:
        instance = _task_list(
            kind=TaskListKind.INSTANCE,
            copied_from_template_id=4,
            associated_journal_id=12,
            auto_archived=True,
        )

        assert instance.copied_from_template_id == 4
        assert instance.associated_journal_id == 12
        assert instance.auto_archived is True

    def test_an_instance_may_have_lost_its_template_and_journal(self) -> None:
        """Either can be deleted while the copy lives on."""
        instance = _task_list(kind=TaskListKind.INSTANCE)

        assert instance.copied_from_template_id is None
        assert instance.associated_journal_id is None

    def test_an_archived_template_keeps_its_attachment(self) -> None:
        template = _task_list(
            kind=TaskListKind.TEMPLATE,
            series_attachment=ATTACHMENT,
            archived_at=ARCHIVED_AT,
        )

        assert template.series_attachment == ATTACHMENT

    @pytest.mark.parametrize(
        ("overrides", "field"),
        [
            pytest.param({"kind": "template"}, "kind", id="unparsed kind"),
            pytest.param(
                {"kind": TaskListKind.TEMPLATE, "copied_from_template_id": 4},
                "copied_from_template_id",
                id="template that is a copy",
            ),
            pytest.param(
                {"kind": TaskListKind.TEMPLATE, "associated_journal_id": 12},
                "associated_journal_id",
                id="template on a journal",
            ),
            pytest.param(
                {"copied_from_template_id": 0},
                "copied_from_template_id",
                id="template id of zero",
            ),
            pytest.param(
                {"id": 7, "copied_from_template_id": 7},
                "copied_from_template_id",
                id="copy of itself",
            ),
            pytest.param(
                {"series_attachment": ATTACHMENT},
                "attached_series_id",
                id="ordinary list on a series",
            ),
            pytest.param(
                {"kind": TaskListKind.INSTANCE, "series_attachment": ATTACHMENT},
                "attached_series_id",
                id="instance on a series",
            ),
            pytest.param(
                {"auto_archived": True}, "auto_archived", id="ordinary auto-archived"
            ),
            pytest.param(
                {"kind": TaskListKind.TEMPLATE, "auto_archived": True},
                "auto_archived",
                id="template auto-archived",
            ),
        ],
    )
    def test_an_impossible_combination_is_refused(
        self, overrides: dict[str, Any], field: str
    ) -> None:
        with pytest.raises(TaskListValidationError) as exc_info:
            _task_list(**overrides)

        assert exc_info.value.field == field


@pytest.mark.unit
class TestTaskListValidationError:
    """List refusals reach the surfaces exactly as task refusals do."""

    def test_is_a_task_validation_error(self) -> None:
        with pytest.raises(TaskValidationError):
            _task_list(name="")

    def test_carries_a_400_and_the_field_as_data(self) -> None:
        with pytest.raises(TaskListValidationError) as exc_info:
            _task_list(name="")

        assert exc_info.value.status_code == 400
        assert exc_info.value.error_meta() == {"field": "name"}


@pytest.mark.unit
class TestEnsureWritable:
    """An archived list is read-only: the one rule every list write consults."""

    def test_an_active_list_may_be_written(self) -> None:
        _task_list(id=7).ensure_writable()

    def test_an_archived_list_refuses_naming_itself(self) -> None:
        archived = _task_list(id=7, archived_at=ARCHIVED_AT)

        with pytest.raises(TaskListArchivedError) as exc_info:
            archived.ensure_writable()

        assert exc_info.value.status_code == 409
        assert exc_info.value.task_list_id == 7
        assert "unarchive" in exc_info.value.message

    def test_an_archived_list_keeps_its_journal_and_stays_read_only(self) -> None:
        """An archived list still shows, marked archived, on its journal's page,
        so archiving never drops the association — but it still refuses writes."""
        archived = _task_list(id=7, archived_at=ARCHIVED_AT, associated_journal_id=12)

        assert archived.associated_journal_id == 12
        with pytest.raises(TaskListArchivedError):
            archived.ensure_writable()


class TestATemplateHoldsNoWork:
    """A template is a pattern: the one rule every write to a list's tasks asks."""

    @pytest.mark.parametrize(
        ("kind", "expected"),
        [
            (TaskListKind.ORDINARY, True),
            (TaskListKind.INSTANCE, True),
            (TaskListKind.TEMPLATE, False),
        ],
    )
    def test_every_kind_but_a_template_is_a_working_list(
        self, kind: TaskListKind, expected: bool
    ) -> None:
        assert _task_list(kind=kind).is_working_list is expected

    @pytest.mark.parametrize("kind", [TaskListKind.ORDINARY, TaskListKind.INSTANCE])
    def test_an_active_working_lists_tasks_may_be_written(
        self, kind: TaskListKind
    ) -> None:
        _task_list(id=7, kind=kind).ensure_tasks_writable()

    @pytest.mark.parametrize("archived_at", [None, ARCHIVED_AT])
    def test_a_template_refuses_as_a_template_even_when_archived(
        self, archived_at: datetime | None
    ) -> None:
        """Unarchiving it would not help, so that is never the answer given."""
        template = _task_list(id=7, kind=TaskListKind.TEMPLATE, archived_at=archived_at)

        with pytest.raises(TaskListIsTemplateError) as exc_info:
            template.ensure_tasks_writable()

        assert exc_info.value.status_code == 409
        assert exc_info.value.task_list_id == 7

    def test_an_archived_working_list_refuses_as_archived(self) -> None:
        with pytest.raises(TaskListArchivedError):
            _task_list(id=7, archived_at=ARCHIVED_AT).ensure_tasks_writable()

    def test_a_template_itself_may_still_be_written(self) -> None:
        """Renaming or archiving a template is not a write to its tasks."""
        _task_list(id=7, kind=TaskListKind.TEMPLATE).ensure_writable()
