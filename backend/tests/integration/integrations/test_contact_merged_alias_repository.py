"""Integration tests: ``ContactMergedAliasRepository`` remembers merged records.

A contact merge records every external record the merged-away contact held,
so an importer that meets one again routes it to the contact that absorbed
it instead of creating a new contact.
"""

import pytest
from core_shared.repositories.contact_merged_alias_repository import (
    ContactMergedAliasRepository,
    ContactRecord,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.contact_seeding import TEST_USER_ID, seed_contact

OTHER_USER_ID = "contact-alias-other"
MERGED_AWAY_ID = 987_654


@pytest.mark.integration
class TestContactMergedAliasRepository:
    async def test_a_recorded_alias_is_found_by_its_source_and_id(
        self, clean_database: AsyncConnection
    ) -> None:
        survivor = await seed_contact(clean_database)
        repo = ContactMergedAliasRepository(clean_database)

        await repo.record_aliases(
            contact_id=survivor,
            merged_contact_id=MERGED_AWAY_ID,
            user_id=TEST_USER_ID,
            records=[
                ContactRecord(integration_source="google", external_id="people/g2"),
                ContactRecord(integration_source="immich", external_id="p-2"),
            ],
        )

        google = await repo.find_alias(
            user_id=TEST_USER_ID, integration_source="google", external_id="people/g2"
        )
        immich = await repo.find_alias(
            user_id=TEST_USER_ID, integration_source="immich", external_id="p-2"
        )
        assert google is not None
        assert (google.contact_id, google.merged_contact_id) == (
            survivor,
            MERGED_AWAY_ID,
        )
        assert immich is not None
        assert immich.contact_id == survivor

    async def test_an_alias_is_the_owners_only(
        self, clean_database: AsyncConnection
    ) -> None:
        survivor = await seed_contact(clean_database)
        repo = ContactMergedAliasRepository(clean_database)
        await repo.record_aliases(
            contact_id=survivor,
            merged_contact_id=MERGED_AWAY_ID,
            user_id=TEST_USER_ID,
            records=[ContactRecord(integration_source="google", external_id="g")],
        )

        assert (
            await repo.find_alias(
                user_id=OTHER_USER_ID, integration_source="google", external_id="g"
            )
            is None
        )
        assert (
            await repo.find_alias(
                user_id=TEST_USER_ID, integration_source="immich", external_id="g"
            )
            is None
        )

    async def test_a_record_already_aliased_keeps_its_contact(
        self, clean_database: AsyncConnection
    ) -> None:
        first = await seed_contact(clean_database)
        second = await seed_contact(clean_database)
        repo = ContactMergedAliasRepository(clean_database)
        record = ContactRecord(integration_source="google", external_id="g")

        await repo.record_aliases(
            contact_id=first,
            merged_contact_id=MERGED_AWAY_ID,
            user_id=TEST_USER_ID,
            records=[record],
        )
        await repo.record_aliases(
            contact_id=second,
            merged_contact_id=MERGED_AWAY_ID + 1,
            user_id=TEST_USER_ID,
            records=[record],
        )

        found = await repo.find_alias(
            user_id=TEST_USER_ID, integration_source="google", external_id="g"
        )
        assert found is not None
        assert found.contact_id == first

    async def test_repointing_moves_every_alias_to_the_absorbing_contact(
        self, clean_database: AsyncConnection
    ) -> None:
        absorbed = await seed_contact(clean_database)
        survivor = await seed_contact(clean_database)
        repo = ContactMergedAliasRepository(clean_database)
        await repo.record_aliases(
            contact_id=absorbed,
            merged_contact_id=MERGED_AWAY_ID,
            user_id=TEST_USER_ID,
            records=[ContactRecord(integration_source="immich", external_id="p")],
        )

        await repo.repoint_aliases(
            source_contact_id=absorbed,
            target_contact_id=survivor,
            user_id=TEST_USER_ID,
        )

        assert [a.external_id for a in await repo.aliases_for_contact(survivor)] == [
            "p"
        ]
        assert await repo.aliases_for_contact(absorbed) == []

    async def test_deleting_the_contact_deletes_its_aliases(
        self, clean_database: AsyncConnection
    ) -> None:
        survivor = await seed_contact(clean_database)
        repo = ContactMergedAliasRepository(clean_database)
        await repo.record_aliases(
            contact_id=survivor,
            merged_contact_id=MERGED_AWAY_ID,
            user_id=TEST_USER_ID,
            records=[ContactRecord(integration_source="google", external_id="g")],
        )

        await clean_database.execute(
            text("DELETE FROM contacts WHERE id = :id"), {"id": survivor}
        )

        assert (
            await repo.find_alias(
                user_id=TEST_USER_ID, integration_source="google", external_id="g"
            )
            is None
        )
