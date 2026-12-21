"""Integration tests: which contact, if any, already answers for a record."""

import pytest
from core_shared.contact_identity import (
    Aliased,
    ContactIdentityResolver,
    PrimaryLink,
    SecondaryLink,
    Unknown,
)
from core_shared.repositories import ContactMergedAliasRepository, ContactRecord
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.contact_seeding import TEST_USER_ID, seed_contact
from tests.integration.integrations.link_consolidation_helpers import (
    seed_contact_link,
)

MERGED_AWAY_ID = 313_131


async def _alias(conn: AsyncConnection, contact_id: int, external_id: str) -> None:
    await ContactMergedAliasRepository(conn).record_aliases(
        contact_id=contact_id,
        merged_contact_id=MERGED_AWAY_ID,
        user_id=TEST_USER_ID,
        records=[ContactRecord("google", external_id)],
    )


@pytest.mark.integration
class TestContactIdentityResolver:
    async def test_each_record_gets_its_own_answer_in_one_lookup(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        await seed_contact_link(
            clean_database, contact_id, "moved", merged_from=MERGED_AWAY_ID
        )
        await seed_contact_link(clean_database, contact_id, "own")
        await _alias(clean_database, contact_id, "unlinked")

        owners = await ContactIdentityResolver(clean_database).resolve_many(
            user_id=TEST_USER_ID,
            integration_source="google",
            external_ids=["own", "moved", "unlinked", "new"],
        )

        assert owners == {
            "own": PrimaryLink(contact_id),
            "moved": SecondaryLink(contact_id),
            "unlinked": Aliased(contact_id),
            "new": Unknown(),
        }

    async def test_a_link_answers_before_the_alias_of_the_same_record(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        await seed_contact_link(clean_database, contact_id, "own")
        await seed_contact_link(
            clean_database, contact_id, "moved", merged_from=MERGED_AWAY_ID
        )
        await _alias(clean_database, contact_id, "moved")

        owner = await ContactIdentityResolver(clean_database).resolve(
            user_id=TEST_USER_ID, integration_source="google", external_id="moved"
        )

        assert owner == SecondaryLink(contact_id)

    async def test_the_oldest_secondary_is_primary_when_no_primary_is_left(
        self, clean_database: AsyncConnection
    ) -> None:
        """Pushes go to it, so edits made there must come back in full."""
        contact_id = await seed_contact(clean_database)
        for external_id in ("first", "second"):
            await seed_contact_link(
                clean_database, contact_id, external_id, merged_from=MERGED_AWAY_ID
            )

        owners = await ContactIdentityResolver(clean_database).resolve_many(
            user_id=TEST_USER_ID,
            integration_source="google",
            external_ids=["first", "second"],
        )

        assert owners == {
            "first": PrimaryLink(contact_id),
            "second": SecondaryLink(contact_id),
        }

    async def test_another_user_or_source_is_unknown(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        await seed_contact_link(clean_database, contact_id, "own")
        await _alias(clean_database, contact_id, "unlinked")
        resolver = ContactIdentityResolver(clean_database)

        for user_id, source in (("someone-else", "google"), (TEST_USER_ID, "immich")):
            assert await resolver.resolve_many(
                user_id=user_id,
                integration_source=source,
                external_ids=["own", "unlinked"],
            ) == {"own": Unknown(), "unlinked": Unknown()}
