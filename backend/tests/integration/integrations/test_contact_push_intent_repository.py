"""Integration tests: ``ContactPushIntentRepository`` allows one create at a time."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from core_shared.repositories.contact_push_intent_repository import (
    ClosedIntent,
    ContactPushIntentRepository,
    PushedContent,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.contact_seeding import TEST_USER_ID, seed_contact

OTHER_USER_ID = "push-intent-other"
_SENT = PushedContent(
    version=datetime(2026, 12, 1, tzinfo=UTC), entries={"emailAddresses": ["a@b"]}
)


async def _open(
    conn: AsyncConnection,
    contact_id: int,
    *,
    source: str = "google",
    user_id: str = TEST_USER_ID,
    pushed: PushedContent = _SENT,
) -> UUID | None:
    return await ContactPushIntentRepository(conn).open_intent(
        contact_id=contact_id, integration_source=source, user_id=user_id, pushed=pushed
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
        assert (
            await repo.close_intent(first, user_id=TEST_USER_ID)
            is ClosedIntent.ALREADY_CLOSED
        )
        assert await _opened(clean_database, contact_id) != first

    async def test_an_intent_expires_after_a_day_and_is_then_renewed(
        self, clean_database: AsyncConnection
    ) -> None:
        """It keeps its id, by which the first attempt's record is known."""
        contact_id = await seed_contact(clean_database)
        first = await _opened(clean_database, contact_id)

        resent = PushedContent(version=None, entries={})

        await _age(clean_database, first, hours=23)
        assert await _open(clean_database, contact_id, pushed=resent) is None
        await _age(clean_database, first, hours=25)
        assert await _open(clean_database, contact_id, pushed=resent) == first
        assert await _open(clean_database, contact_id) is None
        known = await ContactPushIntentRepository(clean_database).find_creates(
            [first], integration_source="google", user_id=TEST_USER_ID
        )
        assert known[first].pushed == resent

    async def test_an_intent_outlives_its_contact(
        self, clean_database: AsyncConnection
    ) -> None:
        """For good: the create may have left more records than one."""
        contact_id = await seed_contact(clean_database)
        intent_id = await _opened(clean_database, contact_id)
        await clean_database.execute(
            text("DELETE FROM contacts WHERE id = :cid"), {"cid": contact_id}
        )
        repo = ContactPushIntentRepository(clean_database)

        assert await _open(clean_database, contact_id) is None
        for _ in range(2):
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

    async def test_every_create_is_known_by_its_intent_finished_or_not(
        self, clean_database: AsyncConnection
    ) -> None:
        """A finished create is remembered too, after its contact is deleted."""
        repo = ContactPushIntentRepository(clean_database)
        waiting = await seed_contact(clean_database)
        abandoned_contact = await seed_contact(clean_database)
        linked = await seed_contact(clean_database)
        forgotten_contact = await seed_contact(clean_database)
        unfinished = await _opened(clean_database, waiting)
        abandoned = await _opened(clean_database, abandoned_contact)
        finished = await _opened(clean_database, linked)
        forgotten = await _opened(clean_database, forgotten_contact)
        for intent_id in (finished, forgotten):
            await repo.close_intent(intent_id, user_id=TEST_USER_ID)
        for contact_id in (abandoned_contact, forgotten_contact):
            await clean_database.execute(
                text("DELETE FROM contacts WHERE id = :cid"), {"cid": contact_id}
            )
        ids = [unfinished, abandoned, finished, forgotten, uuid4()]

        known = await repo.find_creates(
            ids, integration_source="google", user_id=TEST_USER_ID
        )
        others = await repo.find_creates(
            ids, integration_source="google", user_id=OTHER_USER_ID
        )

        assert {
            key: (create.contact_id, create.finished) for key, create in known.items()
        } == {
            unfinished: (waiting, False),
            abandoned: (None, False),
            finished: (linked, True),
            forgotten: (None, True),
        }
        assert known[unfinished].pushed == _SENT
        assert others == {}
