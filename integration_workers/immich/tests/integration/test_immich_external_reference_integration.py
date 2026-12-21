"""
Integration tests for ImmichSyncService integration-link DB operations.

These exercise who a synced person resolves to and the raw SQL in
``_upsert_sync_metadata`` against a real PostgreSQL database via asyncpg.

Since ITER15-001 the worker writes the canonical link to ``sync_metadata`` only
(``external_references`` has been retired).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest
from core_shared.repositories import ContactMergedAliasRepository, ContactRecord
from core_shared.testing.seeding import seed_contact
from sqlalchemy import text

from immich_models import ImmichPerson
from immich_sync_service import ImmichSyncService

# The user these tests act as, and so the owner of the contacts they seed.
CONTACT_OWNER = "test-user-immich"


@pytest.fixture
def sync_service(async_connection: Any) -> ImmichSyncService:
    """Build a sync service bound to the real test connection.

    The API client is mocked because these tests only exercise the
    database-access methods, which never touch the Immich API.
    """
    return ImmichSyncService(
        api_client=AsyncMock(),
        connection=async_connection,
        user_id="test-user-immich",
        integration_source="immich",
    )


class TestCreateVsUpdateReadsSyncMetadata:
    """The create-vs-update decision keys on the canonical sync_metadata link."""

    @pytest.mark.asyncio
    async def test_existing_sync_metadata_link_takes_update_path(
        self,
        sync_service: ImmichSyncService,
        async_connection: Any,
    ) -> None:
        """A person already linked via sync_metadata is not re-linked/created.

        With a ``sync_metadata`` link present, the worker must see the existing
        link and short-circuit to the unchanged/update path instead of
        name-matching and creating a duplicate.
        """
        contact_id = await seed_contact(
            async_connection,
            first_name="Synced",
            last_name="Person",
            user_id=CONTACT_OWNER,
        )
        person_id = "sync-meta-existing-1"

        person = ImmichPerson(id=person_id, name="Synced Person")
        version_hash = sync_service.calculate_version_hash(person)
        await sync_service._upsert_sync_metadata(
            external_id=person_id,
            internal_id=contact_id,
            version_hash=version_hash,
        )

        outcome = await sync_service.sync_people_batch([person.model_dump()])

        # Found via sync_metadata, hash unchanged → no new link, no duplicate.
        assert outcome.linked == 0
        assert outcome.unchanged == 1


async def _fetch_sync_metadata(connection: Any, person_id: str) -> Any:
    """Fetch the Immich sync_metadata row for a person, or None."""
    result = await connection.execute(
        text("""
            SELECT internal_id, internal_entity_type, external_entity_type,
                   version_hash
            FROM sync_metadata
            WHERE integration_source = 'immich'
              AND external_id = :person_id
        """),
        {"person_id": person_id},
    )
    return result.fetchone()


class TestAutoLinkDualWrite:
    """The name-match auto-link writes the canonical sync_metadata link only."""

    @pytest.mark.asyncio
    async def test_upsert_sync_metadata_persists_entity_types(
        self,
        sync_service: ImmichSyncService,
        async_connection: Any,
    ) -> None:
        """The worker upsert persists contact/person entity types on real asyncpg."""
        await sync_service._upsert_sync_metadata(
            external_id="person-entity-types",
            internal_id=4242,
            version_hash="vh-1",
        )

        row = await _fetch_sync_metadata(async_connection, "person-entity-types")
        assert row is not None
        assert row.internal_id == 4242
        assert row.internal_entity_type == "contact"
        assert row.external_entity_type == "person"

    @pytest.mark.asyncio
    async def test_auto_link_writes_sync_metadata_only(
        self,
        sync_service: ImmichSyncService,
        async_connection: Any,
    ) -> None:
        """A single name match writes the canonical sync_metadata link."""
        contact_id = await seed_contact(
            async_connection,
            first_name="Autolink",
            last_name="Onlywrite",
            user_id=CONTACT_OWNER,
        )
        person_id = "auto-link-person-1"

        person = ImmichPerson(id=person_id, name="Autolink Onlywrite")
        outcome = await sync_service.sync_people_batch([person.model_dump()])

        assert outcome.linked == 1

        # The canonical sync_metadata link is present and typed...
        row = await _fetch_sync_metadata(async_connection, person_id)
        assert row is not None
        assert row.internal_id == contact_id
        assert row.internal_entity_type == "contact"
        assert row.external_entity_type == "person"


class TestLinkOwner:
    """The worker's link is the syncing user's and never re-points another's."""

    @pytest.mark.asyncio
    async def test_upsert_sync_metadata_stamps_the_syncing_user(
        self,
        sync_service: ImmichSyncService,
        async_connection: Any,
    ) -> None:
        await sync_service._upsert_sync_metadata(
            external_id="person-owned",
            internal_id=4343,
            version_hash="vh-1",
        )
        await sync_service._upsert_sync_metadata(
            external_id="person-owned",
            internal_id=4343,
            version_hash="vh-2",
        )

        rows = (
            await async_connection.execute(
                text(
                    "SELECT user_id, version_hash FROM sync_metadata "
                    "WHERE external_id = 'person-owned'"
                )
            )
        ).fetchall()
        assert [tuple(row) for row in rows] == [(CONTACT_OWNER, "vh-2")]

    @pytest.mark.asyncio
    async def test_a_person_another_user_links_gets_this_users_own_link(
        self,
        sync_service: ImmichSyncService,
        async_connection: Any,
    ) -> None:
        await async_connection.execute(
            text("""
                INSERT INTO sync_metadata
                    (user_id, internal_id, integration_source, external_id,
                     last_synced_at, version_hash, sync_status)
                VALUES ('other-user', 77, 'immich', 'person-shared',
                        now(), 'theirs', 'success')
            """)
        )

        await sync_service._upsert_sync_metadata(
            external_id="person-shared",
            internal_id=4444,
            version_hash="mine",
        )

        rows = (
            await async_connection.execute(
                text(
                    "SELECT user_id, internal_id, version_hash FROM sync_metadata "
                    "WHERE external_id = 'person-shared'"
                )
            )
        ).fetchall()
        assert {tuple(row) for row in rows} == {
            ("other-user", 77, "theirs"),
            (CONTACT_OWNER, 4444, "mine"),
        }


