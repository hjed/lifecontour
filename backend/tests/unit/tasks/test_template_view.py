"""Unit tests: a template view holds a template."""

import pytest
from core_shared.models.tasks import TaskList, TaskListKind, TemplateView


@pytest.mark.parametrize("kind", [TaskListKind.ORDINARY, TaskListKind.INSTANCE])
def test_a_working_list_is_refused(kind: TaskListKind) -> None:
    working = TaskList(id=4, user_id="u", name="Groceries", kind=kind)

    with pytest.raises(ValueError, match="Task list 4 is not a template"):
        TemplateView(template=working, task_count=0, copy_count=0, attached_series=None)
