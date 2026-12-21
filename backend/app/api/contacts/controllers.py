"""
Contact API controllers.

Handles contact-related HTTP endpoints following JSON API specification.
Controllers act as adapters between HTTP and domain services.
"""

from typing import Annotated

import structlog
from core_shared.models.contacts.entities import Contact
from core_shared.models.contacts.exceptions import ContactValidationError
from core_shared.models.contacts.value_objects import Provenance
from core_shared.models.journals import Journal
from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.common.etag import (
    get_if_match,
    precondition_failed_responses,
    set_etag,
)
from app.api.common.schemas import (
    ExternalLinkAttributes,
    ExternalLinkResource,
    ExternalLinksResponse,
    PaginationParams,
    create_pagination_links,
    create_pagination_meta,
    get_request_base_url,
)
from app.api.contacts.converters import (
    ContactConverter,
    ContactHistoryConverter,
    ContactRequestConverter,
    TagConverter,
)
from app.api.contacts.schemas import (
    AddressFieldUpdateRequest,
    ContactAddressCreateRequest,
    ContactAddressResource,
    ContactCreateRequest,
    ContactFieldAttributes,
    ContactFieldResource,
    ContactFieldResponse,
    ContactHistoryListResponse,
    ContactListResponse,
    ContactMethodCreateRequest,
    ContactMethodResource,
    ContactResponse,
    ContactSummaryUpdateRequest,
    ContactUpdateRequest,
    FieldUpdateRequest,
    ImportantDateCreateRequest,
    ImportantDateUpdateRequest,
    MergeContactRequest,
    MethodFieldUpdateRequest,
    NoteFieldUpdateRequest,
    TagAssignmentRequest,
    TagListResponse,
)
from app.api.journals.controllers import _build_journal_list_resources
from app.api.journals.schemas import JournalListResponse
from app.core.contacts.models.exceptions import (
    ContactNotFoundError,
)
from app.core.contacts.services import (
    ContactService,
    ContactSummaryService,
    ContactSummaryUpdate,
)
from app.core.contacts.services.contact_history_service import ContactHistoryService
from app.core.contacts.services.contact_merge_service import ContactMergeService
from app.core.integrations.external_link_helpers import build_contact_external_links
from app.core.integrations.immich.avatar_proxy_service import AvatarProxyService
from app.core.journal.models.repositories import (
    JournalContactRelationshipRepository,
)
from app.core.journal.services.journal_enrichment_service import (
    JournalEnrichmentService,
)
from app.core.journal.services.journal_service import JournalService
from app.infrastructure.auth.immich_token_service import ImmichTokenService
from app.infrastructure.auth.models import SessionUser

logger = structlog.get_logger()

# Constants for error messages
CONTACT_NOT_FOUND_ERROR = "Contact not found"
FIELD_VALUE_REQUIRED_ERROR = "Field value is required"

# Constants for pagination query descriptions
PAGE_NUMBER_DESCRIPTION = "Page number"
ITEMS_PER_PAGE_DESCRIPTION = "Items per page"

router = APIRouter(
    prefix="/contacts",
    tags=["contacts"],
)


@router.get("")
@inject
async def list_contacts(
    request: Request,
    contact_service: FromDishka[ContactService],
    user: FromDishka[SessionUser],
    page: Annotated[int, Query(description=PAGE_NUMBER_DESCRIPTION, ge=1)] = 1,
    limit: Annotated[
        int, Query(description=ITEMS_PER_PAGE_DESCRIPTION, ge=1, le=100)
    ] = 20,
    favourite: Annotated[
        bool | None, Query(description="Filter by favourite status")
    ] = None,
    tag_ids: Annotated[list[int] | None, Query(description="Filter by tag IDs")] = None,
) -> ContactListResponse:
    """
    List contacts with pagination.

    Returns a paginated list of contacts following JSON API specification.
    """
    pagination = PaginationParams(page=page, limit=limit)
    base_url = get_request_base_url(request)

    contacts = await contact_service.get_contacts_paginated(
        offset=pagination.offset,
        limit=pagination.limit,
        is_favourite=favourite,
        tag_ids=tag_ids,
        user_id=user.id,
    )

    total_count = await contact_service.get_contacts_count(
        is_favourite=favourite,
        tag_ids=tag_ids,
        user_id=user.id,
    )

    additional_params: dict[str, str | list[str]] = {}
    if favourite is not None:
        additional_params["favourite"] = str(favourite).lower()
    if tag_ids:
        additional_params["tag_ids"] = [str(tag_id) for tag_id in tag_ids]

    contact_resources = [
        ContactConverter.to_resource(contact, base_url) for contact in contacts
    ]

    meta = create_pagination_meta(total_count, page, limit)
    links = create_pagination_links(
        f"{base_url}/api/contacts",
        page,
        limit,
        total_count,
        additional_params=additional_params or None,
    )

    return ContactListResponse(
        data=contact_resources,
        meta=meta,
        links=links,
    )


