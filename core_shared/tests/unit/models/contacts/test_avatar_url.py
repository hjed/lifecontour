"""Unit tests for a contact's avatar link."""

import pytest

from core_shared.models.contacts.avatar_url import ContactAvatarUrl


def test_it_points_at_the_contacts_own_avatar() -> None:
    assert str(ContactAvatarUrl(7)) == "/api/contacts/7/avatar"


@pytest.mark.parametrize(
    ("photo_url", "contact_id", "expected"),
    [
        ("/api/contacts/9/avatar", 7, "/api/contacts/7/avatar"),
        ("/api/contacts/7/avatar", 7, "/api/contacts/7/avatar"),
        # Not saved yet, so it has no avatar to point at.
        ("/api/contacts/9/avatar", None, None),
        ("https://example.com/a.png", 7, "https://example.com/a.png"),
        (
            "https://example.com/api/contacts/9/avatar",
            7,
            "https://example.com/api/contacts/9/avatar",
        ),
        (None, 7, None),
    ],
)
def test_another_contacts_avatar_becomes_the_contacts_own(
    photo_url: str | None, contact_id: int | None, expected: str | None
) -> None:
    assert ContactAvatarUrl.owned(photo_url, contact_id) == expected
