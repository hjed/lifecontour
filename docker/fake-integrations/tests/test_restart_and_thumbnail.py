"""Fake state that must hold across a container restart, and the Immich image."""

from __future__ import annotations

import importlib
import struct
import zlib
from collections.abc import Iterator

import app as fake
import pytest
from fastapi.testclient import TestClient

_AUTH = {"Authorization": "Bearer fake-token"}
_IMMICH = {"x-api-key": "fake-key"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(fake.app) as test_client:
        assert test_client.post("/__control/reset").status_code == 200
        yield test_client


def test_a_sync_token_from_before_a_restart_lists_people_created_after_it() -> None:
    with TestClient(fake.app) as before:
        before.post("/__control/google/people", json={"names": [{"givenName": "A"}]})
        token = before.get("/v1/people/me/connections", headers=_AUTH).json()[
            "nextSyncToken"
        ]

    restarted = importlib.reload(fake)
    with TestClient(restarted.app) as after:
        created = after.post(
            "/__control/google/people", json={"names": [{"givenName": "B"}]}
        ).json()
        changed = after.get(
            "/v1/people/me/connections", params={"syncToken": token}, headers=_AUTH
        ).json()["connections"]

    assert [p["resourceName"] for p in changed] == [created["resourceName"]]


def _png_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    chunks, offset = [], 8
    while offset < len(data):
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        kind = data[offset + 4 : offset + 8]
        body = data[offset + 8 : offset + 8 + length]
        (crc,) = struct.unpack(">I", data[offset + 8 + length : offset + 12 + length])
        assert crc == zlib.crc32(kind + body)
        chunks.append((kind, body))
        offset += 12 + length
    return chunks


def test_an_immich_thumbnail_is_a_decodable_png(client: TestClient) -> None:
    person = client.post("/__control/immich/people", json={"name": "Pictured"}).json()

    response = client.get(f"/api/people/{person['id']}/thumbnail", headers=_IMMICH)

    chunks = _png_chunks(response.content)
    assert [kind for kind, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
    assert zlib.decompress(chunks[1][1])


def test_hidden_immich_people_are_listed_only_when_asked_for(
    client: TestClient,
) -> None:
    client.post("/__control/immich/people", json={"name": "Shown"})
    client.post("/__control/immich/people", json={"name": "Tucked", "isHidden": True})

    def names(query: str) -> set[str]:
        response = client.get(f"/api/people{query}", headers=_IMMICH)
        return {person["name"] for person in response.json()["people"]}

    assert names("") == {"Shown"}
    assert names("?withHidden=true") == {"Shown", "Tucked"}


def test_immich_calls_without_an_api_key_are_refused(client: TestClient) -> None:
    assert client.get("/api/people").status_code == 401
