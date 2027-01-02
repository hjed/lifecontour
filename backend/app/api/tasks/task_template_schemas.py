"""JSON:API schemas for task templates.

A template's tasks are plain objects rather than ``tasks`` resources: they have
no status, date, journal or recurrence, so they are not the tasks the task
endpoints answer with.
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from core_shared.models.tasks import (
    AttachedSeries,
    RegenerationMode,
    TaskIcon,
    TemplateTask,
    TemplateView,
    TemplateWithTasks,
)
from pydantic import BaseModel, ConfigDict, Field

from app.api.common.schemas import JsonApiCreateRequest, JsonApiLinks, JsonApiResponse
from app.api.tasks.schemas import TaskContactRefSchema, to_contact_ref

TASK_TEMPLATE_RESOURCE_TYPE: Literal["task-templates"] = "task-templates"


class AttachedSeriesSchema(BaseModel):
    """The journal series a template is attached to."""

    id: UUID = Field(..., description="The series' id")
    name: str = Field(..., description="The series' name")
    regeneration_mode: RegenerationMode = Field(
        ...,
        description=(
            "When the template is copied: 'each_journal' for each upcoming journal "
            "of the series, as it joins; 'after_previous' for the next upcoming "
            "journal only, then the following one once that has passed"
        ),
    )


class TemplateTaskSchema(BaseModel):
    """One task on a template."""

    id: int = Field(..., description="The task's id")
    text: str = Field(..., description="What to do")
    flagged: bool = Field(..., description="Whether copies of it are flagged")
    icon: TaskIcon | None = Field(
        default=None, description="Icon key from the fixed set, or null"
    )
    contacts: list[TaskContactRefSchema] = Field(
        ..., description="The contacts linked to it, in the order they were linked"
    )


class TaskTemplateAttributes(BaseModel):
    """A template as every answer shows it."""

    name: str = Field(..., description="The template's name")
    icon: TaskIcon | None = Field(
        default=None, description="Icon key from the fixed set, or null"
    )
    archived: bool = Field(..., description="Whether the template is archived")
    archived_at: datetime | None = Field(
        default=None, description="When the template was archived, or null"
    )
    task_count: int = Field(..., description="How many tasks the template holds")
    copy_count: int = Field(
        ...,
        description=(
            "How many of your lists were copied from it, archived ones included"
        ),
    )
    attached_series: AttachedSeriesSchema | None = Field(
        default=None, description="The series it is attached to, or null"
    )
    created_at: datetime | None = Field(default=None, description="Creation time")
    updated_at: datetime | None = Field(default=None, description="Last update time")


class TaskTemplateResource(BaseModel):
    """A template resource, without its tasks."""

    type: Literal["task-templates"] = Field(
        default=TASK_TEMPLATE_RESOURCE_TYPE, description="Resource type"
    )
    id: str = Field(..., description="Template ID, which is its task list ID")
    attributes: TaskTemplateAttributes = Field(..., description="Template attributes")
    links: JsonApiLinks | None = Field(default=None, description="Resource links")


class TaskTemplateResponse(JsonApiResponse[TaskTemplateResource]):
    """Response holding one template, without its tasks."""


class TaskTemplateCreateAttributes(BaseModel):
    """Attributes a client may send to create a template.

    The name is validated by the domain, as a list's is.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., description="The template's name. Required and non-blank.")
    icon: TaskIcon | None = Field(
        default=None, description="Optional icon key from the fixed set"
    )


class TaskTemplateCreateData(BaseModel):
    """Data for creating a template; the resource type is pinned."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["task-templates"] = Field(
        default=TASK_TEMPLATE_RESOURCE_TYPE, description="Resource type"
    )
    attributes: TaskTemplateCreateAttributes = Field(
        ..., description="Template attributes to create"
    )


class TaskTemplateCreateRequest(JsonApiCreateRequest[TaskTemplateCreateData]):
    """Request model for creating a template."""

    model_config = ConfigDict(extra="forbid")


class TaskTemplateCollectionResponse(BaseModel):
    """Every one of the user's templates the filter matches."""

    data: list[TaskTemplateResource] = Field(
        ..., description="The templates, in the order the filter defines"
    )


class TaskTemplateWithTasksAttributes(TaskTemplateAttributes):
    """A template with its tasks."""

    tasks: list[TemplateTaskSchema] = Field(
        ..., description="Every task on the template, in your order"
    )


class TaskTemplateWithTasksResource(BaseModel):
    """A template resource carrying its tasks."""

    type: Literal["task-templates"] = Field(
        default=TASK_TEMPLATE_RESOURCE_TYPE, description="Resource type"
    )
    id: str = Field(..., description="Template ID, which is its task list ID")
    attributes: TaskTemplateWithTasksAttributes = Field(
        ..., description="Template attributes, with its tasks"
    )
    links: JsonApiLinks | None = Field(default=None, description="Resource links")


class TaskTemplateWithTasksResponse(JsonApiResponse[TaskTemplateWithTasksResource]):
    """Response holding one template with its tasks."""


def task_template_self_link(template_id: int | None, base_url: str) -> str:
    """The canonical URL of a template resource."""
    return f"{base_url}/api/task-templates/{template_id}"


def to_task_template_resource(
    view: TemplateView, base_url: str = ""
) -> TaskTemplateResource:
    """Render a template without its tasks."""
    return TaskTemplateResource(
        id=str(view.template.id),
        attributes=TaskTemplateAttributes(**_attribute_values(view)),
        links=JsonApiLinks(self=task_template_self_link(view.template.id, base_url)),
    )


def to_task_template_with_tasks_resource(
    found: TemplateWithTasks, base_url: str = ""
) -> TaskTemplateWithTasksResource:
    """Render a template with its tasks."""
    template_id = found.view.template.id
    return TaskTemplateWithTasksResource(
        id=str(template_id),
        attributes=TaskTemplateWithTasksAttributes(
            **_attribute_values(found.view),
            tasks=[_template_task(task) for task in found.tasks],
        ),
        links=JsonApiLinks(self=task_template_self_link(template_id, base_url)),
    )


def _attribute_values(view: TemplateView) -> dict[str, Any]:
    """The attributes every template answer shares."""
    template = view.template
    return {
        "name": template.name,
        "icon": template.icon,
        "archived": template.is_archived,
        "archived_at": template.archived_at,
        "task_count": view.task_count,
        "copy_count": view.copy_count,
        "attached_series": _attached_series(view.attached_series),
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }


def _attached_series(series: AttachedSeries | None) -> AttachedSeriesSchema | None:
    if series is None:
        return None
    return AttachedSeriesSchema(
        id=series.id, name=series.name, regeneration_mode=series.mode
    )


def _template_task(task: TemplateTask) -> TemplateTaskSchema:
    return TemplateTaskSchema(
        id=task.id,
        text=task.text,
        flagged=task.flagged,
        icon=task.icon,
        contacts=[to_contact_ref(contact) for contact in task.contacts],
    )