@router.get("/{contact_id}/external-links")
@inject
async def get_contact_external_links(
    contact_id: int,
    contact_service: FromDishka[ContactService],
    immich_token_service: FromDishka[ImmichTokenService],
    user: FromDishka[SessionUser],
) -> ExternalLinksResponse:
    """
    Get external system links for a contact.

    Returns links to external systems (Google Contacts, Strava, Immich) that
    are associated with this contact, read from the canonical ``sync_metadata``
    link store.
    """
    contact = await contact_service.get_contact_by_id(contact_id, user_id=user.id)
    if not contact:
        raise ContactNotFoundError(contact_id)

    # Fetch external links for this contact from the canonical link store.
    external_references = await contact_service.get_external_references(
        contact_id, user_id=user.id
    )

    immich_server_url = await immich_token_service.get_server_url(user.id)

    links = build_contact_external_links(
        external_references=external_references,
        immich_server_url=immich_server_url,
    )

    return ExternalLinksResponse(
        data=[
            ExternalLinkResource(
                id=f"{link.source}-{link.unique_key}",
                attributes=ExternalLinkAttributes(
                    source=link.source,
                    url=link.url,
                    external_id=link.external_id,
                ),
            )
            for link in links
        ]
    )


@router.get("/{contact_id}/avatar")
@inject
async def get_contact_avatar(
    contact_id: int,
    avatar_service: FromDishka[AvatarProxyService],
    user: FromDishka[SessionUser],
) -> Response:
    """
    Proxy a contact's Immich person thumbnail.

    Fetches the thumbnail from the Immich server using stored credentials
    and streams it back to the client. Returns 404 if the contact has no
    linked Immich person or the thumbnail cannot be fetched.
    """
    from app.core.integrations.immich.avatar_proxy_service import AvatarNotFoundError

    try:
        image_bytes, content_type = await avatar_service.get_avatar_bytes(
            contact_id=contact_id,
            user_id=user.id,
        )
        return Response(
            content=image_bytes,
            media_type=content_type,
            headers={
                "Cache-Control": "private, max-age=3600",
            },
        )
    except AvatarNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Avatar not available for this contact",
        ) from None


