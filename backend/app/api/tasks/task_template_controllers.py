"""Task template API endpoints.

Thin, like the task list controller: the rules live in the services, this module
opens no transaction and catches no domain error. A missing template, another
user's, and a list that is not a template are all 404 ``TASK_TEMPLATE_NOT_FOUND``.
"""

from typing import Annotated

from core_shared.models.history import Provenance
from core_shared.models.tasks import TaskListArchiveFilter
from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.common.identifiers import DatabaseIdPath
from app.api.common.schemas import get_request_base_url
from app.api.tasks.task_template_schemas import (
    TaskTemplateCollectionResponse,
    TaskTemplateCreateRequest,
    TaskTemplateResponse,
    TaskTemplateWithTasksResponse,
    to_task_template_resource,
    to_task_template_with_tasks_resource,
)
from app.core.tasks.services.task_list_service import TaskListService
from app.core.tasks.services.task_template_read_service import TaskTemplateReadService
from app.infrastructure.auth.models import SessionUser

router = APIRouter(tags=["tasks"])


@router.post("/task-templates", status_code=status.HTTP_201_CREATED)
@inject
async def create_task_template(
    template_request: TaskTemplateCreateRequest,
    request: Request,
    task_list_service: FromDishka[TaskListService],
    template_read_service: FromDishka[TaskTemplateReadService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],  # Require authentication
) -> TaskTemplateResponse:
    """Create a task template with no tasks.

    Raises:
        400: A blank or too-long name, an icon outside the fixed set, an unknown
             attribute, or another resource type.
    """
    attributes = template_request.data.attributes
    created = await task_list_service.create_template(
        user_id=user.id,
        name=attributes.name,
        icon=attributes.icon,
        transaction=connection,
        source=Provenance.UI,
        changed_by="ui",
    )
    return TaskTemplateResponse(
        data=to_task_template_resource(
            await template_read_service.view(user.id, created),
            get_request_base_url(request),
        )
    )


@router.get("/task-templates")
@inject
async def list_task_templates(
    request: Request,
    template_read_service: FromDishka[TaskTemplateReadService],
    user: FromDishka[SessionUser],  # Require authentication
    archived: Annotated[
        TaskListArchiveFilter,
        Query(
            description=(
                "Which templates by archived state: 'active' (default) and 'all' "
                "oldest first, 'archived' most recently archived first"
            )
        ),
    ] = TaskListArchiveFilter.ACTIVE,
) -> TaskTemplateCollectionResponse:
    """List your task templates, each with its task count and attached series.

    Unpaged. Read one template for its tasks.

    Raises:
        400: An unknown ``archived`` value.
    """
    base_url = get_request_base_url(request)
    views = await template_read_service.list_templates(user.id, archived)
    return TaskTemplateCollectionResponse(
        data=[to_task_template_resource(view, base_url) for view in views]
    )


@router.get("/task-templates/{template_id}")
@inject
async def get_task_template(
    template_id: DatabaseIdPath,
    request: Request,
    template_read_service: FromDishka[TaskTemplateReadService],
    user: FromDishka[SessionUser],  # Require authentication
) -> TaskTemplateWithTasksResponse:
    """Read one of your task templates with its tasks, archived or not.

    Raises:
        400: An out-of-range id.
        404: No such template, it is not yours, or the list is not a template —
             indistinguishably.
    """
    found = await template_read_service.read_template(user.id, template_id)
    return TaskTemplateWithTasksResponse(
        data=to_task_template_with_tasks_resource(found, get_request_base_url(request))
    )
