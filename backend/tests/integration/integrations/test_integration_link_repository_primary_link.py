"""Integration tests: a contact's link reads choose its primary link.

A merge can leave a contact with several links from one source: its own
(primary) and the ones moved from the merged-away contact (secondary, marked
with ``merged_from_contact_id``). The moved rows are often the older ones, so
"first by id" would pick a secondary. Per-contact reads take the primary,
and fall back to the oldest secondary only when no primary is left, so a
contact never reads as unlinked while it still holds a link.
"""

import pytest
from core_shared.repositories.integration_link_repository import (
    IntegrationLinkRepository,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.contact_seeding import TEST_USER_ID, seed_contact

MERGED_AWAY_ID = 424_242


async def _immich_link(
    connection: AsyncConnection,
    contact_id: int,
    person_id: str,
    *,
    merged_from: int | None = None,
) -> None:
    await connection.execute(
        text("""
            INSERT INTO sync_metadata (
                user_id, internal_id, integration_source, external_id,
                last_synced_at, version_hash, sync_status, internal_entity_type,
                external_entity_type, merged_from_contact_id
            ) VALUES (
                :uid, :cid, 'immich', :pid, now(), 'h', 'success', 'contact',
                'person', :merged_from
            )
        """),
        {
            "uid": TEST_USER_ID,
            "cid": contact_id,
            "pid": person_id,
            "merged_from": merged_from,
        },
    )


async def _person_ids(repo: IntegrationLinkRepository, contact_id: int) -> list[str]:
    """The single link chosen for the contact, then every link in order."""
    link = await repo.find_external_by_internal("contact", contact_id, "immich")
    linked = await repo.contact_external_ids(contact_id, "immich", user_id=TEST_USER_ID)
    return [link["external_id"] if link else "", *linked]


@pytest.mark.integration
class TestPrimaryLinkFirst:
    async def test_the_primary_link_wins_over_an_older_secondary(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        await _immich_link(
            clean_database, contact_id, "moved", merged_from=MERGED_AWAY_ID
        )
        await _immich_link(clean_database, contact_id, "own")

        repo = IntegrationLinkRepository(clean_database)

        assert await _person_ids(repo, contact_id) == ["own", "own", "moved"]

    async def test_the_oldest_secondary_stands_in_when_no_primary_is_left(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        await _immich_link(
            clean_database, contact_id, "first-moved", merged_from=MERGED_AWAY_ID
        )
        await _immich_link(
            clean_database, contact_id, "second-moved", merged_from=MERGED_AWAY_ID
        )

        repo = IntegrationLinkRepository(clean_database)

        assert await _person_ids(repo, contact_id) == [
            "first-moved",
            "first-moved",
            "second-moved",
        ]
