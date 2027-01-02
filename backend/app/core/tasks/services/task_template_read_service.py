"""Reading templates back for their owner.

Separate from :class:`TaskListReadService` because no working-list read returns
a template. Every read is owner-scoped, so another user's template is reported
exactly as a missing one.
"""

from collections.abc import Sequence
from uuid import UUID

from core_shared.models.tasks import (
    AttachedSeries,
    Task,
    TaskList,
    TaskListArchiveFilter,
    TaskListKind,
    TaskTemplateNotFoundError,
    TemplateTask,
    TemplateView,
    TemplateWithTasks,
)

from app.core.contacts.models.repositories import ContactRepository
from app.core.journal.models.repositories import JournalSeriesRepository
from app.core.tasks.models.repositories import TaskListRepository, TaskRepository
from app.core.tasks.services.contact_refs import resolve_contact_refs


class TaskTemplateReadService:
    """Reads the owner's templates."""

    def __init__(
        self,
        task_list_repo: TaskListRepository,
        task_repo: TaskRepository,
        contact_repo: ContactRepository,
        series_repo: JournalSeriesRepository,
    ) -> None:
        self.task_list_repo = task_list_repo
        self.task_repo = task_repo
        self.contact_repo = contact_repo
        self.series_repo = series_repo

    async def read_template(self, user_id: str, template_id: int) -> TemplateWithTasks:
        """One of the user's templates with its tasks, in their manual order.

        Raises:
            TaskTemplateNotFoundError: No such list, it belongs to someone
                else, or it is not a template.
        """
        template = await self.task_list_repo.find_by_id(template_id, user_id)
        if template is None or template.kind is not TaskListKind.TEMPLATE:
            raise TaskTemplateNotFoundError(template_id)

        # A template's tasks are never closed, so its open tasks are all of them.
        tasks = await self.task_repo.find_open_tasks_on_list(template_id, user_id)
        (view,) = await self._views(user_id, [template], {template_id: len(tasks)})
        return TemplateWithTasks(
            view=view, tasks=await self._template_tasks(user_id, tasks)
        )

    async def list_templates(
        self, user_id: str, archived: TaskListArchiveFilter
    ) -> tuple[TemplateView, ...]:
        """The user's templates for one archived filter, without their tasks.

        Oldest first for ``ACTIVE`` and ``ALL``, most recently archived first
        for ``ARCHIVED``.
        """
        templates = await self.task_list_repo.list_templates(user_id, archived)
        return await self._counted_views(user_id, templates)

    async def view(self, user_id: str, template: TaskList) -> TemplateView:
        """One of the user's templates as a write answers with it."""
        (view,) = await self._counted_views(user_id, [template])
        return view

    async def _counted_views(
        self, user_id: str, templates: Sequence[TaskList]
    ) -> tuple[TemplateView, ...]:
        """The templates in the order given, their tasks counted in one read."""
        task_counts = await self.task_repo.count_open_tasks_by_list(
            [template.id for template in templates if template.id], user_id
        )
        return await self._views(user_id, templates, task_counts)

    async def _views(
        self,
        user_id: str,
        templates: Sequence[TaskList],
        task_counts: dict[int, int],
    ) -> tuple[TemplateView, ...]:
        """The templates in the order given, their series and copies each read once."""
        template_ids = [template.id for template in templates if template.id]
        copy_counts = await self.task_list_repo.count_copies_by_template(
            template_ids, user_id
        )
        series_names = await self.series_repo.find_names_by_ids(
            [
                template.series_attachment.series_id
                for template in templates
                if template.series_attachment is not None
            ],
            user_id,
        )
        return tuple(
            TemplateView(
                template=template,
                task_count=task_counts.get(template.id or 0, 0),
                copy_count=copy_counts.get(template.id or 0, 0),
                attached_series=_attached_series(template, series_names),
            )
            for template in templates
        )

    async def _template_tasks(
        self, user_id: str, tasks: Sequence[Task]
    ) -> tuple[TemplateTask, ...]:
        """The tasks in the order given, each with its contacts in link order."""
        # A task read from the database always has an id.
        by_id = {task.id: task for task in tasks if task.id is not None}
        contact_ids = await self.task_repo.list_contact_ids_for_tasks(
            list(by_id), user_id
        )
        contacts = await resolve_contact_refs(
            self.contact_repo,
            user_id,
            list(dict.fromkeys(id_ for ids in contact_ids.values() for id_ in ids)),
        )
        return tuple(
            TemplateTask(
                id=task_id,
                text=task.text,
                flagged=task.flagged,
                icon=task.icon,
                contacts=tuple(
                    contacts[contact_id]
                    for contact_id in contact_ids.get(task_id, [])
                    if contact_id in contacts
                ),
            )
            for task_id, task in by_id.items()
        )


def _attached_series(
    template: TaskList, series_names: dict[UUID, str]
) -> AttachedSeries | None:
    """The template's series, or ``None`` when it was deleted since the template was read."""
    attachment = template.series_attachment
    if attachment is None or attachment.series_id not in series_names:
        return None
    return AttachedSeries(
        id=attachment.series_id,
        name=series_names[attachment.series_id],
        mode=attachment.mode,
    )
