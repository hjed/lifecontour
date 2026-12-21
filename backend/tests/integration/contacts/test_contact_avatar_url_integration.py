"""Integration tests: a contact's journal avatar link always names the contact.

Merges used to copy the merged-away contact's ``/api/contacts/<id>/avatar`` onto
the survivor, so the picture was requested from a contact that no longer exists.
Rows stored that way are corrected when read, not only when next saved.
"""

import pytest
from core_shared.models.contacts.entities import Contact
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.adapters.sql import SqlContactRepository
from app.core.contacts.adapters.sql.upcoming_important_date_repository import (
    SqlUpcomingImportantDateRepository,
)
from tests.integration.contact_seeding import TEST_USER_ID, seed_contact

MERGED_AWAY_AVATAR = "/api/contacts/737373/avatar"


async def _stored(conn: AsyncConnection, contact_id: int) -> str | None:
    result = await conn.execute(
        text("SELECT photo_url FROM contacts WHERE id = :id"), {"id": contact_id}
    )
    photo_url: str | None = result.scalar_one()
    return photo_url


@pytest.mark.integration
class TestContactAvatarUrl:
    async def test_every_read_names_the_contact_itself(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database, photo_url=MERGED_AWAY_AVATAR)
        await clean_database.execute(
            text("""
                INSERT INTO contact_important_dates
                    (contact_id, date_type, precision, month, day)
                VALUES (:id, 'birthday', 'day_month', 3, 4)
            """),
            {"id": contact_id},
        )
        repo = SqlContactRepository(clean_database)

        found = await repo.find_by_id(contact_id, user_id=TEST_USER_ID)
        [listed] = await repo.get_contacts_by_filters(user_id=TEST_USER_ID)
        names = await repo.find_names_by_ids([contact_id], user_id=TEST_USER_ID)
        [upcoming] = await SqlUpcomingImportantDateRepository(
            clean_database
        ).candidates_for([(3, 4)], user_id=TEST_USER_ID)

        assert found is not None
        assert {
            found.photo_url,
            listed.photo_url,
            names[contact_id][2],
            upcoming.contact.photo_url,
        } == {f"/api/contacts/{contact_id}/avatar"}

    async def test_a_save_stores_the_contacts_own_link(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database, first_name="Kept")
        repo = SqlContactRepository(clean_database)

        await repo.save(
            Contact(
                id=contact_id,
                user_id=TEST_USER_ID,
                first_name="Kept",
                photo_url=MERGED_AWAY_AVATAR,
            )
        )

        stored = await _stored(clean_database, contact_id)
        assert stored == f"/api/contacts/{contact_id}/avatar"

    async def test_a_new_contact_does_not_take_another_contacts_avatar(
        self, clean_database: AsyncConnection
    ) -> None:
        saved = await SqlContactRepository(clean_database).save(
            Contact(
                user_id=TEST_USER_ID, first_name="New", photo_url=MERGED_AWAY_AVATAR
            )
        )

        assert saved.id is not None
        assert await _stored(clean_database, saved.id) is None
