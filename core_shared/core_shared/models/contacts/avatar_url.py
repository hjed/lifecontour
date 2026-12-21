"""The journal's link to a contact's avatar."""

import re
from dataclasses import dataclass
from typing import Final

_AVATAR_PATH: Final = re.compile(r"/api/contacts/\d+/avatar")


@dataclass(frozen=True)
class ContactAvatarUrl:
    """Where the journal serves a contact's avatar.

    The path names a contact, so it is only ever right on that contact.
    """

    contact_id: int

    def __str__(self) -> str:
        return f"/api/contacts/{self.contact_id}/avatar"

    @classmethod
    def owned(cls, photo_url: str | None, contact_id: int | None) -> str | None:
        """``photo_url`` as this contact may hold it.

        A journal avatar link becomes the contact's own, or nothing while the
        contact is unsaved. Any other address is returned unchanged.
        """
        if photo_url is None or not _AVATAR_PATH.fullmatch(photo_url):
            return photo_url
        return None if contact_id is None else str(cls(contact_id))
