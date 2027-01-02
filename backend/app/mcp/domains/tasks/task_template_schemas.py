"""Task template MCP response schemas."""

from uuid import UUID

from core_shared.models.tasks import RegenerationMode, TaskIcon
from pydantic import BaseModel, Field

from app.mcp.domains.tasks.schemas import TaskContactMCP


class AttachedSeriesMCP(BaseModel):
    """The journal series a template is attached to."""

    id: UUID
    name: str
    regeneration_mode: RegenerationMode = Field(
        description=(
            "When the template is copied: each_journal for each upcoming journal "
            "of the series, as it joins; after_previous for the next upcoming "
            "journal only, then the following one once that has passed"
        )
    )


class TemplateTaskMCP(BaseModel):
    """One task on a template: no status, dates or journals."""

    id: int
    text: str
    flagged: bool
    icon: TaskIcon | None = Field(description="Icon key from the fixed set, or null")
    contacts: list[TaskContactMCP]


class TaskTemplateMCP(BaseModel):
    """A task template, as every template-returning tool answers."""

    id: int = Field(description="The template's id, which is its task list id")
    name: str
    icon: TaskIcon | None = Field(description="Icon key from the fixed set, or null")
    archived: bool
    archived_at: str | None = Field(
        description="ISO 8601 instant the template was archived, or null"
    )
    task_count: int = Field(description="How many tasks the template holds")
    copy_count: int = Field(
        description=(
            "How many of the user's lists were copied from it, archived ones included"
        )
    )
    attached_series: AttachedSeriesMCP | None = Field(
        description="The series it is attached to, or null"
    )
    created_at: str | None = Field(description="ISO 8601 instant")
    updated_at: str | None = Field(description="ISO 8601 instant")


class TaskTemplatesMCP(BaseModel):
    """Every one of the user's task templates the filter matches."""

    templates: list[TaskTemplateMCP]


class TaskTemplateWithTasksMCP(TaskTemplateMCP):
    """A task template with its tasks."""

    tasks: list[TemplateTaskMCP] = Field(
        description="Every task on the template, in the user's order"
    )
