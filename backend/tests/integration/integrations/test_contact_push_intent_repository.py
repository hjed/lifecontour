"""Integration tests: ``ContactPushIntentRepository`` allows one create at a time."""

from uuid import UUID

import pytest
from core_shared.repositories.contact_push_intent_repository import (
    ClosedIntent,
    ContactPushIntentRepository,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.contact_seeding import TEST_USER_ID, seed_contact

OTHER_USER_ID = "push-intent-other"


async def _open(
    conn: AsyncConnection,
    contact_id: int,
    *,
    source: str = "google",
    user_id: str = TEST_USER_ID,
) -> UUID | None:
    return await ContactPushIntentRepository(conn).open_intent(
        contact_id=contact_id, integration_source=source, user_id=user_id
    )


async def _opened(conn: AsyncConnection, contact_id: int) -> UUID:
    intent_id = await _open(conn, contact_id)
    assert intent_id is not None
    return intent_id


async def _age(conn: AsyncConnection, intent_id: UUID, hours: int) -> None:
    await conn.execute(
        text("""
            UPDATE contact_push_intents
            SET created_at = now() - make_interval(hours => :hours)
            WHERE id = :id
        """),
        {"id": intent_id, "hours": hours},
    )


@pytest.mark.integration
class TestContactPushIntentRepository:
    async def test_an_open_intent_blocks_only_its_own_source(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        await _opened(clean_database, contact_id)

        assert await _open(clean_database, contact_id) is None
        assert await _open(clean_database, contact_id, source="immich") is not None

    async def test_a_closed_intent_makes_room_for_a_new_one(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        first = await _opened(clean_database, contact_id)
        repo = ContactPushIntentRepository(clean_database)

        closed = await repo.close_intent(first, user_id=TEST_USER_ID)

        assert closed is ClosedIntent.CONTACT_WAITING
        assert await _opened(clean_database, contact_id) != first

    async def test_an_intent_expires_after_a_day_and_is_then_renewed(
        self, clean_database: AsyncConnection
    ) -> None:
        """It keeps its id, by which the first attempt's record is known."""
        contact_id = await seed_contact(clean_database)
        first = await _opened(clean_database, contact_id)

        await _age(clean_database, first, hours=23)
        assert await _open(clean_database, contact_id) is None
        await _age(clean_database, first, hours=25)
        assert await _open(clean_database, contact_id) == first
        assert await _open(clean_database, contact_id) is None

    async def test_an_intent_outlives_its_contact(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        intent_id = await _opened(clean_database, contact_id)
        await clean_database.execute(
            text("DELETE FROM contacts WHERE id = :cid"), {"cid": contact_id}
        )
        repo = ContactPushIntentRepository(clean_database)

        assert await _open(clean_database, contact_id) is None
        closed = await repo.close_intent(intent_id, user_id=TEST_USER_ID)
        assert closed is ClosedIntent.CONTACT_DELETED

    async def test_another_user_can_neither_open_nor_close_it(
        self, clean_database: AsyncConnection
    ) -> None:
        contact_id = await seed_contact(clean_database)
        repo = ContactPushIntentRepository(clean_database)

        assert await _open(clean_database, contact_id, user_id=OTHER_USER_ID) is None
        intent_id = await _opened(clean_database, contact_id)
        assert (
            await repo.close_intent(intent_id, user_id=OTHER_USER_ID)
            is ClosedIntent.ALREADY_CLOSED
        )
        assert (
            await repo.close_intent(intent_id, user_id=TEST_USER_ID)
            is ClosedIntent.CONTACT_WAITING
        )