async def _seed_other_users_link(
    connection: Any, *, integration_source: str, external_id: str
) -> None:
    await connection.execute(
        text(
            """
            INSERT INTO sync_metadata
                (user_id, internal_id, integration_source, external_id,
                 version_hash, sync_status, last_synced_at,
                 internal_entity_type, external_entity_type)
            VALUES ('someone-else', 777, :source, :external_id, 'vh', 'success',
                    NOW(), 'contact', 'person')
            """
        ),
        {"source": integration_source, "external_id": external_id},
    )


class TestLookupsAreTheSyncingUsers:
    """Another user's link for the same Immich id is never this user's."""

    @pytest.mark.asyncio
    async def test_person_link_of_another_user_is_not_found(
        self, sync_service: ImmichSyncService, async_connection: Any
    ) -> None:
        await _seed_other_users_link(
            async_connection, integration_source="immich", external_id="person-x"
        )

        outcome = await sync_service.sync_people_batch(
            [ImmichPerson(id="person-x", name="Nobody Yet").model_dump()]
        )

        assert (outcome.created, outcome.updated) == (1, 0)
        assert await sync_service._find_sync_metadata("person-x") is None

    @pytest.mark.asyncio
    async def test_album_link_of_another_user_is_not_found(
        self, sync_service: ImmichSyncService, async_connection: Any
    ) -> None:
        await _seed_other_users_link(
            async_connection, integration_source="immich_album", external_id="album-x"
        )

        assert await sync_service._find_album_sync_metadata("album-x") is None


MERGED_AWAY_ID = 919_191


class TestAMergedAwayPersonNeverMakesAContact:
    """A merge survives the next sync however the two people are spelled.

    The person's name does not match the contact that absorbed it, so name
    matching would call it new. The link or alias must answer first.
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize("linked", [True, False], ids=["secondary", "alias-only"])
    async def test_it_updates_the_absorbing_contact(
        self, sync_service: ImmichSyncService, async_connection: Any, linked: bool
    ) -> None:
        contact_id = await seed_contact(
            async_connection,
            first_name="Cat",
            last_name="Sousa",
            user_id=CONTACT_OWNER,
        )
        await ContactMergedAliasRepository(async_connection).record_aliases(
            contact_id=contact_id,
            merged_contact_id=MERGED_AWAY_ID,
            user_id=CONTACT_OWNER,
            records=[ContactRecord("immich", "person-merged")],
        )
        await sync_service._upsert_sync_metadata(
            external_id="person-own", internal_id=contact_id, version_hash="vh"
        )
        if linked:
            await sync_service._upsert_sync_metadata(
                external_id="person-merged", internal_id=contact_id, version_hash="vh"
            )
            await async_connection.execute(
                text(
                    "UPDATE sync_metadata SET merged_from_contact_id = :merged "
                    "WHERE external_id = 'person-merged'"
                ),
                {"merged": MERGED_AWAY_ID},
            )

        outcome = await sync_service.sync_people_batch(
            [ImmichPerson(id="person-merged", name="Caterina  De Sousa").model_dump()]
        )

        assert outcome.errors == 0, outcome.error_details
        assert (outcome.created, outcome.linked, outcome.updated) == (0, 0, 1)
        events = (
            await async_connection.execute(
                text(
                    "SELECT event_type FROM outbox_events "
                    "WHERE event_data::text LIKE '%person-merged%'"
                )
            )
        ).fetchall()
        assert [event.event_type for event in events] == ["contact.updated"]
