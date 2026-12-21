"""Shared helpers for the integration-link consolidation integration tests.

Used by both the Phase 3 read tests and the Phase 4 write tests so the
``ContactService`` wiring lives in one place.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.adapters.sql import (
    SqlContactEventPublisher,
    SqlContactFieldHistoryRepository,
    SqlContactRepository,
    SqlTagRepository,
)
from app.core.contacts.services import ContactService
from app.core.tasks.adapters.sql.task_list_repository import SqlTaskListRepository
from tests.integration.contact_seeding import TEST_USER_ID


async def seed_contact_link(
    conn: AsyncConnection,
    contact_id: int,
    external_id: str,
    *,
    source: str = "google",
    merged_from: int | None = None,
) -> None:
    """Link a contact to a record; ``merged_from`` makes the link secondary."""
    await conn.execute(
        text("""
            INSERT INTO sync_metadata (
                user_id, internal_id, integration_source, external_id,
                last_synced_at, version_hash, sync_status, internal_entity_type,
                external_entity_type, merged_from_contact_id
            ) VALUES (
                :uid, :cid, :source, :ext, now(), 'etag-old', 'success', 'contact',
                'person', :merged_from
            )
        """),
        {
            "uid": TEST_USER_ID,
            "cid": contact_id,
            "source": source,
            "ext": external_id,
            "merged_from": merged_from,
        },
    )


def build_contact_service(conn: AsyncConnection) -> ContactService:
    """Build a real ContactService bound to the test connection."""
    from app.core.contacts.services import (
        AddressValidationService,
        ContactHistoryService,
        ContactValidationService,
        TagHierarchyService,
        TagService,
    )

    contact_repo = SqlContactRepository(conn)
    tag_repo = SqlTagRepository(conn)
    history_repo = SqlContactFieldHistoryRepository(conn)
    event_publisher = SqlContactEventPublisher(conn)
    tag_hierarchy_service = TagHierarchyService(tag_repo)

    return ContactService(
        contact_repo=contact_repo,
        tag_repo=tag_repo,
        history_repo=history_repo,
        event_publisher=event_publisher,
        address_validation_service=AddressValidationService(),
        contact_validation_service=ContactValidationService(contact_repo),
        history_service=ContactHistoryService(
            history_repo, contact_repo, SqlTaskListRepository(conn)
        ),
        tag_hierarchy_service=tag_hierarchy_service,
        tag_service=TagService(
            tag_repo=tag_repo,
            tag_hierarchy_service=tag_hierarchy_service,
            event_publisher=event_publisher,
        ),
    )