@router.get("/{contact_id}")
@inject
async def get_contact(
    contact_id: int,
    request: Request,
    response: Response,
    contact_service: FromDishka[ContactService],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Get a single contact by ID.

    Returns a single contact resource following JSON API specification.
    """
    base_url = get_request_base_url(request)

    contact = await contact_service.get_contact_by_id(contact_id, user_id=user.id)
    if not contact:
        raise ContactNotFoundError(contact_id)

    set_etag(response, "contacts", contact_id, contact.updated_at)
    contact_resource = ContactConverter.to_resource(contact, base_url)

    return ContactResponse(data=contact_resource)


@router.post("/{contact_id}/merge", status_code=status.HTTP_200_OK)
@inject
async def merge_contact(
    contact_id: int,
    request: Request,
    merge_request: MergeContactRequest,
    contact_merge_service: FromDishka[ContactMergeService],
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Merge another contact into this one (ITER13-001 Phase 3).

    The path ``contact_id`` is the surviving contact; ``source_contact_id`` in the
    body is absorbed and deleted. The survivor keeps its identity and gains the
    source's deduplicated aggregate. Conflicts resolve survivor-wins / prefer
    non-empty by default, with the name kept whole; optional per-field
    ``overrides`` (ITER13-002) let the caller keep the survivor value, take the
    source value, or supply a custom one.
    The merge is a single unit of work owned by the service, so this controller
    opens no transaction.
    """
    source_id = merge_request.data.attributes.source_contact_id

    overrides_dict = None
    if merge_request.data.attributes.overrides:
        overrides_dict = merge_request.data.attributes.overrides.model_dump(
            exclude_none=True
        )

    await contact_merge_service.merge_contacts(
        contact_id,
        source_id,
        transaction=connection,
        changed_by="ui",
        source=Provenance.UI,
        overrides=overrides_dict,
        user_id=user.id,
    )

    # Re-fetch the enriched survivor so the response carries the full, merged
    # aggregate (mirrors how get_contact builds its response).
    merged = await contact_service.get_contact_by_id(contact_id, user_id=user.id)
    if not merged:
        raise ContactNotFoundError(contact_id)

    base_url = get_request_base_url(request)
    contact_resource = ContactConverter.to_resource(merged, base_url)
    return ContactResponse(data=contact_resource)


@router.post("", status_code=status.HTTP_201_CREATED)
@inject
async def create_contact(
    request: Request,
    contact_request: ContactCreateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Create a new contact, owned by the signed-in user.

    Creates a new contact with the provided data and returns the created resource.
    """
    base_url = get_request_base_url(request)

    contact = ContactRequestConverter.from_create_request(contact_request.data, user.id)

    created_contact = await contact_service.create_contact(
        contact, connection, changed_by="ui", source=Provenance.UI
    )

    contact_resource = ContactConverter.to_resource(created_contact, base_url)

    return ContactResponse(data=contact_resource)


@router.put("/{contact_id}", responses=precondition_failed_responses("contact"))
@inject
async def update_contact(
    contact_id: int,
    request: Request,
    response: Response,
    contact_request: ContactUpdateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Update an existing contact.

    Updates the contact with the provided data and returns the updated resource.
    """
    base_url = get_request_base_url(request)

    # The request is merged with the contact as the service reads it under the
    # row lock - the fields it leaves out keep their stored values, so they
    # must come from that read, not from one made here, which a concurrent
    # write (a favourite toggle, a photo sync) could already have overtaken.
    async def _apply_request(stored: Contact) -> Contact:
        return ContactRequestConverter.from_update_request(contact_request.data, stored)

    # The precondition is handed to the service untouched: it is checked inside
    # the write's unit of work, under the row lock, so a comparison made here
    # would be one the write could not honour.
    saved_contact = await contact_service.modify_contact(
        contact_id,
        _apply_request,
        connection,
        changed_by="ui",
        source=Provenance.UI,
        expected_etags=get_if_match(request),
        user_id=user.id,
    )
    # The mutation always returns a contact, so the service always writes.
    assert saved_contact is not None
    set_etag(response, "contacts", contact_id, saved_contact.updated_at)

    contact_resource = ContactConverter.to_resource(saved_contact, base_url)

    return ContactResponse(data=contact_resource)


@router.delete("/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
@inject
async def delete_contact(
    contact_id: int,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """
    Delete a contact.

    Deletes the contact and all associated data. The service commits the
    deletion as an explicit unit of work (before the response is sent).
    """
    await contact_service.delete_contact(
        contact_id, connection, changed_by="ui", source=Provenance.UI, user_id=user.id
    )


@router.delete("/test/cleanup", status_code=status.HTTP_204_NO_CONTENT)
@inject
async def test_cleanup_contacts(
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """
    Test-only endpoint: Bulk delete all contacts for test cleanup.

    This endpoint is designed for test environments to efficiently clean up
    test data without transaction conflicts. It deletes all contacts in a
    single transaction with minimal event publishing overhead.

    WARNING: This will delete ALL contacts for the authenticated user.
    Only use in test environments.
    """
    await contact_service.bulk_delete_all_contacts(connection, user_id=user.id)


@router.post(
    "/{contact_id}/tags",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=precondition_failed_responses("contact"),
)
@inject
async def assign_tag_to_contact(
    contact_id: int,
    request: Request,
    response: Response,
    tag_request: TagAssignmentRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """
    Assign a tag to a contact.

    Creates a relationship between the contact and the specified tag.
    """
    tag_id = int(tag_request.data.id)

    existing_contact = await contact_service.get_contact_by_id(
        contact_id, user_id=user.id
    )
    if not existing_contact:
        raise ContactNotFoundError(contact_id)

    written = await contact_service.assign_tag_to_contact(
        contact_id,
        tag_id,
        connection,
        changed_by="ui",
        source=Provenance.UI,
        expected_etags=get_if_match(request),
        user_id=user.id,
    )
    set_etag(response, "contacts", contact_id, written.updated_at)


@router.delete(
    "/{contact_id}/tags/{tag_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=precondition_failed_responses("contact"),
)
@inject
async def remove_tag_from_contact(
    contact_id: int,
    request: Request,
    response: Response,
    tag_id: int,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """
    Remove a tag from a contact.

    Removes the relationship between the contact and the specified tag.
    """
    existing_contact = await contact_service.get_contact_by_id(
        contact_id, user_id=user.id
    )
    if not existing_contact:
        raise ContactNotFoundError(contact_id)

    written = await contact_service.remove_tag_from_contact(
        contact_id,
        tag_id,
        connection,
        changed_by="ui",
        source=Provenance.UI,
        expected_etags=get_if_match(request),
        user_id=user.id,
    )
    set_etag(response, "contacts", contact_id, written.updated_at)


@router.get("/{contact_id}/tags")
@inject
async def get_contact_tags(
    contact_id: int,
    request: Request,
    contact_service: FromDishka[ContactService],
    user: FromDishka[SessionUser],
) -> TagListResponse:
    """
    Get all tags assigned to a contact.

    Returns a list of tag resources assigned to the specified contact.
    """
    base_url = get_request_base_url(request)

    existing_contact = await contact_service.get_contact_by_id(
        contact_id, user_id=user.id
    )
    if not existing_contact:
        raise ContactNotFoundError(contact_id)

    tags = existing_contact.tags or []

    tag_resources = [TagConverter.to_resource(tag, base_url) for tag in tags]

    return TagListResponse(data=tag_resources)


@router.post(
    "/{contact_id}/favourite", responses=precondition_failed_responses("contact")
)
@inject
async def toggle_contact_favourite(
    contact_id: int,
    request: Request,
    response: Response,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Toggle the favourite status of a contact.

    Toggles the is_favourite field of the specified contact.
    Returns the updated contact with the new favourite status.
    """
    base_url = get_request_base_url(request)

    try:
        updated_contact = await contact_service.toggle_contact_favourite(
            contact_id,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )
        set_etag(response, "contacts", contact_id, updated_contact.updated_at)

        return ContactResponse(
            data=ContactConverter.to_resource(updated_contact, base_url)
        )
    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise


@router.patch(
    "/{contact_id}/fields/{field_name}",
    responses=precondition_failed_responses("contact"),
)
@inject
async def update_contact_field(
    contact_id: int,
    request: Request,
    response: Response,
    field_name: str,
    field_request: FieldUpdateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactFieldResponse:
    """
    Update a single contact field.

    Updates only the specified field of a contact and returns the field update details.
    This endpoint is optimized for inline editing functionality where only one field
    is changed at a time.

    Supported fields: first_name, last_name, middle_name, nick_name, is_favourite
    """
    # Extract the field value from the request
    field_value = field_request.data.attributes.get("value")
    if field_value is None:
        raise ContactValidationError("value", FIELD_VALUE_REQUIRED_ERROR)

    try:
        written = await contact_service.update_contact_field(
            contact_id,
            field_name,
            field_value,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )
        old_value, new_value = written.value
        set_etag(response, "contacts", contact_id, written.updated_at)

        # Create response
        field_resource = ContactFieldResource(
            id=f"{contact_id}:{field_name}",
            attributes=ContactFieldAttributes(
                field_name=field_name,
                field_type="basic",
                old_value=old_value,
                new_value=new_value,
                updated_at=written.updated_at,
            ),
        )

        return ContactFieldResponse(data=field_resource)

    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise


@router.patch(
    "/{contact_id}/methods/{method_id}/fields/{field_name}",
    responses=precondition_failed_responses("contact"),
)
@inject
async def update_contact_method_field(
    contact_id: int,
    request: Request,
    response: Response,
    method_id: int,
    field_name: str,
    field_request: MethodFieldUpdateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactFieldResponse:
    """
    Update a single contact method field.

    Updates only the specified field of a contact method (email/phone).
    Supported fields: value, label, is_primary
    """
    # Extract the field value from the request
    field_value = field_request.data.attributes.get("value")
    if field_value is None:
        raise ContactValidationError("value", FIELD_VALUE_REQUIRED_ERROR)

    try:
        written = await contact_service.update_contact_method_field(
            contact_id,
            method_id,
            field_name,
            field_value,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )
        old_value, new_value = written.value
        set_etag(response, "contacts", contact_id, written.updated_at)

        # Create response
        field_resource = ContactFieldResource(
            id=f"{contact_id}:method:{method_id}:{field_name}",
            attributes=ContactFieldAttributes(
                field_name=field_name,
                field_type="method",
                entity_id=method_id,
                old_value=old_value,
                new_value=new_value,
                updated_at=written.updated_at,
            ),
        )

        return ContactFieldResponse(data=field_resource)

    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise


@router.patch(
    "/{contact_id}/addresses/{address_id}/fields/{field_name}",
    responses=precondition_failed_responses("contact"),
)
@inject
async def update_contact_address_field(
    contact_id: int,
    request: Request,
    response: Response,
    address_id: int,
    field_name: str,
    field_request: AddressFieldUpdateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactFieldResponse:
    """
    Update a single contact address field.

    Updates only the specified field of a contact address.
    Supported fields: label, street_line_1, street_line_2, locality, region, postal_code, country_code, is_primary
    """
    # Extract the field value from the request
    field_value = field_request.data.attributes.get("value")
    if field_value is None:
        raise ContactValidationError("value", FIELD_VALUE_REQUIRED_ERROR)

    try:
        written = await contact_service.update_contact_address_field(
            contact_id,
            address_id,
            field_name,
            field_value,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )
        old_value, new_value = written.value
        set_etag(response, "contacts", contact_id, written.updated_at)

        # Create response
        field_resource = ContactFieldResource(
            id=f"{contact_id}:address:{address_id}:{field_name}",
            attributes=ContactFieldAttributes(
                field_name=field_name,
                field_type="address",
                entity_id=address_id,
                old_value=old_value,
                new_value=new_value,
                updated_at=written.updated_at,
            ),
        )

        return ContactFieldResponse(data=field_resource)

    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise


@router.patch(
    "/{contact_id}/notes/{note_id}/fields/{field_name}",
    responses=precondition_failed_responses("contact"),
)
@inject
async def update_contact_note_field(
    contact_id: int,
    request: Request,
    response: Response,
    note_id: int,
    field_name: str,
    field_request: NoteFieldUpdateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactFieldResponse:
    """
    Update a single contact note field.

    Updates only the specified field of a contact note.
    Supported fields: content
    """
    # Extract the field value from the request
    field_value = field_request.data.attributes.get("value")
    if field_value is None:
        raise ContactValidationError("value", FIELD_VALUE_REQUIRED_ERROR)

    try:
        written = await contact_service.update_contact_note_field(
            contact_id,
            note_id,
            field_name,
            field_value,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )
        old_value, new_value = written.value
        set_etag(response, "contacts", contact_id, written.updated_at)

        # Create response
        field_resource = ContactFieldResource(
            id=f"{contact_id}:note:{note_id}:{field_name}",
            attributes=ContactFieldAttributes(
                field_name=field_name,
                field_type="note",
                entity_id=note_id,
                old_value=old_value,
                new_value=new_value,
                updated_at=written.updated_at,
            ),
        )

        return ContactFieldResponse(data=field_resource)

    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise


@router.get("/{contact_id}/history")
@inject
async def get_contact_history(
    contact_id: int,
    request: Request,
    history_service: FromDishka[ContactHistoryService],
    user: FromDishka[SessionUser],
    page: Annotated[int, Query(description=PAGE_NUMBER_DESCRIPTION, ge=1)] = 1,
    limit: Annotated[
        int, Query(description=ITEMS_PER_PAGE_DESCRIPTION, ge=1, le=100)
    ] = 20,
) -> ContactHistoryListResponse:
    """
    Get field change history for a contact.

    Returns a paginated list of history entries showing field-level changes
    made to the contact over time.
    """
    base_url = get_request_base_url(request)

    # Calculate offset for database-level pagination
    offset = (page - 1) * limit

    # Get paginated history entries from database. The service proves the
    # contact is the reader's first (404 otherwise), and the reader scopes the
    # linked task rows this feed carries.
    history_entries = await history_service.get_contact_history(
        contact_id=contact_id,
        limit=limit,
        offset=offset,
        reader_user_id=user.id,
    )

    # Get total count for pagination metadata
    total_count = await history_service.get_contact_history_count(
        contact_id=contact_id,
        reader_user_id=user.id,
    )

    # Convert to resources
    history_resources = [
        ContactHistoryConverter.to_resource(entry) for entry in history_entries
    ]

    # Create pagination metadata
    meta = create_pagination_meta(total_count, page, limit)
    links = create_pagination_links(
        f"{base_url}/api/contacts/{contact_id}/history", page, limit, total_count
    )

    return ContactHistoryListResponse(
        data=history_resources,
        meta=meta,
        links=links,
    )


# Contact Methods Management Endpoints


@router.post(
    "/{contact_id}/methods",
    status_code=status.HTTP_201_CREATED,
    responses=precondition_failed_responses("contact"),
)
@inject
async def add_contact_method(
    contact_id: int,
    request: Request,
    response: Response,
    method_request: ContactMethodCreateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Add a new contact method to an existing contact.

    Creates a new contact method (email, phone, etc.) and returns the updated contact.
    """
    base_url = get_request_base_url(request)

    try:
        # Convert API request to domain entity
        method_resource = ContactMethodResource(
            id=None,  # Will be assigned by the database
            attributes=method_request.data.attributes,
        )
        method = ContactRequestConverter.from_method_resource(
            method_resource, contact_id
        )

        # Add the method using the service
        await contact_service.add_contact_method(
            contact_id,
            method,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )

        return await _contact_response(
            contact_service, response, contact_id, base_url, user_id=user.id
        )

    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise


@router.delete(
    "/{contact_id}/methods/{method_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=precondition_failed_responses("contact"),
)
@inject
async def delete_contact_method(
    contact_id: int,
    request: Request,
    response: Response,
    method_id: int,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """
    Delete a contact method.

    Removes the specified contact method from the contact.
    """
    written = await contact_service.delete_contact_method(
        contact_id,
        method_id,
        connection,
        changed_by="ui",
        source=Provenance.UI,
        expected_etags=get_if_match(request),
        user_id=user.id,
    )
    set_etag(response, "contacts", contact_id, written.updated_at)


async def _contact_response(
    contact_service: ContactService,
    response: Response,
    contact_id: int,
    base_url: str,
    *,
    user_id: str,
) -> ContactResponse:
    """Re-read the contact and render it, for the sub-resource writes.

    They answer with the whole contact rather than the sub-resource, so a client
    can replace its cached contact from the response of a write to one date.

    The ``ETag`` is the re-read's own, so it never names a version newer than
    the body. The contact row is read before its child rows, so under READ
    COMMITTED the body can be the *newer* of the two; the worst that does is
    refuse the client's next conditional write, never let it overwrite a
    change it has not seen.
    """
    updated_contact = await contact_service.get_contact_by_id(
        contact_id, user_id=user_id
    )
    if not updated_contact:
        raise ContactNotFoundError(contact_id)

    set_etag(response, "contacts", contact_id, updated_contact.updated_at)
    return ContactResponse(data=ContactConverter.to_resource(updated_contact, base_url))


# Contact Addresses Management Endpoints


@router.post(
    "/{contact_id}/addresses",
    status_code=status.HTTP_201_CREATED,
    responses=precondition_failed_responses("contact"),
)
@inject
async def add_contact_address(
    contact_id: int,
    request: Request,
    response: Response,
    address_request: ContactAddressCreateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Add a new contact address to an existing contact.

    Creates a new contact address and returns the updated contact.
    """
    base_url = get_request_base_url(request)

    try:
        # Convert API request to domain entity
        address_resource = ContactAddressResource(
            id=None,  # Will be assigned by the database
            attributes=address_request.data.attributes,
        )
        address = ContactRequestConverter.from_address_resource(
            address_resource, contact_id
        )

        # Add the address using the service
        await contact_service.add_contact_address(
            contact_id,
            address,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )

        return await _contact_response(
            contact_service, response, contact_id, base_url, user_id=user.id
        )

    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise


@router.delete(
    "/{contact_id}/addresses/{address_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=precondition_failed_responses("contact"),
)
@inject
async def delete_contact_address(
    contact_id: int,
    request: Request,
    response: Response,
    address_id: int,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """
    Delete a contact address.

    Removes the specified contact address from the contact.
    """
    written = await contact_service.delete_contact_address(
        contact_id,
        address_id,
        connection,
        changed_by="ui",
        source=Provenance.UI,
        expected_etags=get_if_match(request),
        user_id=user.id,
    )
    set_etag(response, "contacts", contact_id, written.updated_at)


# Contact Important Dates Management Endpoints
#
# Important dates are edited as whole resources rather than field by field, the
# way methods, addresses and notes are: precision constrains which of
# year/month/day may be present, and date_type constrains custom_date_type_id,
# so a per-field PATCH could not express "year-only 2020 becomes 9 March 2015"
# without passing through a state the domain rejects. See
# docs/architecture/api-design.md.


@router.post(
    "/{contact_id}/important-dates",
    status_code=status.HTTP_201_CREATED,
    responses=precondition_failed_responses("contact"),
)
@inject
async def add_contact_important_date(
    contact_id: int,
    request: Request,
    response: Response,
    date_request: ImportantDateCreateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Add a new important date to an existing contact.

    Creates the date and returns the updated contact.
    """
    base_url = get_request_base_url(request)

    date = ContactRequestConverter.from_important_date_create_request(
        date_request.data, contact_id
    )

    try:
        await contact_service.add_contact_important_date(
            contact_id,
            date,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )
    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise

    return await _contact_response(
        contact_service, response, contact_id, base_url, user_id=user.id
    )


@router.put(
    "/{contact_id}/important-dates/{date_id}",
    responses=precondition_failed_responses("contact"),
)
@inject
async def update_contact_important_date(
    contact_id: int,
    date_id: int,
    request: Request,
    response: Response,
    date_request: ImportantDateUpdateRequest,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Replace an existing important date.

    The date keeps its ID, and the updated contact is returned.
    """
    base_url = get_request_base_url(request)

    date = ContactRequestConverter.from_important_date_update_request(
        date_request.data, contact_id, date_id
    )

    try:
        await contact_service.update_contact_important_date(
            contact_id,
            date_id,
            date,
            connection,
            changed_by="ui",
            source=Provenance.UI,
            expected_etags=get_if_match(request),
            user_id=user.id,
        )
    except ContactValidationError as e:
        if CONTACT_NOT_FOUND_ERROR in str(e):
            raise ContactNotFoundError(contact_id) from e
        raise

    return await _contact_response(
        contact_service, response, contact_id, base_url, user_id=user.id
    )


@router.delete(
    "/{contact_id}/important-dates/{date_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=precondition_failed_responses("contact"),
)
@inject
async def delete_contact_important_date(
    contact_id: int,
    request: Request,
    response: Response,
    date_id: int,
    contact_service: FromDishka[ContactService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """
    Delete an important date.

    Removes the specified date from the contact.
    """
    written = await contact_service.delete_contact_important_date(
        contact_id,
        date_id,
        connection,
        changed_by="ui",
        source=Provenance.UI,
        expected_etags=get_if_match(request),
        user_id=user.id,
    )
    set_etag(response, "contacts", contact_id, written.updated_at)


@router.get("/{contact_id}/journals")
@inject
async def get_contact_journals(
    contact_id: int,
    request: Request,
    contact_service: FromDishka[ContactService],
    journal_service: FromDishka[JournalService],
    enrichment_service: FromDishka[JournalEnrichmentService],
    contact_relationship_repo: FromDishka[JournalContactRelationshipRepository],
    user: FromDishka[SessionUser],
    page: Annotated[int, Query(description=PAGE_NUMBER_DESCRIPTION, ge=1)] = 1,
    limit: Annotated[
        int, Query(description=ITEMS_PER_PAGE_DESCRIPTION, ge=1, le=100)
    ] = 20,
    relationship_type: Annotated[
        str | None, Query(description="Filter by relationship type")
    ] = None,
) -> JournalListResponse:
    """
    Get all journals associated with a contact.

    Returns a paginated list of journals that have a relationship with the specified contact.
    Optionally filter by relationship type (PARTICIPANT, INVITEE, MENTION, ABOUT).
    """
    from core_shared.models.journals import (
        JournalContactRelationshipType,
    )

    base_url = get_request_base_url(request)

    # Verify contact exists
    contact = await contact_service.get_contact_by_id(contact_id, user_id=user.id)
    if not contact:
        raise ContactNotFoundError(contact_id)

    # Get relationships for this contact
    relationships = await contact_relationship_repo.get_by_contact(contact_id)

    # Filter by relationship type if specified
    if relationship_type:
        try:
            rel_type = JournalContactRelationshipType[relationship_type.upper()]
            relationships = [
                r for r in relationships if r.relationship_type == rel_type
            ]
        except KeyError as e:
            raise ContactValidationError(
                "relationship_type",
                f"Invalid relationship type: {relationship_type}. "
                "Valid types: PARTICIPANT, INVITEE, MENTION, ABOUT",
            ) from e

    # Get unique journal IDs
    journal_ids = list({r.journal_id for r in relationships})

    pagination = PaginationParams(page=page, limit=limit)
    total_count = await journal_service.count_journals_by_ids_for_user(
        user.id, journal_ids
    )
    journals = await journal_service.get_journals_by_ids_for_user(
        user_id=user.id,
        journal_ids=journal_ids,
        offset=pagination.offset,
        limit=pagination.limit,
    )

    # Include descendants of the journals on this page, even if those descendants
    # have no direct relationship to the contact.
    journal_ids_in_page = [j.id for j in journals if j.id is not None]
    descendant_journals = await journal_service.find_descendants_for_user(
        user_id=user.id,
        ancestor_ids=journal_ids_in_page,
        max_depth=5,
    )

    # Return the paginated (directly-related) journals plus their descendants.
    seen_ids: set[int] = set()
    all_journals: list[Journal] = []
    for j in [*journals, *descendant_journals]:
        if j.id is None:
            continue
        if j.id in seen_ids:
            continue
        seen_ids.add(j.id)
        all_journals.append(j)

    journal_resources = await _build_journal_list_resources(
        journals=all_journals,
        user_id=user.id,
        base_url=base_url,
        journal_service=journal_service,
        enrichment_service=enrichment_service,
    )

    # Create pagination metadata
    meta = create_pagination_meta(total_count, page, limit)
    links = create_pagination_links(
        f"{base_url}/api/contacts/{contact_id}/journals", page, limit, total_count
    )

    return JournalListResponse(
        data=journal_resources,
        meta=meta,
        links=links,
    )


# Contact Summary Endpoints


@router.post(
    "/{contact_id}/summary/refresh",
    status_code=status.HTTP_202_ACCEPTED,
)
@inject
async def refresh_contact_summary(
    contact_id: int,
    summary_service: FromDishka[ContactSummaryService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> dict[str, str]:
    """
    Request a refresh of the AI-generated summary for a contact.

    Creates a pending summary record if none exists, or sets the status
    to 'pending' to trigger regeneration. Publishes a
    ContactSummaryRefreshDue event to the outbox for async processing,
    bypassing the rolling-debounce buffer used by automated triggers.
    Returns 202 Accepted since the actual generation is asynchronous.
    """
    await summary_service.request_refresh(
        contact_id, transaction=connection, user_id=user.id
    )

    return {"status": "accepted"}


@router.patch("/{contact_id}/summary")
@inject
async def update_contact_summary(
    contact_id: int,
    request: Request,
    summary_request: ContactSummaryUpdateRequest,
    contact_service: FromDishka[ContactService],
    summary_service: FromDishka[ContactSummaryService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> ContactResponse:
    """
    Update a contact summary configuration (disable/override).

    Allows disabling AI generation or setting manual override text.
    Returns the full contact resource with updated summary.
    """
    base_url = get_request_base_url(request)

    await summary_service.update_summary(
        contact_id,
        ContactSummaryUpdate(
            is_disabled=summary_request.data.is_disabled,
            user_override_text=summary_request.data.user_override_text,
            override_text_provided=(
                "user_override_text" in summary_request.data.model_fields_set
            ),
        ),
        transaction=connection,
        user_id=user.id,
    )

    # Re-fetch the contact with updated summary
    updated_contact = await contact_service.get_contact_by_id(
        contact_id, user_id=user.id
    )
    if not updated_contact:
        raise ContactNotFoundError(contact_id)

    return ContactResponse(data=ContactConverter.to_resource(updated_contact, base_url))
