"""Create a contact's Google person at most once.

Google offers no way to make a create safe to repeat, and creating a person
cannot share a transaction with saving its link. So the attempt is committed
first, as a push intent, and an attempt nobody finished blocks the next one. The
person carries the intent's id, so a pull can tell what an unknown person is.
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Final
from uuid import UUID

from core_shared.logging import get_logger
from core_shared.repositories import (
    ClosedIntent,
    ContactPushIntentRepository,
    IntegrationLinkRepository,
    PushedContent,
)
from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError
from sqlalchemy.ext.asyncio import AsyncSession

from google_auth_service import GoogleAuthTokensNotFoundError, TokenRefreshFailedError
from google_client import GoogleAPIClient

logger = get_logger(__name__)

_SOURCE = "google"
_REQUEST_TIMEOUT = 408

# The ``clientData`` entry naming the intent that created a person. Users never
# see it, and an update leaves it alone. The id is random, so it means nothing
# to another installation, or to a database restored from before the create.
_MARKER_KEY: Final = "contact-push-intent"


def creating_intent(client_data: Sequence[dict[str, Any]]) -> UUID | None:
    """The intent that created the person with this ``clientData``, if one did.

    ``None`` with several markers too: merging people in Google can combine
    them, and the result was made by no single create.
    """
    markers = [entry for entry in client_data if entry.get("key") == _MARKER_KEY]
    if len(markers) != 1:
        return None
    try:
        return UUID(markers[0].get("value", ""))
    except ValueError:
        return None


class PersonNotNeededError(Exception):
    """This push must not leave a new person: ``reason`` says why."""

    def __init__(self, contact_id: int, reason: str) -> None:
        self.reason = reason
        super().__init__(f"No Google person created for contact {contact_id}: {reason}")


async def create_person_once[T](
    session: AsyncSession,
    client: GoogleAPIClient,
    contact_id: int,
    person_data: dict[str, Any],
    save_link: Callable[[dict[str, Any]], Awaitable[T]],
    *,
    user_id: str,
    pushed: PushedContent,
    replaces: str | None = None,
) -> T:
    """Create the contact's person, save its link and commit both.

    Commits the caller's transaction before calling Google, which also ends
    the caller's push lock. A person whose link cannot be saved is removed
    again; if that fails too, the intent stays and blocks another create.

    ``save_link`` records the new person's link, given the person, and its
    result is returned. ``pushed`` is what ``person_data`` holds, kept on the
    intent for a pull that finds the person before its link is saved.
    ``replaces`` is the linked person Google no longer has, if there was one.

    Raises:
        PersonNotNeededError: The contact is being created by another push,
            was linked by one, or no longer exists.
    """
    intent_id = await _claim(
        session, contact_id, user_id=user_id, pushed=pushed, replaces=replaces
    )
    try:
        person = await client.create_contact(
            {
                **person_data,
                "clientData": [{"key": _MARKER_KEY, "value": str(intent_id)}],
            }
        )
    except Exception as error:
        if _nothing_was_created(error):
            await _abandon(session, client, intent_id, user_id=user_id)
        raise

    try:
        closed = await ContactPushIntentRepository(session).close_intent(
            intent_id, user_id=user_id
        )
        if closed is ClosedIntent.CONTACT_DELETED:
            raise PersonNotNeededError(contact_id, "contact_deleted")
        if closed is ClosedIntent.ALREADY_CLOSED and not await _is_linked(
            session, person["resourceName"], user_id=user_id
        ):
            # A pull met another person this create made, and linked that one.
            raise PersonNotNeededError(contact_id, "linked_meanwhile")
        saved = await save_link(person)
        await session.commit()
    except Exception:
        await _abandon(
            session, client, intent_id, user_id=user_id, person=person["resourceName"]
        )
        raise
    return saved


async def _claim(
    session: AsyncSession,
    contact_id: int,
    *,
    user_id: str,
    pushed: PushedContent,
    replaces: str | None,
) -> UUID:
    """Commit the intent, if the link is still the one the caller read."""
    intent_id = await ContactPushIntentRepository(session).open_intent(
        contact_id=contact_id,
        integration_source=_SOURCE,
        user_id=user_id,
        pushed=pushed,
    )
    if intent_id is None:
        await session.rollback()
        raise PersonNotNeededError(contact_id, "create_in_progress")

    # Read after the intent is ours: a push that finished since the caller read
    # the link has closed its own intent, so only its link gives it away.
    link = await IntegrationLinkRepository(session).contact_push_target(
        contact_id, _SOURCE
    )
    if (link.external_id if link else None) != replaces:
        await session.rollback()
        raise PersonNotNeededError(contact_id, "linked_meanwhile")
    await session.commit()
    return intent_id


async def _is_linked(session: AsyncSession, person: str, *, user_id: str) -> bool:
    link = await IntegrationLinkRepository(session).find_link_by_external(
        _SOURCE, person, user_id=user_id
    )
    return link is not None


async def _abandon(
    session: AsyncSession,
    client: GoogleAPIClient,
    intent_id: UUID,
    *,
    user_id: str,
    person: str | None = None,
) -> None:
    """Undo a failed create, so the next push can try again.

    A commit can land and still fail here, when only its reply is lost: the
    ``person`` is then linked, so it stays. If anything here fails the intent
    stays instead. Never replaces the caller's error.
    """
    try:
        await session.rollback()
        await ContactPushIntentRepository(session).close_intent(
            intent_id, user_id=user_id
        )
        if person is not None:
            if await _is_linked(session, person, user_id=user_id):
                await session.rollback()
                return
            await client.delete_contact(person)
        await session.commit()
    except Exception as e:  # noqa: BLE001
        logger.error(
            "Could not undo a failed Google create",
            intent_id=str(intent_id),
            resource_name=person,
            error=str(e),
        )
    else:
        logger.warning("Undid a failed Google create", resource_name=person)


def _nothing_was_created(error: Exception) -> bool:
    """Whether Google certainly holds no person: it refused, or was not asked.

    A server error or a lost response proves nothing: the person may exist.
    """
    if isinstance(error, HttpError):
        status = int(error.resp.status)
        return 400 <= status < 500 and status != _REQUEST_TIMEOUT
    return isinstance(
        error,
        GoogleAuthError | GoogleAuthTokensNotFoundError | TokenRefreshFailedError,
    )
