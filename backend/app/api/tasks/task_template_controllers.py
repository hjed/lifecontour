"""Task template API endpoints.

Thin, like the task list controller: the rules live in the services, this module
opens no transaction and catches no domain error. A missing template, another
user's, and a list that is not a template are all 404 ``TASK_TEMPLATE_NOT_FOUND``.
"""

from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Request

from app.api.common.identifiers import DatabaseIdPath
from app.api.common.schemas import get_request_base_url
from app.api.tasks.task_template_schemas import (
    TaskTemplateWithTasksResponse,
    to_task_template_with_tasks_resource,
)
from app.core.tasks.services.task_template_read_service import TaskTemplateReadService
from app.infrastructure.auth.models import SessionUser

router = APIRouter(tags=["tasks"])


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
