"""A sync that meets a merged-away record never brings its contact back.

The record still names the contact that absorbed it: through a secondary link,
or, once that row is gone, through its merged alias. The event may only add
what that contact lacks. Covers both events, for Google and Immich.
"""

from typing import Any

import pytest
from core_shared.models.contacts.important_date_types import ImportantDateType
from core_shared.models.contacts.sync_scope import ContactSyncField, ContactSyncScope
from core_shared.models.outbox import OutboxEvent
from core_shared.repositories import ContactMergedAliasRepository, ContactRecord
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.integrations.outbox_event_processor import OutboxEventProcessor
from tests.integration.contact_seeding import TEST_USER_ID, seed_contact
from tests.integration.integrations.link_consolidation_helpers import (
    build_contact_service,
    seed_contact_link,
)

MERGED_AWAY_ID = 717_171
SCOPE = ContactSyncScope(
    fields=frozenset(ContactSyncField),
    important_date_types=frozenset({ImportantDateType.BIRTHDAY}),
)


async def _apply(
    conn: AsyncConnection,
    sync_type: str,
    *,
    source: str = "google",
    etag: str = "etag-new",
    force_apply: bool = False,
    **contact_data: Any,
) -> dict[str, Any]:
    event = OutboxEvent.create_contact_sync_event(
        contact_data={
            "user_id": TEST_USER_ID,
            "first_name": "Caterina",
            "last_name": "de Sousa",
            **contact_data,
        },
        integration_source=source,
        external_id="merged-away",
        sync_type=sync_type,
        etag=etag,
        user_id=TEST_USER_ID,
        sync_scope=SCOPE,
        force_apply=force_apply,
    )
    return await OutboxEventProcessor(build_contact_service(conn), conn).process_event(
        event
    )


async def _merged_contact(
    conn: AsyncConnection, *, source: str = "google", linked: bool
) -> int:
    """A contact that absorbed ``merged-away``, whose link may since be gone."""
    contact_id = await seed_contact(
        conn, first_name="Caterina", last_name="De Sousa", company="Acme"
    )
    await ContactMergedAliasRepository(conn).record_aliases(
        contact_id=contact_id,
        merged_contact_id=MERGED_AWAY_ID,
        user_id=TEST_USER_ID,
        records=[ContactRecord(source, "merged-away")],
    )
    if linked:
        await seed_contact_link(
            conn, contact_id, "merged-away", source=source, merged_from=MERGED_AWAY_ID
        )
    await seed_contact_link(conn, contact_id, "own", source=source)
    return contact_id


async def _contacts(conn: AsyncConnection) -> list[tuple[Any, ...]]:
    rows = await conn.execute(
        text(
            "SELECT id, first_name, last_name, company, job_title FROM contacts "
            "WHERE user_id = :u ORDER BY id"
        ),
        {"u": TEST_USER_ID},
    )
    return [tuple(row) for row in rows]


async def _links(conn: AsyncConnection, contact_id: int) -> dict[str, tuple[Any, ...]]:
    rows = await conn.execute(
        text(
            "SELECT external_id, version_hash, merged_from_contact_id "
            "FROM sync_metadata WHERE internal_id = :c"
        ),
        {"c": contact_id},
    )
    return {row.external_id: (row[1], row[2]) for row in rows}


@pytest.mark.integration
class TestInboundMergedRecords:
    @pytest.mark.parametrize("sync_type", ["created", "updated"])
    @pytest.mark.parametrize("linked", [True, False], ids=["secondary", "alias-only"])
    @pytest.mark.parametrize("source", ["google", "immich"])
    async def test_only_fills_what_the_absorbing_contact_lacks(
        self, clean_database: AsyncConnection, source: str, linked: bool, sync_type: str
    ) -> None:
        contact_id = await _merged_contact(clean_database, source=source, linked=linked)

        result = await _apply(
            clean_database,
            sync_type,
            source=source,
            company="Initech",
            job_title="Engineer",
        )

        assert (result["status"], result["contact_id"]) == ("success", contact_id)
        assert await _contacts(clean_database) == [
            (contact_id, "Caterina", "De Sousa", "Acme", "Engineer")
        ]
        expected: dict[str, tuple[Any, ...]] = {"own": ("etag-old", None)}
        if linked:
            expected["merged-away"] = ("etag-new", MERGED_AWAY_ID)
        assert await _links(clean_database, contact_id) == expected

    async def test_with_nothing_to_add_the_contact_is_not_written(
        self, clean_database: AsyncConnection
    ) -> None:
        """A write would bump ``updated_at`` and owe Google a pointless push."""
        contact_id = await _merged_contact(clean_database, linked=True)
        await clean_database.execute(
            text("UPDATE contacts SET updated_at = '2026-01-01Z' WHERE id = :c"),
            {"c": contact_id},
        )

        result = await _apply(clean_database, "updated", company="Initech")

        assert (result["status"], result["reason"]) == ("skipped", "nothing_to_fill")
        assert await clean_database.scalar(
            text("SELECT updated_at = '2026-01-01Z' FROM contacts WHERE id = :c"),
            {"c": contact_id},
        )
        links = await _links(clean_database, contact_id)
        assert links["merged-away"] == ("etag-new", MERGED_AWAY_ID)

    async def test_a_field_cleared_locally_stays_cleared_through_a_full_sync(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await _merged_contact(clean_database, linked=True)
        await clean_database.execute(
            text(
                "UPDATE contacts SET updated_at = now() + interval '1 hour' "
                "WHERE id = :c"
            ),
            {"c": contact_id},
        )

        result = await _apply(
            clean_database,
            "updated",
            etag="etag-old",
            force_apply=True,
            job_title="Engineer",
        )

        assert result["reason"] == "unpushed_local_changes"
        [(_, _, _, _, job_title)] = await _contacts(clean_database)
        assert job_title is None

    async def test_an_email_another_contact_holds_is_a_conflict_not_a_new_contact(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await _merged_contact(clean_database, linked=False)
        other = await seed_contact(clean_database, first_name="Other")
        await clean_database.execute(
            text(
                "INSERT INTO contact_methods "
                "(contact_id, method_type, value, is_primary) "
                "VALUES (:c, 'email', 'shared@example.com', true)"
            ),
            {"c": other},
        )

        result = await _apply(
            clean_database,
            "created",
            methods=[
                {
                    "method_type": "email",
                    "value": "shared@example.com",
                    "is_primary": True,
                }
            ],
        )

        assert (result["status"], result["reason"]) == ("conflict", "duplicate_email")
        assert [row[0] for row in await _contacts(clean_database)] == [
            contact_id,
            other,
        ]

    async def test_a_filled_photo_uses_the_absorbing_contacts_own_url(
        self, clean_database: AsyncConnection
    ) -> None:
        """An event queued before the merge names the contact that is gone."""
        contact_id = await _merged_contact(clean_database, source="immich", linked=True)

        await _apply(
            clean_database,
            "updated",
            source="immich",
            photo_url=f"/api/contacts/{MERGED_AWAY_ID}/avatar",
        )

        assert await clean_database.scalar(
            text("SELECT photo_url FROM contacts WHERE id = :c"), {"c": contact_id}
        ) == (f"/api/contacts/{contact_id}/avatar")

    async def test_the_primary_link_still_applies_in_full(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database, company="Acme")
        await seed_contact_link(clean_database, contact_id, "merged-away")

        await _apply(clean_database, "updated", company="Initech")

        assert await _contacts(clean_database) == [
            (contact_id, "Caterina", "de Sousa", "Initech", None)
        ]
