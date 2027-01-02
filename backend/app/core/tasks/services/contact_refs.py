"""Contacts as the task read surfaces show them, resolved for one owner.

Shared by the task reads and the template reads, so a contact carries the same
name and photo on a task and on a template's task.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core_shared.models.tasks import TaskContactRef

from app.core.journal.services.journal_enrichment_service import (
    contact_display_name,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.core.contacts.models.repositories import ContactRepository


async def resolve_contact_refs(
    contact_repo: ContactRepository, user_id: str, contact_ids: Sequence[int]
) -> dict[int, TaskContactRef]:
    """Every one of the user's contacts among ``contact_ids``, from one lookup.

    Keyed rather than ordered because the order belongs to each *task's* links,
    not to this set: a listing de-duplicates the ids across tasks to ask once,
    then re-reads each task's own link order out of this mapping.

    An id with no row is simply absent: ``task_contacts`` cascades from the
    contact side, so a deleted contact takes its link with it and this is only
    reachable through a race. Another user's contact is absent too: the lookup
    is owner-scoped.
    """
    if not contact_ids:
        return {}

    names = await contact_repo.find_names_by_ids(list(contact_ids), user_id=user_id)
    refs: dict[int, TaskContactRef] = {}
    for contact_id in contact_ids:
        found = names.get(contact_id)
        if found is None:
            continue
        first_name, last_name, photo_url = found
        refs[contact_id] = TaskContactRef(
            id=contact_id,
            display_name=contact_display_name(first_name, last_name, contact_id),
            photo_url=photo_url,
        )
    return refs
