"""A paged connections.list keeps one stable set of people across its pages."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import app as fake
import pytest
from fastapi.testclient import TestClient

_AUTH = {"Authorization": "Bearer fake-token"}
_LIST = "/v1/people/me/connections"


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(fake.app) as test_client:
        assert test_client.post("/__control/reset").status_code == 200
        yield test_client


def _seed(client: TestClient, count: int) -> list[str]:
    names = []
    for index in range(count):
        response = client.post(
            "/__control/google/people",
            json={"names": [{"givenName": f"Person{index}"}]},
        )
        assert response.status_code == 200
        names.append(response.json()["resourceName"])
    return names


def _list(client: TestClient, **params: Any) -> dict[str, Any]:
    response = client.get(_LIST, params=params, headers=_AUTH)
    assert response.status_code == 200
    return response.json()


def _resource_names(page: dict[str, Any]) -> list[str]:
    return [person["resourceName"] for person in page["connections"]]


def test_an_edit_between_pages_neither_repeats_nor_skips_anyone(
    client: TestClient,
) -> None:
    seeded = _seed(client, 3)

    first = _list(client, pageSize=2)
    client.patch(
        f"/__control/google/people/{seeded[0].removeprefix('people/')}",
        json={"names": [{"givenName": "Edited"}]},
    )
    second = _list(client, pageSize=2, pageToken=first["nextPageToken"])

    assert _resource_names(first) + _resource_names(second) == seeded


def test_the_sync_token_returns_changes_made_during_the_paged_list(
    client: TestClient,
) -> None:
    seeded = _seed(client, 3)

    first = _list(client, pageSize=2)
    client.patch(
        f"/__control/google/people/{seeded[0].removeprefix('people/')}",
        json={"names": [{"givenName": "Edited"}]},
    )
    second = _list(client, pageSize=2, pageToken=first["nextPageToken"])
    incremental = _list(client, syncToken=second["nextSyncToken"])

    assert _resource_names(incremental) == [seeded[0]]
    assert incremental["connections"][0]["names"] == [{"givenName": "Edited"}]
