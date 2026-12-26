"""Reading people's ``clientData`` fails rather than answer for a person it lost.

A person whose lookup failed would otherwise read as one with no ``clientData``,
which the pull imports as a new contact, even when our own create made it.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from google_client import ClientDataUnavailableError, GoogleAPIClient

_MARKER = [{"key": "contact-push-intent", "value": "7"}]


def _client(responses: list[dict[str, Any]]) -> GoogleAPIClient:
    client = GoogleAPIClient(
        auth_service=AsyncMock(),
        google_account_email="person@example.com",
        google_client_id="client-id",
        google_client_secret="client-secret",  # noqa: S106
        user_id=1,
    )
    service = MagicMock()
    service.people().getBatchGet().execute.return_value = {"responses": responses}
    client._people_service = service
    return client


@pytest.mark.asyncio
async def test_each_person_is_read_by_its_resource_name() -> None:
    client = _client(
        [
            {"requestedResourceName": "people/a", "person": {"clientData": _MARKER}},
            {"requestedResourceName": "people/b", "person": {}},
        ]
    )

    assert await client.get_client_data(["people/a", "people/b"]) == {
        "people/a": _MARKER,
        "people/b": [],
    }


@pytest.mark.asyncio
async def test_a_person_google_could_not_read_fails_the_read() -> None:
    client = _client(
        [
            {"requestedResourceName": "people/a", "person": {"clientData": _MARKER}},
            {"requestedResourceName": "people/b", "status": {"code": 14}},
        ]
    )

    with pytest.raises(ClientDataUnavailableError, match="people/b"):
        await client.get_client_data(["people/a", "people/b"])
