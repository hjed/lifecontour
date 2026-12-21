"""The fake People API follows the Google rules the worker's sync depends on."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import app as fake
import pytest
from fastapi.testclient import TestClient

_AUTH = {"Authorization": "Bearer fake-token"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(fake.app) as test_client:
        assert test_client.post("/__control/reset").status_code == 200
        yield test_client


def _create_person(client: TestClient, body: dict[str, Any]) -> Any:
    return client.post("/v1/people:createContact", json=body, headers=_AUTH)


def _create_group(client: TestClient, name: str) -> dict[str, Any]:
    response = client.post(
        "/v1/contactGroups", json={"contactGroup": {"name": name}}, headers=_AUTH
    )
    assert response.status_code == 200
    return response.json()


def _group_id(group: dict[str, Any]) -> str:
    return group["resourceName"].removeprefix("contactGroups/")


def _operations(client: TestClient) -> list[str]:
    return [call["operation"] for call in client.get("/__control/calls").json()]


def test_a_membership_sent_by_resource_name_reads_back_with_its_group_id(
    client: TestClient,
) -> None:
    created = _create_person(
        client,
        {
            "names": [{"givenName": "Starred"}],
            "memberships": [
                {
                    "contactGroupMembership": {
                        "contactGroupResourceName": "contactGroups/starred"
                    }
                }
            ],
        },
    ).json()

    assert created["memberships"] == [
        {
            "contactGroupMembership": {
                "contactGroupId": "starred",
                "contactGroupResourceName": "contactGroups/starred",
            }
        }
    ]


def test_renaming_a_group_to_another_groups_name_is_a_conflict(
    client: TestClient,
) -> None:
    _create_group(client, "Climbing")
    hiking = _create_group(client, "Hiking")

    response = client.put(
        f"/v1/contactGroups/{_group_id(hiking)}",
        json={"contactGroup": {"name": "Climbing"}},
        headers=_AUTH,
    )

    assert response.status_code == 409


def test_deleting_a_group_removes_its_memberships_as_a_change(
    client: TestClient,
) -> None:
    group = _create_group(client, "Climbing")
    person = _create_person(
        client,
        {
            "names": [{"givenName": "Member"}],
            "memberships": [
                {
                    "contactGroupMembership": {
                        "contactGroupResourceName": group["resourceName"]
                    }
                }
            ],
        },
    ).json()
    token = client.get("/v1/people/me/connections", headers=_AUTH).json()[
        "nextSyncToken"
    ]

    client.delete(f"/v1/contactGroups/{_group_id(group)}", headers=_AUTH)
    changed = client.get(
        "/v1/people/me/connections", params={"syncToken": token}, headers=_AUTH
    ).json()["connections"]

    assert [p["resourceName"] for p in changed] == [person["resourceName"]]
    assert changed[0]["memberships"] == []


@pytest.mark.parametrize(
    ("mode", "stored"), [("fail_before_store", False), ("fail_after_store", True)]
)
def test_an_armed_update_fault_fails_the_call_before_or_after_storing(
    client: TestClient, mode: str, stored: bool
) -> None:
    person = _create_person(client, {"names": [{"givenName": "Before"}]}).json()
    client.post(
        "/__control/faults", json={"operation": "people.updateContact", "mode": mode}
    )

    response = client.patch(
        f"/v1/{person['resourceName']}:updateContact",
        params={"updatePersonFields": "names"},
        json={"etag": person["etag"], "names": [{"givenName": "After"}]},
        headers=_AUTH,
    )

    assert response.status_code == 503
    current = client.get(f"/v1/{person['resourceName']}", headers=_AUTH).json()
    assert (current["names"] == [{"givenName": "After"}]) is stored


@pytest.mark.parametrize(
    ("mode", "deleted"), [("fail_before_store", False), ("fail_after_store", True)]
)
def test_an_armed_delete_fault_fails_the_call_before_or_after_storing(
    client: TestClient, mode: str, deleted: bool
) -> None:
    person = _create_person(client, {"names": [{"givenName": "Doomed"}]}).json()
    client.post(
        "/__control/faults", json={"operation": "people.deleteContact", "mode": mode}
    )

    response = client.delete(
        f"/v1/{person['resourceName']}:deleteContact", headers=_AUTH
    )

    assert response.status_code == 503
    lookup = client.get(f"/v1/{person['resourceName']}", headers=_AUTH)
    assert (lookup.status_code == 404) is deleted


def test_a_batch_get_returns_client_data_and_marks_missing_people(
    client: TestClient,
) -> None:
    marker = [{"key": "k", "value": "v"}]
    created = client.post(
        "/v1/people:createContact", headers=_AUTH, json={"clientData": marker}
    ).json()

    found, missing = client.get(
        "/v1/people:batchGet",
        headers=_AUTH,
        params={
            "resourceNames": [created["resourceName"], "people/none"],
            "personFields": "clientData",
        },
    ).json()["responses"]

    assert found["person"]["clientData"] == marker
    assert missing == {"requestedResourceName": "people/none", "httpStatusCode": 404}


def test_every_group_call_is_recorded(client: TestClient) -> None:
    group = _create_group(client, "Climbing")
    group_id = _group_id(group)

    client.get("/v1/contactGroups", headers=_AUTH)
    client.get(f"/v1/contactGroups/{group_id}", headers=_AUTH)
    client.put(
        f"/v1/contactGroups/{group_id}",
        json={"contactGroup": {"name": "Bouldering"}},
        headers=_AUTH,
    )
    client.delete(f"/v1/contactGroups/{group_id}", headers=_AUTH)

    assert _operations(client) == [
        "contactGroups.create",
        "contactGroups.list",
        "contactGroups.get",
        "contactGroups.update",
        "contactGroups.delete",
    ]
