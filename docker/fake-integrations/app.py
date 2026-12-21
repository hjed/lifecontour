"""Fake Google People API and Immich server for end-to-end tests.

Serves the subset of the People API the Google worker calls, and the Immich
people API the Immich worker calls, so E2E tests run the real workers against
servers whose state they can seed, read and break.
Behaviour that matters to sync correctness follows Google's documented rules:
etag preconditions, sync tokens that report deletions, the automatic
``myContacts`` membership, 409 on a duplicate group name, and the refusal to
add anyone to a deprecated system group.

Test-only routes live under ``/__control``.
"""

from __future__ import annotations

import itertools
import struct
import time
import uuid
import zlib
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

ALLOWED_SYSTEM_GROUPS = ("myContacts", "starred")
DEPRECATED_SYSTEM_GROUPS = ("friends", "family", "coworkers")
_SYSTEM_GROUP_LABELS = {
    "myContacts": "My Contacts",
    "starred": "Starred",
    "friends": "Friends",
    "family": "Family",
    "coworkers": "Coworkers",
}
_GROUP_PREFIX = "contactGroups/"
_PEOPLE_PREFIX = "people/"


class GoogleError(Exception):
    """An error answered in Google's JSON error shape."""

    def __init__(self, code: int, status: str, reason: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.reason = reason
        self.message = message


@dataclass
class StoredPerson:
    """A person as the fake holds it, with its position in the change log."""

    resource_name: str
    fields: dict[str, Any]
    etag: str
    change_seq: int
    deleted: bool = False

    def as_json(self) -> dict[str, Any]:
        person_id = self.resource_name.removeprefix(_PEOPLE_PREFIX)
        metadata: dict[str, Any] = {
            "sources": [{"type": "CONTACT", "id": person_id, "etag": self.etag}],
            "objectType": "PERSON",
        }
        if self.deleted:
            metadata["deleted"] = True
            return {
                "resourceName": self.resource_name,
                "etag": self.etag,
                "metadata": metadata,
            }
        return {
            **self.fields,
            "resourceName": self.resource_name,
            "etag": self.etag,
            "metadata": metadata,
        }


# Shared by every reset and started from the clock, so a sync token the worker
# kept from before a reset or a container restart still lists everything
# changed since, as Google's would.
_CHANGE_SEQUENCE = itertools.count(time.time_ns() // 1_000)


@dataclass
class Fault:
    """A failure to inject into the next matching call(s)."""

    operation: str
    mode: str
    remaining: int


@dataclass(frozen=True)
class ConnectionsListing:
    """One paged connections.list, fixed when its first page was served.

    Later pages read from this set and order, so a person edited mid-pull is
    neither repeated nor allowed to push another person off a page. The sync
    token marks the snapshot, so such an edit comes back on the next
    incremental list.
    """

    resource_names: tuple[str, ...]
    sync_token: int


@dataclass
class FakeImmich:
    """The fake Immich server's people, keyed by id."""

    people: dict[str, dict[str, Any]] = field(default_factory=dict)

    def person(self, person_id: str) -> dict[str, Any]:
        person = self.people.get(person_id)
        if person is None:
            raise HTTPException(
                status_code=404, detail="Not found or no person.read access"
            )
        return person

    def store_person(self, fields: dict[str, Any]) -> dict[str, Any]:
        person_id = str(uuid.uuid4())
        person = {
            "id": person_id,
            "name": "",
            "birthDate": None,
            "thumbnailPath": f"/upload/thumbs/{person_id}.jpeg",
            "isHidden": False,
            **fields,
        }
        self.people[person_id] = person
        return person


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    return (
        struct.pack(">I", len(body))
        + kind
        + body
        + struct.pack(">I", zlib.crc32(kind + body))
    )


# A 1x1 transparent PNG, served as every Immich person's thumbnail.
_THUMBNAIL = (
    b"\x89PNG\r\n\x1a\n"
    + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
    + _png_chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\x00"))
    + _png_chunk(b"IEND", b"")
)


@dataclass
class FakeGoogle:
    """All of the fake account's state."""

    people: dict[str, StoredPerson] = field(default_factory=dict)
    groups: dict[str, dict[str, Any]] = field(default_factory=dict)
    faults: list[Fault] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    listings: dict[str, ConnectionsListing] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for group_id, label in _SYSTEM_GROUP_LABELS.items():
            self.groups[_GROUP_PREFIX + group_id] = {
                "resourceName": _GROUP_PREFIX + group_id,
                "etag": _new_etag(),
                "name": group_id,
                "formattedName": label,
                "groupType": "SYSTEM_CONTACT_GROUP",
                "metadata": {},
            }

    def next_seq(self) -> int:
        return next(_CHANGE_SEQUENCE)

    def take_fault(self, operation: str) -> Fault | None:
        for fault in self.faults:
            if fault.operation == operation and fault.remaining > 0:
                fault.remaining -= 1
                return fault
        return None

    def remove_group_memberships(self, group_resource_name: str) -> None:
        for person in self.people.values():
            memberships = person.fields.get("memberships", [])
            kept = [
                m
                for m in memberships
                if m.get("contactGroupMembership", {}).get("contactGroupResourceName")
                != group_resource_name
            ]
            if len(kept) != len(memberships):
                person.fields["memberships"] = kept
                person.etag = _new_etag()
                person.change_seq = self.next_seq()

    def live_person(self, resource_name: str) -> StoredPerson:
        person = self.people.get(resource_name)
        if person is None or person.deleted:
            raise GoogleError(
                404, "NOT_FOUND", "notFound", "Requested entity was not found."
            )
        return person

    def store_person(
        self, fields: dict[str, Any], resource_name: str | None = None
    ) -> StoredPerson:
        self.check_memberships(fields.get("memberships", []))
        name = resource_name or f"{_PEOPLE_PREFIX}c{uuid.uuid4().int % 10**19}"
        memberships = _normalise_memberships(
            fields.get("memberships") or [_membership("myContacts")]
        )
        person = StoredPerson(
            resource_name=name,
            fields={**_person_fields(fields), "memberships": memberships},
            etag=_new_etag(),
            change_seq=self.next_seq(),
        )
        self.people[name] = person
        return person

    def check_memberships(self, memberships: list[dict[str, Any]]) -> None:
        for membership in memberships:
            group = membership.get("contactGroupMembership", {}).get(
                "contactGroupResourceName", ""
            )
            group_id = group.removeprefix(_GROUP_PREFIX)
            if group_id in DEPRECATED_SYSTEM_GROUPS:
                raise GoogleError(
                    400,
                    "INVALID_ARGUMENT",
                    "badRequest",
                    f'Cannot add contacts to deprecated system contact group resource name "{group}".',
                )
            if group not in self.groups:
                raise GoogleError(
                    400,
                    "INVALID_ARGUMENT",
                    "badRequest",
                    f"Contact group {group} not found.",
                )


def _normalise_memberships(
    memberships: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fill in the output-only ``contactGroupId`` Google returns for a group
    membership the client sent by resource name only."""
    return [
        _membership(
            m["contactGroupMembership"]["contactGroupResourceName"].removeprefix(
                _GROUP_PREFIX
            )
        )
        if "contactGroupMembership" in m
        else m
        for m in memberships
    ]


def _membership(group_id: str) -> dict[str, Any]:
    return {
        "contactGroupMembership": {
            "contactGroupId": group_id,
            "contactGroupResourceName": _GROUP_PREFIX + group_id,
        }
    }


def _person_fields(body: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in body.items()
        if key not in {"resourceName", "etag", "metadata"}
    }


def _new_etag() -> str:
    return "%" + uuid.uuid4().hex


state = FakeGoogle()
immich = FakeImmich()
app = FastAPI(title="fake-integrations")


@app.exception_handler(GoogleError)
async def _google_error(_: Request, error: GoogleError) -> JSONResponse:
    return JSONResponse(
        status_code=error.code,
        content={
            "error": {
                "code": error.code,
                "message": error.message,
                "status": error.status,
                "errors": [{"reason": error.reason, "message": error.message}],
            }
        },
    )


def _require_bearer(request: Request) -> None:
    if not request.headers.get("authorization", "").lower().startswith("bearer "):
        raise GoogleError(
            401, "UNAUTHENTICATED", "authError", "Request is missing a bearer token."
        )


def _record(request: Request, operation: str, **details: Any) -> None:
    state.calls.append({"operation": operation, "path": request.url.path, **details})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/people/me/connections")
async def list_connections(
    request: Request,
    pageSize: int = 100,
    pageToken: str | None = None,
    syncToken: str | None = None,
) -> dict[str, Any]:
    _require_bearer(request)
    _record(request, "connections.list", sync_token=syncToken)
    listing_id, start = _parse_page_token(pageToken)
    listing = state.listings[listing_id] if listing_id else _new_listing(syncToken)
    if not listing_id:
        listing_id = uuid.uuid4().hex
        state.listings[listing_id] = listing
    page = listing.resource_names[start : start + pageSize]
    body: dict[str, Any] = {
        "connections": [state.people[name].as_json() for name in page],
        "totalItems": len(listing.resource_names),
    }
    if start + pageSize < len(listing.resource_names):
        body["nextPageToken"] = f"{listing_id}:{start + pageSize}"
    else:
        body["nextSyncToken"] = str(listing.sync_token)
    return body


def _parse_page_token(page_token: str | None) -> tuple[str | None, int]:
    if not page_token:
        return None, 0
    listing_id, offset = page_token.split(":")
    return listing_id, int(offset)


def _new_listing(sync_token: str | None) -> ConnectionsListing:
    since = int(sync_token) if sync_token else 0
    changed = sorted(
        (
            p
            for p in state.people.values()
            if p.change_seq > since and (since or not p.deleted)
        ),
        key=lambda p: p.change_seq,
    )
    return ConnectionsListing(
        resource_names=tuple(p.resource_name for p in changed),
        sync_token=max((p.change_seq for p in state.people.values()), default=since),
    )


class _FaultWindow:
    """Applies an armed fault for one call: before or after it stores."""

    def __init__(self, operation: str) -> None:
        self._operation = operation
        self._fault = state.take_fault(operation)

    def before_store(self) -> None:
        self._raise_if("fail_before_store")

    def after_store(self) -> None:
        self._raise_if("fail_after_store")

    def _raise_if(self, mode: str) -> None:
        if self._fault is not None and self._fault.mode == mode:
            raise GoogleError(
                503,
                "UNAVAILABLE",
                "backendError",
                f"Injected {mode} failure for {self._operation}.",
            )


@app.post("/v1/people:createContact")
async def create_contact(request: Request) -> dict[str, Any]:
    _require_bearer(request)
    body = await request.json()
    _record(request, "people.createContact", body=body)
    faults = _FaultWindow("people.createContact")
    faults.before_store()
    person = state.store_person(body)
    faults.after_store()
    return person.as_json()


@app.get("/v1/people:batchGet")
async def batch_get_people(request: Request) -> dict[str, Any]:
    _require_bearer(request)
    _record(request, "people.getBatchGet")
    responses = []
    for name in request.query_params.getlist("resourceNames"):
        person = state.people.get(name)
        found = (
            {"httpStatusCode": 404}
            if person is None or person.deleted
            else {"httpStatusCode": 200, "person": person.as_json()}
        )
        responses.append({"requestedResourceName": name, **found})
    return {"responses": responses}


@app.get("/v1/people/{person_id}")
async def get_person(request: Request, person_id: str) -> dict[str, Any]:
    _require_bearer(request)
    _record(request, "people.get")
    return state.live_person(_PEOPLE_PREFIX + person_id).as_json()


@app.patch("/v1/people/{person_action}")
async def update_contact(
    request: Request, person_action: str, updatePersonFields: str
) -> dict[str, Any]:
    _require_bearer(request)
    person_id, _, action = person_action.partition(":")
    if action != "updateContact":
        raise HTTPException(status_code=404)
    body = await request.json()
    _record(request, "people.updateContact", body=body)
    person = state.live_person(_PEOPLE_PREFIX + person_id)
    if body.get("etag") != person.etag:
        raise GoogleError(
            400,
            "FAILED_PRECONDITION",
            "failedPrecondition",
            "Request person.etag is different than the current person.etag. Clear local cache and get the latest person.",
        )
    fields = [name.strip() for name in updatePersonFields.split(",") if name.strip()]
    if "memberships" in fields:
        state.check_memberships(body.get("memberships", []))
    faults = _FaultWindow("people.updateContact")
    faults.before_store()
    for name in fields:
        if name == "memberships":
            person.fields[name] = _normalise_memberships(body.get(name, []))
        elif name in body:
            person.fields[name] = body[name]
        else:
            person.fields.pop(name, None)
    person.etag = _new_etag()
    person.change_seq = state.next_seq()
    faults.after_store()
    return person.as_json()


@app.delete("/v1/people/{person_action}")
async def delete_contact(request: Request, person_action: str) -> dict[str, Any]:
    _require_bearer(request)
    person_id, _, action = person_action.partition(":")
    if action != "deleteContact":
        raise HTTPException(status_code=404)
    _record(request, "people.deleteContact")
    person = state.live_person(_PEOPLE_PREFIX + person_id)
    faults = _FaultWindow("people.deleteContact")
    faults.before_store()
    person.deleted = True
    person.change_seq = state.next_seq()
    faults.after_store()
    return {}


@app.get("/v1/contactGroups")
async def list_contact_groups(request: Request) -> dict[str, Any]:
    _require_bearer(request)
    _record(request, "contactGroups.list")
    return {
        "contactGroups": list(state.groups.values()),
        "totalItems": len(state.groups),
    }


@app.get("/v1/contactGroups/{group_id}")
async def get_contact_group(request: Request, group_id: str) -> dict[str, Any]:
    _require_bearer(request)
    _record(request, "contactGroups.get")
    return _existing_group(group_id)


def _existing_group(group_id: str) -> dict[str, Any]:
    group = state.groups.get(_GROUP_PREFIX + group_id)
    if group is None:
        raise GoogleError(
            404, "NOT_FOUND", "notFound", "Requested entity was not found."
        )
    return group


def _ensure_group_name_free(name: str) -> None:
    if any(
        g["groupType"] == "USER_CONTACT_GROUP" and g["name"] == name
        for g in state.groups.values()
    ):
        raise GoogleError(
            409, "ALREADY_EXISTS", "duplicate", "Contact group name already exists."
        )


@app.post("/v1/contactGroups")
async def create_contact_group(request: Request) -> dict[str, Any]:
    _require_bearer(request)
    name = (await request.json())["contactGroup"]["name"]
    _record(request, "contactGroups.create", name=name)
    _ensure_group_name_free(name)
    resource_name = f"{_GROUP_PREFIX}{uuid.uuid4().hex[:16]}"
    group = {
        "resourceName": resource_name,
        "etag": _new_etag(),
        "name": name,
        "formattedName": name,
        "groupType": "USER_CONTACT_GROUP",
        "metadata": {},
    }
    state.groups[resource_name] = group
    return group


@app.put("/v1/contactGroups/{group_id}")
async def update_contact_group(request: Request, group_id: str) -> dict[str, Any]:
    _require_bearer(request)
    name = (await request.json())["contactGroup"]["name"]
    _record(request, "contactGroups.update", name=name)
    group = _existing_group(group_id)
    if name != group["name"]:
        _ensure_group_name_free(name)
    group.update(name=name, formattedName=name, etag=_new_etag())
    return group


@app.delete("/v1/contactGroups/{group_id}")
async def delete_contact_group(request: Request, group_id: str) -> dict[str, Any]:
    _require_bearer(request)
    _record(request, "contactGroups.delete")
    resource_name = _existing_group(group_id)["resourceName"]
    del state.groups[resource_name]
    state.remove_group_memberships(resource_name)
    return {}


# --- Immich -----------------------------------------------------------------


_IMMICH_AUTH_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"description": "No x-api-key header"}
}


def _require_api_key(request: Request) -> None:
    if not request.headers.get("x-api-key"):
        raise HTTPException(status_code=401, detail="Authentication required")


@app.get("/api/server/about", responses=_IMMICH_AUTH_RESPONSES)
async def immich_server_about(request: Request) -> dict[str, Any]:
    _require_api_key(request)
    return {"version": "v1.135.0", "licensed": False}


@app.get("/api/people", responses=_IMMICH_AUTH_RESPONSES)
async def immich_list_people(
    request: Request,
    page: int = 1,
    size: int = 500,
    with_hidden: Annotated[bool, Query(alias="withHidden")] = False,
) -> dict[str, Any]:
    _require_api_key(request)
    people = [p for p in immich.people.values() if with_hidden or not p["isHidden"]]
    start = (page - 1) * size
    return {
        "people": people[start : start + size],
        "total": len(people),
        "hidden": sum(1 for p in immich.people.values() if p["isHidden"]),
        "hasNextPage": start + size < len(people),
    }


@app.get("/api/people/{person_id}", responses=_IMMICH_AUTH_RESPONSES)
async def immich_get_person(request: Request, person_id: str) -> dict[str, Any]:
    _require_api_key(request)
    return immich.person(person_id)


@app.put("/api/people/{person_id}", responses=_IMMICH_AUTH_RESPONSES)
async def immich_update_person(request: Request, person_id: str) -> dict[str, Any]:
    _require_api_key(request)
    body = await request.json()
    _record(request, "immich.people.update", body=body)
    person = immich.person(person_id)
    person.update(body)
    return person


@app.get("/api/people/{person_id}/thumbnail", responses=_IMMICH_AUTH_RESPONSES)
async def immich_person_thumbnail(request: Request, person_id: str) -> Response:
    _require_api_key(request)
    immich.person(person_id)
    return Response(content=_THUMBNAIL, media_type="image/png")


# --- Test control -----------------------------------------------------------


@app.post("/__control/reset")
async def reset() -> dict[str, str]:
    global immich, state
    state = FakeGoogle()
    immich = FakeImmich()
    return {"status": "reset"}


@app.get("/__control/google/people")
async def control_list_people() -> list[dict[str, Any]]:
    return [p.as_json() for p in state.people.values()]


@app.post("/__control/google/people")
async def control_seed_person(request: Request) -> dict[str, Any]:
    return state.store_person(await request.json()).as_json()


@app.patch("/__control/google/people/{person_id}")
async def control_edit_person(request: Request, person_id: str) -> dict[str, Any]:
    person = state.live_person(_PEOPLE_PREFIX + person_id)
    person.fields.update(_person_fields(await request.json()))
    person.etag = _new_etag()
    person.change_seq = state.next_seq()
    return person.as_json()


@app.post("/__control/google/people/{person_id}/restore")
async def control_restore_person(person_id: str) -> dict[str, Any]:
    person = state.people.get(_PEOPLE_PREFIX + person_id)
    if person is None:
        raise HTTPException(status_code=404)
    person.deleted = False
    person.etag = _new_etag()
    person.change_seq = state.next_seq()
    return person.as_json()


@app.get("/__control/google/groups")
async def control_list_groups() -> list[dict[str, Any]]:
    return list(state.groups.values())


@app.get("/__control/immich/people")
async def control_list_immich_people() -> list[dict[str, Any]]:
    return list(immich.people.values())


@app.post("/__control/immich/people")
async def control_seed_immich_person(request: Request) -> dict[str, Any]:
    return immich.store_person(await request.json())


@app.patch("/__control/immich/people/{person_id}")
async def control_edit_immich_person(
    request: Request, person_id: str
) -> dict[str, Any]:
    person = immich.person(person_id)
    person.update(await request.json())
    return person


@app.delete("/__control/immich/people/{person_id}")
async def control_delete_immich_person(person_id: str) -> dict[str, str]:
    immich.person(person_id)
    del immich.people[person_id]
    return {"status": "deleted"}


@app.post("/__control/faults")
async def control_add_fault(request: Request) -> dict[str, str]:
    body = await request.json()
    state.faults.append(
        Fault(
            operation=body["operation"],
            mode=body["mode"],
            remaining=body.get("count", 1),
        )
    )
    return {"status": "armed"}


@app.get("/__control/calls")
async def control_calls() -> list[dict[str, Any]]:
    return state.calls
