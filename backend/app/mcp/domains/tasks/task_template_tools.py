"""Task template MCP tools.

Controller-equivalents, like the task list tools: they open no transaction and
catch no domain error. Named ``*_task_template`` because ``*_template`` tools are
the outdoor activity templates.
"""

from typing import Annotated, Any

from core_shared.models.history import Provenance
from core_shared.models.tasks import (
    AttachedSeries,
    TaskIcon,
    TaskListArchiveFilter,
    TemplateView,
)
from fastmcp.tools import tool
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.common.identifiers import INT32_MAX
from app.core.tasks.services.task_list_service import TaskListService
from app.core.tasks.services.task_template_read_service import TaskTemplateReadService
from app.mcp.domains.tasks.read_models import contact_mcp
from app.mcp.domains.tasks.task_template_schemas import (
    AttachedSeriesMCP,
    TaskTemplateMCP,
    TaskTemplatesMCP,
    TaskTemplateWithTasksMCP,
    TemplateTaskMCP,
)
from app.mcp.shared.annotations import ADDITIVE_WRITE, READ_ONLY
from app.mcp.shared.arguments import JsonIntOnly
from app.mcp.shared.decorators import mcp_unified_error_handler
from app.mcp.shared.dependencies import (
    get_async_connection,
    get_current_user_id,
    get_task_list_service,
    get_task_template_read_service,
    mcp_depends,
)


def _attached_series(series: AttachedSeries | None) -> AttachedSeriesMCP | None:
    if series is None:
        return None
    return AttachedSeriesMCP(
        id=series.id, name=series.name, regeneration_mode=series.mode
    )


def _template_fields(view: TemplateView) -> dict[str, Any]:
    """The fields every template answer shares."""
    template = view.template
    return {
        "id": template.id,
        "name": template.name,
        "icon": template.icon,
        "archived": template.is_archived,
        "archived_at": (
            template.archived_at.isoformat() if template.archived_at else None
        ),
        "task_count": view.task_count,
        "copy_count": view.copy_count,
        "attached_series": _attached_series(view.attached_series),
        "created_at": template.created_at.isoformat() if template.created_at else None,
        "updated_at": template.updated_at.isoformat() if template.updated_at else None,
    }


@tool(annotations=ADDITIVE_WRITE)
@mcp_unified_error_handler("create_task_template", "task template")
async def create_task_template(
    name: Annotated[
        str,
        Field(
            description="The template's name, as plain text. Required and non-blank."
        ),
    ],
    icon: Annotated[
        TaskIcon | None,
        Field(description="Optional icon, from the fixed set of keys."),
    ] = None,
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_list_service: TaskListService = mcp_depends(get_task_list_service),
    template_read_service: TaskTemplateReadService = mcp_depends(
        get_task_template_read_service
    ),
) -> TaskTemplateMCP:
    """
    Create a task template: a reusable list of tasks for task lists to be copied
    from, such as a packing list. It starts with no tasks and attached to no
    series.

    For a list of tasks to do now, use create_task_list. For an outdoor activity
    template, use create_template. A blank or overlong name is refused naming the
    field.
    """
    user_id = await get_current_user_id()
    created = await task_list_service.create_template(
        user_id=user_id,
        name=name,
        icon=icon,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return TaskTemplateMCP(
        **_template_fields(await template_read_service.view(user_id, created))
    )


@tool(annotations=READ_ONLY)
@mcp_unified_error_handler("list_task_templates", "task template")
async def list_task_templates(
    archived: Annotated[
        TaskListArchiveFilter,
        Field(
            description=(
                "Which templates to return by archived state: 'active' (the "
                "default) and 'all' come oldest first; 'archived' comes most "
                "recently archived first."
            )
        ),
    ] = TaskListArchiveFilter.ACTIVE,
    template_read_service: TaskTemplateReadService = mcp_depends(
        get_task_template_read_service
    ),
) -> TaskTemplatesMCP:
    """
    List the user's task templates: reusable lists of tasks that task lists are
    copied from, such as a packing list. Each comes with its task count, how many
    lists were copied from it and the journal series it is attached to, if any.

    This is how to find a task template: list_task_lists never returns one. Read
    its tasks with get_task_template. Outdoor activity templates are
    search_templates instead.
    """
    user_id = await get_current_user_id()
    views = await template_read_service.list_templates(user_id, archived)
    return TaskTemplatesMCP(
        templates=[TaskTemplateMCP(**_template_fields(view)) for view in views]
    )


@tool(annotations=READ_ONLY)
@mcp_unified_error_handler("get_task_template", "task template")
async def get_task_template(
    template_id: Annotated[
        int,
        Field(ge=1, le=INT32_MAX, description="The id of the task template to read."),
        JsonIntOnly,
    ],
    template_read_service: TaskTemplateReadService = mcp_depends(
        get_task_template_read_service
    ),
) -> TaskTemplateWithTasksMCP:
    """
    Read one of the user's task templates with its tasks, archived or not.

    A task template is a reusable list of tasks that task lists are copied from,
    such as a packing list. It is not an outdoor activity template, which is
    get_template. Its tasks are not work to do: they have no status, due date or
    journal, and no task list read returns them.

    attached_series is the journal series the template is copied for, if any. A
    template that does not exist, one belonging to someone else and an ordinary
    task list are all reported as not found.
    """
    user_id = await get_current_user_id()
    found = await template_read_service.read_template(user_id, template_id)
    return TaskTemplateWithTasksMCP(
        **_template_fields(found.view),
        tasks=[
            TemplateTaskMCP(
                id=task.id,
                text=task.text,
                flagged=task.flagged,
                icon=task.icon,
                contacts=[contact_mcp(contact) for contact in task.contacts],
            )
            for task in found.tasks
        ],
    )
