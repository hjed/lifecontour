"""
Outbox Event Processor for handling integration sync events.

Processes outbox events created by integration workers to create/update
contacts in the core system using the message-based architecture pattern.

This processor implements production-grade resilience patterns:
1. SELECT FOR UPDATE locking for concurrent sync operations
2. Version hash-based idempotency checks
3. Atomic operations with proper transaction handling
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any, assert_never, cast

import structlog
from core_shared.contact_identity import (
    Aliased,
    ContactIdentityResolver,
    PrimaryLink,
    SecondaryLink,
    Unknown,
)
from core_shared.models.contacts.avatar_url import ContactAvatarUrl
from core_shared.models.contacts.entities import Contact, Tag
from core_shared.models.contacts.serialization import (
    ContactDeserializationError,
    deserialize_contact,
)
from core_shared.models.contacts.sync_scope import (
    apply_source_deletions,
    apply_sync_scope,
    fill_empty_fields,
)
from core_shared.models.contacts.value_objects import Provenance
from core_shared.models.outbox import OutboxEvent
from core_shared.models.outbox_events import (
    ContactSyncEventData,
    SkippedAddress,
    SyncCompletedEventData,
)
from core_shared.models.sync_metadata import (
    ADDRESS_FALLBACK_COUNTRY_KEY,
    SyncMetadata,
    SyncStatus,
)
from core_shared.repositories.integration_link_repository import (
    IntegrationLinkRepository,
)
from core_shared.sync_base import (
    PENDING_IMPORT_KEY,
    SYNCED_ENTRIES_KEY,
    is_dominated,
    merged_source_versions,
    parse_source_versions,
    pending_import,
    recorded_synced_entries,
    settle_pending_import,
    superseded_versions,
)
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contacts.adapters.sql.contact_import_issue_repository import (
    SqlContactImportIssueRepository,
)
from app.core.contacts.models.exceptions import (
    ContactNotFoundError,
    DuplicateEmailError,
    DuplicateTagNameError,
)
from app.core.contacts.models.import_issues import SKIPPED_ADDRESS
from app.core.contacts.services.contact_service import ContactService
from app.core.contacts.services.contact_subentity_sync import keep_archived
from app.core.integrations.adapters.sql.sync_metadata_repository import (
    SyncMetadataRepository,
)
from app.core.integrations.utils.version_hash import calculate_contact_version_hash

logger = structlog.get_logger()

# Event type constants
EVENT_TYPE_CONTACT_CREATED = "contact.created"
EVENT_TYPE_CONTACT_UPDATED = "contact.updated"
EVENT_TYPE_SYNC_COMPLETED = "sync.completed"

# Legacy integration source aliases.
# Migration 0029 renamed 'google_contacts' to 'google', but pre-existing
# outbox events may still carry the old value in their JSONB event_data.
_INTEGRATION_SOURCE_ALIASES: dict[str, str] = {
    "google_contacts": "google",
}


def _normalize_integration_source(raw: str) -> str:
    """Map legacy integration source names to their canonical equivalents."""
    return _INTEGRATION_SOURCE_ALIASES.get(raw, raw)


def _map_provenance(integration_source: str) -> Provenance:
    """Map integration source to Provenance enum."""
    source_map = {
        "google": Provenance.GOOGLE_CONTACTS,
        "google_contacts": Provenance.GOOGLE_CONTACTS,
        "strava": Provenance.STRAVA,
        "immich": Provenance.IMMICH,
    }
    return source_map.get(integration_source, Provenance.SYSTEM)


def _normalize_email_dedup_key(value: str) -> str:
    """Build a stable deduplication key for email methods."""
    return value.strip().lower()


class OutboxEventProcessingError(Exception):
    """Raised when outbox event processing fails."""


class PermanentOutboxEventProcessingError(OutboxEventProcessingError):
    """Raised when an outbox event payload is permanently invalid."""


class ContactReconciliationConflictError(OutboxEventProcessingError):
    """Raised when email reconciliation finds a conflict that should be recorded, not retried."""

    def __init__(
        self,
        message: str,
        matched_contact_id: int,
        integration_source: str,
    ):
        super().__init__(message)
        self.matched_contact_id = matched_contact_id
        self.integration_source = integration_source


def _parse_contact_sync_payload(event_data: dict[str, Any]) -> ContactSyncEventData:
    """Validate a ``contact.created`` / ``contact.updated`` payload.

    A malformed payload can never succeed, so it raises the permanent error. That
    includes one naming no owner: whose contact it is cannot be guessed (spec:
    entity ownership, "Sync events name the owner").
    """
    try:
        return ContactSyncEventData.model_validate(event_data)
    except ValidationError as e:
        if any(error["loc"][:1] == ("user_id",) for error in e.errors()):
            raise PermanentOutboxEventProcessingError(
                "contact sync event names no owner (user_id)"
            ) from e
        raise PermanentOutboxEventProcessingError(
            f"invalid contact sync event payload: {e}"
        ) from e


def _deserialize_owned_contact(contact_data: dict[str, Any], owner: str) -> Contact:
    """Build the inbound contact for ``owner``, the event's top-level ``user_id``.

    The event's owner is authoritative over anything ``contact_data`` carries.
    ``contact_data`` itself is left untouched, so its version hash is unchanged.
    """
    try:
        return deserialize_contact({**contact_data, "user_id": owner})
    except ContactDeserializationError as e:
        raise PermanentOutboxEventProcessingError(str(e)) from e


def _keep_archived_values(incoming: Contact, stored: Contact) -> None:
    """Keep ``stored``'s archived values through an integration's whole-list save.

    They are never pushed to a provider, so the provider's lists never hold
    them - see :func:`keep_archived`.
    """
    incoming.methods = keep_archived(stored.methods, incoming.methods)
    incoming.addresses = keep_archived(stored.addresses, incoming.addresses)


def _has_unpushed_local_changes(contact: Contact, link: SyncMetadata) -> bool:
    """Whether ``contact`` changed after its last sync, so a push is still owed.

    The same test the Google worker selects contacts to push by.
    """
    return contact.updated_at is not None and contact.updated_at > link.last_synced_at


def _superseded_by_push(
    link: SyncMetadata, version: str, source_versions: Mapping[str, str] | None
) -> bool:
    """Whether a push has already merged the version an inbound event read (#1938).

    Either the push replaced that very version, or the version is no newer in
    every source than the record the push merged into - which catches a pull
    read before a remote edit the push then merged, an etag it never saw. The
    push's own version is never older: what it left ``pending_import`` must
    still be imported.
    """
    if version in superseded_versions(link.reference_data):
        return True
    return version != link.version_hash and is_dominated(
        parse_source_versions(source_versions),
        merged_source_versions(link.reference_data),
    )


def _skipped_update(
    reason: str, integration_source: str, external_id: str
) -> dict[str, Any]:
    """The result of a ``contact.updated`` event that wrote nothing."""
    return {
        "status": "skipped",
        "reason": reason,
        "event_type": EVENT_TYPE_CONTACT_UPDATED,
        "integration_source": integration_source,
        "external_id": external_id,
    }


class OutboxEventProcessor:
    """
    Processes outbox events from integration workers.

    Handles contact sync events by transforming external contact data
    and creating/updating contacts in the core system.
    """

    def __init__(
        self,
        contact_service: ContactService,
        connection: AsyncConnection,
    ):
        """
        Initialize the outbox event processor.

        Args:
            contact_service: Service for contact operations
            connection: Database connection for transactions
        """
        self.contact_service = contact_service
        self.connection = connection
        self.sync_metadata_repo = SyncMetadataRepository(connection)
        self.link_repo = IntegrationLinkRepository(connection)
        self.identity_resolver = ContactIdentityResolver(connection)
        from app.core.contacts.adapters.sql.tag_repository import SqlTagRepository

        self.tag_repo = SqlTagRepository(connection)
        self.import_issue_repo = SqlContactImportIssueRepository(connection)

    async def process_event(self, event: OutboxEvent) -> dict[str, Any]:
        """
        Process a single outbox event.

        Args:
            event: Outbox event to process

        Returns:
            Processing result dictionary

        Raises:
            PermanentOutboxEventProcessingError: If the event payload is invalid
                and retrying will never succeed
            OutboxEventProcessingError: If event processing fails transiently
        """
        logger.info(
            "Processing outbox event",
            event_id=event.id,
            event_type=event.event_type,
            retry_count=event.retry_count,
        )

        try:
            if event.event_type == EVENT_TYPE_CONTACT_CREATED:
                return await self._process_contact_created(event)
            if event.event_type == EVENT_TYPE_CONTACT_UPDATED:
                return await self._process_contact_updated(event)
            if event.event_type == EVENT_TYPE_SYNC_COMPLETED:
                return self._process_sync_completed(event)

            raise OutboxEventProcessingError(f"Unknown event type: {event.event_type}")

        except PermanentOutboxEventProcessingError as e:
            self._log_processing_failure(
                event,
                e,
                message="Outbox event has permanent invalid payload",
            )
            raise
        except Exception as e:
            self._log_processing_failure(
                event, e, message="Failed to process outbox event"
            )
            raise OutboxEventProcessingError(
                f"Failed to process {event.event_type} event: {str(e)}"
            ) from e

    def _log_processing_failure(
        self, event: OutboxEvent, error: Exception, message: str
    ) -> None:
        """Log a failed outbox event processing attempt."""
        logger.error(
            message,
            event_id=event.id,
            event_type=event.event_type,
            error=str(error),
            error_type=type(error).__name__,
        )

    def _normalize_contact_data(self, contact_data: dict[str, Any]) -> dict[str, Any]:
        """Normalize inbound contact data before versioning and persistence."""
        normalized_contact_data = dict(contact_data)

        # Strip explicit None lists so they are treated as "field omitted"
        for list_field in ["methods", "addresses", "notes", "tags"]:
            if (
                list_field in normalized_contact_data
                and normalized_contact_data[list_field] is None
            ):
                del normalized_contact_data[list_field]

        methods = normalized_contact_data.get("methods")
        if isinstance(methods, Sequence) and not isinstance(methods, (str, bytes)):
            normalized_contact_data["methods"] = self._deduplicate_contact_methods(
                methods
            )
        return normalized_contact_data

    def _deduplicate_contact_methods(self, methods: Sequence[object]) -> list[Any]:
        """Deduplicate duplicate inbound email methods while preserving order."""
        deduplicated_methods: list[Any] = []
        seen_email_indexes: dict[str, int] = {}

        for raw_method in methods:
            if not isinstance(raw_method, dict):
                deduplicated_methods.append(raw_method)
                continue

            method = dict(raw_method)
            if method.get("method_type") != "email":
                deduplicated_methods.append(method)
                continue

            value = method.get("value")
            if not isinstance(value, str):
                deduplicated_methods.append(method)
                continue

            dedup_key = _normalize_email_dedup_key(value)
            if not dedup_key:
                deduplicated_methods.append(method)
                continue

            existing_index = seen_email_indexes.get(dedup_key)
            if existing_index is None:
                seen_email_indexes[dedup_key] = len(deduplicated_methods)
                deduplicated_methods.append(method)
                continue

            existing_method = deduplicated_methods[existing_index]
            if not isinstance(existing_method, dict):
                deduplicated_methods[existing_index] = method
                continue

            existing_is_primary = bool(existing_method.get("is_primary"))
            new_is_primary = bool(method.get("is_primary"))

            if new_is_primary and not existing_is_primary:
                merged_method = dict(existing_method)
                merged_method.update(method)
                merged_method["is_primary"] = True
                deduplicated_methods[existing_index] = merged_method
            elif not existing_method.get("label") and method.get("label"):
                existing_method["label"] = method["label"]

            logger.info(
                "Deduplicated duplicate inbound email method",
                email=value,
            )

        return deduplicated_methods

    def _extract_candidate_emails(self, contact_data: dict[str, Any]) -> list[str]:
        """Extract unique candidate email addresses from normalized contact data."""
        methods = contact_data.get("methods")
        if not isinstance(methods, Sequence) or isinstance(methods, (str, bytes)):
            return []

        candidate_emails: list[str] = []
        seen_email_keys: set[str] = set()

        for raw_method in methods:
            if not isinstance(raw_method, dict):
                continue
            if raw_method.get("method_type") != "email":
                continue

            value = raw_method.get("value")
            if not isinstance(value, str):
                continue

            stripped_value = value.strip()
            if not stripped_value:
                continue

            dedup_key = _normalize_email_dedup_key(stripped_value)
            if dedup_key in seen_email_keys:
                continue

            seen_email_keys.add(dedup_key)
            candidate_emails.append(stripped_value)

        return candidate_emails

    async def _find_existing_contact_for_email_reconciliation(
        self,
        contact_data: dict[str, Any],
        integration_source: str,
        *,
        user_id: str,
    ) -> Contact | None:
        """Find a single safe local contact candidate for email-based reconciliation."""
        matched_contacts: dict[int, Contact] = {}

        for email in self._extract_candidate_emails(contact_data):
            existing_contact = await self.contact_service.get_contact_by_email(
                email, user_id=user_id
            )
            if existing_contact is None or existing_contact.id is None:
                continue
            matched_contacts[existing_contact.id] = existing_contact

        if not matched_contacts:
            return None

        if len(matched_contacts) > 1:
            matched_contact_ids = sorted(matched_contacts.keys())
            raise ContactReconciliationConflictError(
                message=(
                    "Multiple existing contacts matched inbound email addresses for "
                    f"{integration_source}: {matched_contact_ids}"
                ),
                matched_contact_id=matched_contact_ids[0],
                integration_source=integration_source,
            )

        matched_contact = next(iter(matched_contacts.values()))
        if matched_contact.id is None:
            raise OutboxEventProcessingError(
                "Matched contact is missing an ID during email reconciliation"
            )

        existing_integration_link = await self.link_repo.find_external_by_internal(
            internal_entity_type="contact",
            internal_id=matched_contact.id,
            integration_source=integration_source,
        )
        if existing_integration_link is not None:
            raise ContactReconciliationConflictError(
                message=(
                    "Matched local contact is already linked to integration source "
                    f"{integration_source} via external ID "
                    f"{existing_integration_link['external_id']}"
                ),
                matched_contact_id=matched_contact.id,
                integration_source=integration_source,
            )

        return matched_contact

    def _parse_reference_data(
        self, reference_data: str, reference_id: int | None = None
    ) -> dict[str, Any] | None:
        """Parse reference_data safely, expecting standard JSON format."""

        if not reference_data:
            return None

        try:
            ref_data = json.loads(reference_data)
            if isinstance(ref_data, dict):
                return ref_data
        except json.JSONDecodeError as e:
            logger.warning(
                "Failed to parse reference_data as JSON",
                error=str(e),
                reference_id=reference_id,
                reference_data_preview=reference_data[:200],
            )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Unexpected error parsing reference_data",
                error=str(e),
                reference_id=reference_id,
                reference_data_preview=reference_data[:200],
            )

        return None

    def _extract_previously_synced_tags(
        self, existing_reference_data: str | None, existing_reference_id: int | None
    ) -> set[str]:
        previously_synced_tags: set[str] = set()
        if not existing_reference_data:
            return previously_synced_tags

        ref_data = self._parse_reference_data(
            existing_reference_data, existing_reference_id
        )
        if isinstance(ref_data, dict) and "synced_tags" in ref_data:
            synced = ref_data.get("synced_tags")
            if isinstance(synced, list) and all(isinstance(x, str) for x in synced):
                previously_synced_tags = set(synced)
            else:
                logger.warning(
                    "synced_tags in reference_data is not a list of strings",
                    reference_id=existing_reference_id,
                    synced_value=synced,
                )
        return previously_synced_tags

    def _merge_inbound_and_local_tag_names(
        self,
        incoming_tags: list[dict[str, Any]],
        existing_contact_tags: list[Tag],
        previously_synced_tags: set[str],
    ) -> list[str]:
        """Merge inbound tag names with never-synced local tag names.

        All comparisons use ``str.lower()`` to match the DB's case-insensitive
        tag identity (``uq_tags_name_lower``); first-seen casing is kept.
        Order is stable: inbound tags first, then local-only tags sorted.
        """
        ordered: list[str] = []
        seen_lower: set[str] = set()
        for tag in incoming_tags:
            tag_name = tag["name"]
            if tag_name.lower() not in seen_lower:
                seen_lower.add(tag_name.lower())
                ordered.append(tag_name)

        previously_synced_lower = {n.lower() for n in previously_synced_tags}
        # Tags that are purely local (never synced before) are preserved
        local_only_tags = {
            str(tag.name)
            for tag in existing_contact_tags
            if str(tag.name).lower() not in previously_synced_lower
        }
        for tag_name in sorted(local_only_tags):
            if tag_name.lower() not in seen_lower:
                seen_lower.add(tag_name.lower())
                ordered.append(tag_name)

        return ordered

    async def _get_or_create_tag(
        self, tag_name: str, found_tags_dict: dict[str, Tag], *, user_id: str
    ) -> Tag:
        """Return the already-found tag for ``tag_name`` or create it for ``user_id``.

        Creation happens outside the contact update transaction, but is safe:
        tags are reusable entities of the owner, creation is idempotent
        (``find_by_names`` will find them on retry), and orphan tag rows (if
        the contact update later fails) are harmless.
        """
        if tag_name in found_tags_dict:
            return found_tags_dict[tag_name]

        from core_shared.models.contacts.value_objects import TagName

        new_tag = Tag(name=TagName(tag_name))
        try:
            async with self.connection.begin_nested():
                return await self.tag_repo.save(new_tag, user_id=user_id)
        except DuplicateTagNameError:
            # Race condition: another worker created the same tag
            found_tag = await self.tag_repo.find_by_name(tag_name, user_id=user_id)
            if found_tag is None:
                raise
            return found_tag

    async def _apply_tag_hierarchy(
        self,
        parent_name_map: dict[str, str],
        resolved_by_name: dict[str, Tag],
        *,
        user_id: str,
    ) -> None:
        """Set parent_id on child tags based on inbound parent_name metadata.

        Keys in both mappings are lowercased tag names.
        """
        for child_name, parent_name in parent_name_map.items():
            child_tag = resolved_by_name.get(child_name)
            parent_tag = resolved_by_name.get(parent_name)
            if not (child_tag and parent_tag and parent_tag.id is not None):
                continue
            if child_tag.parent_id == parent_tag.id:
                continue
            if await self._would_create_cycle(
                parent_tag.id, child_tag.id, user_id=user_id
            ):
                logger.warning(
                    "Skip setting parent due to cycle",
                    child_id=child_tag.id,
                    parent_id=parent_tag.id,
                )
                continue
            child_tag.parent_id = parent_tag.id
            await self.tag_repo.save(child_tag, user_id=user_id)

    async def _resolve_contact_tags(
        self,
        contact_data: dict[str, Any],
        existing_reference_data: str | None = None,
        existing_reference_id: int | None = None,
        existing_contact_tags: list[Tag] | None = None,
        *,
        user_id: str,
    ) -> list[Tag] | None:
        """
        Merge inbound tags with existing local tags based on sync history.
        A missing tag is created for ``user_id``, the event's owner.
        Preserves locally created tags that were never synced by the integration.

        Also resolves parent→child hierarchy from inbound `parent_name` metadata
        (set by the transformer when splitting hierarchical group names).

        Tag identity is case-insensitive (``uq_tags_name_lower``), so every
        name comparison here is lowercased (matching the DB's ``LOWER(name)``);
        otherwise case-variant inbound names resolve to the same DB tag more
        than once, producing a phantom tag change (and summary regeneration)
        on every sync cycle.
        """

        incoming_tags = contact_data.get("tags")
        if incoming_tags is None:
            return None

        # Build parent_name mapping for hierarchy resolution
        parent_name_map: dict[str, str] = {}
        for tag in incoming_tags:
            parent_name = tag.get("parent_name")
            if parent_name:
                parent_name_map[tag["name"].lower()] = parent_name.lower()

        previously_synced_tags = self._extract_previously_synced_tags(
            existing_reference_data, existing_reference_id
        )
        final_tag_names_ordered = self._merge_inbound_and_local_tag_names(
            incoming_tags, existing_contact_tags or [], previously_synced_tags
        )

        if not final_tag_names_ordered:
            return []

        # Bulk lookup all required tags; missing ones are created on demand
        found_tags_dict = await self.tag_repo.find_by_names(
            final_tag_names_ordered, user_id=user_id
        )

        resolved_tags: list[Tag] = []
        seen_tag_ids: set[int] = set()
        resolved_by_name: dict[str, Tag] = {}
        for tag_name in final_tag_names_ordered:
            tag = await self._get_or_create_tag(
                tag_name, found_tags_dict, user_id=user_id
            )
            # Safety net: never attach the same tag row twice, even if two
            # requested names resolved to it (case-insensitive lookup).
            if tag.id is not None:
                if tag.id in seen_tag_ids:
                    continue
                seen_tag_ids.add(tag.id)
            resolved_tags.append(tag)
            resolved_by_name[tag_name.lower()] = tag

        await self._apply_tag_hierarchy(
            parent_name_map, resolved_by_name, user_id=user_id
        )

        return resolved_tags

    async def _would_create_cycle(
        self, parent_id: int, child_id: int | None, *, user_id: str
    ) -> bool:
        """Check if setting parent_id would create a circular reference."""
        if child_id is None:
            return False

        if parent_id == child_id:
            return True

        current_id: int | None = parent_id
        visited = set()

        while current_id is not None:
            if current_id in visited:
                return True
            if current_id == child_id:
                return True

            visited.add(current_id)
            current_tag = await self.tag_repo.find_by_id(current_id, user_id=user_id)
            if current_tag:
                current_id = current_tag.parent_id
            else:
                break

        return False

    async def _update_link_reference_data(
        self,
        integration_source: str,
        external_id: str,
        *,
        user_id: str,
        link_exists: bool,
        existing_reference_data: str | None,
        contact_data: dict[str, Any],
        address_fallback_country: str | None,
        synced_entries: dict[str, list[str]] | None,
    ) -> None:
        """Record what an applied update imported onto the canonical link.

        Writes ``reference_data`` on ``user_id``'s ``sync_metadata`` link keyed
        by ``(integration_source, external_id)``; ``version_hash`` is untouched so a
        metadata change never registers as a content change for the next sync.
        These keys are kept, each written only when it changed and every other key
        left as it is:

        * ``synced_tags`` — the tags the source holds, when the event carries
          tags, so a tag removed at the source is told apart from a local one;
        * ``address_fallback_country`` — the country the import gave addresses
          with none (#1820): a push owns a countryless address only when the
          last applied pull imported it;
        * ``synced_entries`` — the base the next push merges against (#1861),
          cleared by an event that carries none, with ``pending_import``
          cleared too: this pull has imported what a push left for it.

        Gated on the link's *existence* — not on whether it already has
        ``reference_data`` — so a link whose ``reference_data`` is NULL (a
        manual-link or pre-``reference_data``-column row) still gets them
        established; missing/NULL ``reference_data`` is treated as ``{}``.
        """
        if not link_exists:
            return

        updates: dict[str, Any] = {
            ADDRESS_FALLBACK_COUNTRY_KEY: address_fallback_country,
            SYNCED_ENTRIES_KEY: synced_entries,
            PENDING_IMPORT_KEY: False,
        }
        if contact_data.get("tags") is not None:
            updates["synced_tags"] = [tag["name"] for tag in contact_data["tags"]]

        # Missing/NULL reference_data on an existing link starts from an empty dict.
        new_ref_data: dict[str, Any] = {}
        if existing_reference_data:
            parsed = self._parse_reference_data(existing_reference_data)
            if parsed is not None:
                new_ref_data = parsed

        if all(
            key in new_ref_data and new_ref_data[key] == value
            for key, value in updates.items()
        ):
            return

        new_ref_data.update(updates)
        await self.sync_metadata_repo.update_reference_data(
            integration_source=integration_source,
            external_id=external_id,
            reference_data=json.dumps(new_ref_data),
            user_id=user_id,
        )

    async def _apply_resolved_tags_to_contact_data(
        self,
        contact_data: dict[str, Any],
        updated_contact_data: Contact,
        existing_reference_data: str | None,
        existing_tags: list[Tag],
        *,
        user_id: str,
    ) -> None:
        if "tags" in contact_data and contact_data["tags"] is not None:
            resolved_tags = await self._resolve_contact_tags(
                contact_data,
                existing_reference_data=existing_reference_data,
                existing_contact_tags=existing_tags,
                user_id=user_id,
            )
            updated_contact_data.tags = resolved_tags
        else:
            updated_contact_data.tags = None

    async def _reconcile_onto(
        self,
        contact_id: int,
        contact: Contact,
        payload: ContactSyncEventData,
        *,
        changed_by: str,
        source: Provenance,
    ) -> Contact:
        """Save an inbound new contact over the local contact it matched by email.

        What the event does not own comes from the stored contact as read
        under its lock, so a local edit committed since the match is kept, and
        a date added since is not deleted by the reconcile. A contact merged
        away since the match surfaces as ``ContactNotFoundError``.
        """

        async def _merge_inbound(stored: Contact) -> Contact:
            _keep_archived_values(contact, stored)
            apply_sync_scope(contact, stored, payload.sync_scope)
            return contact

        reconciled = await self.contact_service.modify_contact(
            contact_id,
            _merge_inbound,
            self.connection,
            changed_by=changed_by,
            source=source,
            user_id=payload.user_id,
        )
        if reconciled is None:
            raise OutboxEventProcessingError(
                f"Reconciling onto contact {contact_id} wrote nothing"
            )
        return reconciled

    async def _process_contact_created(self, event: OutboxEvent) -> dict[str, Any]:
        """Process a contact.created event."""
        event_data: dict[str, Any] = cast(dict[str, Any], event.event_data)
        payload = _parse_contact_sync_payload(event_data)
        integration_source: str = _normalize_integration_source(
            payload.integration_source
        )
        external_id: str = payload.external_id
        contact_data = self._normalize_contact_data(payload.contact_data)

        # Only a record no contact answers for may become a new contact.
        try:
            owner = await self.identity_resolver.resolve(
                user_id=payload.user_id,
                integration_source=integration_source,
                external_id=external_id,
            )
        except Exception as e:
            # If we can't check for existing references, this is a critical issue
            # We should not proceed with creation as it could create duplicates
            logger.error(
                "Failed to check for existing external reference - aborting to prevent duplicates",
                error=str(e),
                external_id=external_id,
                integration_source=integration_source,
            )
            raise OutboxEventProcessingError(
                f"Cannot verify idempotency for contact creation: {str(e)}"
            ) from e

        match owner:
            case PrimaryLink(contact_id=owner_id):
                logger.info(
                    "Contact creation event already processed, skipping",
                    contact_id=owner_id,
                    external_id=external_id,
                    integration_source=integration_source,
                )
                return {
                    "status": "skipped",
                    "reason": "already_processed",
                    "contact_id": owner_id,
                }
            case SecondaryLink() | Aliased():
                return await self._fill_absorbing_contact(
                    owner, str(event.event_type), payload, contact_data
                )
            case Unknown():
                pass
            case _:
                assert_never(owner)

        logger.info(
            "Processing contact creation",
            integration_source=integration_source,
            external_id=external_id,
        )

        # Deserialize contact data from outbox event
        contact = _deserialize_owned_contact(contact_data, payload.user_id)

        # Resolve tags: deserialize_contact creates Tag objects without DB IDs.
        # We need to look up or create real tags before saving the contact.
        if contact.tags:
            resolved_tags = await self._resolve_contact_tags(
                contact_data,
                existing_reference_data=None,
                existing_reference_id=None,
                existing_contact_tags=None,
                user_id=payload.user_id,
            )
            contact.tags = resolved_tags

        # Reconcile to an existing local contact when there is a single clear email match.
        try:
            matched_contact = (
                await self._find_existing_contact_for_email_reconciliation(
                    contact_data=contact_data,
                    integration_source=integration_source,
                    user_id=payload.user_id,
                )
            )
        except ContactReconciliationConflictError as e:
            logger.warning(
                "Contact creation has reconciliation conflict - recording as conflict",
                integration_source=integration_source,
                external_id=external_id,
                matched_contact_id=e.matched_contact_id,
                error=str(e),
            )
            return {
                "status": "conflict",
                "reason": "reconciliation_conflict",
                "event_type": EVENT_TYPE_CONTACT_CREATED,
                "integration_source": integration_source,
                "external_id": external_id,
                "error": str(e),
            }
        except Exception as e:
            raise OutboxEventProcessingError(
                f"Failed to reconcile contact by email: {str(e)}"
            ) from e

        contact_action = "created"

        # Derive provenance from integration source
        sync_changed_by = f"{integration_source}_sync"
        provenance_source = _map_provenance(integration_source)

        # Create or update the contact using the contact service.
        try:
            if matched_contact is None:
                created_contact = await self.contact_service.create_contact(
                    contact,
                    self.connection,
                    changed_by=sync_changed_by,
                    source=provenance_source,
                )

                # Backfill photo_url for immich since the ID wasn't known during
                # outbox event creation. A whole-contact update with no read of
                # the stored row is safe here: the contact was created by this
                # unit of work, so no other transaction can have changed it.
                if (
                    integration_source == "immich"
                    and created_contact.id
                    and not created_contact.photo_url
                ):
                    # Update the contact object with the new photo_url
                    contact.id = created_contact.id
                    contact.photo_url = str(ContactAvatarUrl(created_contact.id))
                    created_contact = await self.contact_service.update_contact(
                        contact,
                        self.connection,
                        changed_by=sync_changed_by,
                        source=provenance_source,
                        user_id=payload.user_id,
                    )
            else:
                if matched_contact.id is None:
                    raise OutboxEventProcessingError("Matched contact has no ID")
                contact.id = matched_contact.id
                created_contact = await self._reconcile_onto(
                    matched_contact.id,
                    contact,
                    payload,
                    changed_by=sync_changed_by,
                    source=provenance_source,
                )
                contact_action = "reconciled"
                logger.info(
                    "Reused existing local contact for inbound contact creation event",
                    contact_id=created_contact.id,
                    integration_source=integration_source,
                    external_id=external_id,
                )
        except DuplicateEmailError as e:
            logger.warning(
                "Contact creation has duplicate email conflict - recording as conflict",
                integration_source=integration_source,
                external_id=external_id,
                error=str(e),
            )
            return {
                "status": "conflict",
                "reason": "duplicate_email",
                "event_type": EVENT_TYPE_CONTACT_CREATED,
                "integration_source": integration_source,
                "external_id": external_id,
                "error": str(e),
            }
        except Exception as e:
            raise OutboxEventProcessingError(
                f"Failed to {contact_action} contact: {str(e)}"
            ) from e

        # Create external reference to link contact with external system
        if created_contact.id is None:
            raise OutboxEventProcessingError("Created contact has no ID")

        # Build the link metadata carried on the canonical sync_metadata row.
        # Include synced_tags so the diff strategy can correctly remove
        # previously-synced tags on the very first update.
        initial_ref_data: dict[str, Any] = {
            "resource_name": external_id,
            "etag": payload.etag,
            "sync_timestamp": payload.sync_timestamp,
        }
        if contact.tags:
            initial_ref_data["synced_tags"] = [str(tag.name) for tag in contact.tags]
        initial_ref_data[ADDRESS_FALLBACK_COUNTRY_KEY] = (
            payload.address_fallback_country
        )
        initial_ref_data[SYNCED_ENTRIES_KEY] = payload.synced_entries
        initial_ref_data[PENDING_IMPORT_KEY] = False

        # Create initial sync metadata (the canonical integration link).
        # Calculate version hash for the contact data.
        # Use integration-provided etag if available, fallback to contact data hash
        version_hash = (
            payload.etag
            if payload.etag is not None
            else calculate_contact_version_hash(contact_data)
        )

        # The sync_metadata row is the canonical integration link and the dedup
        # key for re-imports — if it fails the contact must NOT be left linkless
        # (that re-opens the duplication path, especially for email-less
        # contacts). Fail the event so the whole unit of work rolls back and is
        # retried, rather than swallowing the error (which would also leave the
        # asyncpg transaction poisoned for the commit anyway).
        try:
            await self.sync_metadata_repo.upsert(
                user_id=payload.user_id,
                internal_id=created_contact.id,
                integration_source=integration_source,
                external_id=external_id,
                version_hash=version_hash,
                sync_status=SyncStatus.SUCCESS,
                internal_entity_type="contact",
                external_entity_type="person",
                reference_data=json.dumps(initial_ref_data),
            )
        except Exception as e:
            raise OutboxEventProcessingError(
                f"Failed to write sync_metadata link for contact "
                f"{created_contact.id}: {e}"
            ) from e

        await self._record_skipped_addresses(
            payload, created_contact.id, payload.skipped_addresses
        )

        logger.info(
            "Successfully processed contact creation from outbox event",
            contact_id=created_contact.id,
            contact_action=contact_action,
            integration_source=integration_source,
            external_id=external_id,
            version_hash=version_hash,
        )

        return {
            "status": "success",
            "event_type": EVENT_TYPE_CONTACT_CREATED,
            "contact_id": created_contact.id,
            "integration_source": integration_source,
            "external_id": external_id,
        }

    def _update_skip_reason(
        self,
        link: SyncMetadata,
        stored: Contact,
        new_version_hash: str,
        force_apply: bool,
        source_versions: Mapping[str, str] | None,
    ) -> str | None:
        """Why a ``contact.updated`` event should write nothing, if it should not.

        Decided against the contact and link as read under their locks.
        """
        # A version a push already merged was read before that push: applying
        # it would revert the push until the next pull (#1938). Checked first,
        # as it differs from the link's version - and a full sync's copy, or
        # what a push left ``pending_import``, is no newer.
        if _superseded_by_push(link, new_version_hash, source_versions):
            return "superseded_by_push"
        # Idempotency: the version is unchanged - unless the event is from a
        # full sync, which re-applies every person, or a push kept entries the
        # contact does not hold: the version is then the push's own, and the
        # pull must still import them (#1861).
        if self.sync_metadata_repo.should_sync(link, new_version_hash):
            return None
        if not (force_apply or pending_import(link.reference_data)):
            return "version_hash_unchanged"
        # The version check is also what keeps a local edit whose push failed:
        # Google's copy is unchanged, so it is skipped and the edit is pushed
        # on the next cycle. A re-apply past it must not bypass that.
        if _has_unpushed_local_changes(stored, link):
            return "unpushed_local_changes"
        return None

    async def _lock_contact_link(
        self,
        owner: PrimaryLink | SecondaryLink,
        integration_source: str,
        external_id: str,
        *,
        user_id: str,
    ) -> SyncMetadata:
        """Lock a link, and refuse it unless it still makes ``owner`` the owner.

        The contact was found *through* this link, so a link that is gone or
        names another contact moved after that peek - a merge repointed it, or
        the integration was unlinked. A merge can also give the contact another
        primary, after which this record may only fill. Retrying resolves it
        afresh; carrying on would write the wrong contact, overwrite what the
        merge kept, or re-create a link the user removed. No merge can move it
        again under the contact's lock, which the caller holds.
        """
        link = await self.sync_metadata_repo.find_and_lock(
            integration_source=integration_source,
            external_id=external_id,
            user_id=user_id,
        )
        if (
            link is None
            or link.internal_id != owner.contact_id
            or owner
            != await self.identity_resolver.resolve(
                user_id=user_id,
                integration_source=integration_source,
                external_id=external_id,
            )
        ):
            raise OutboxEventProcessingError(
                f"The {integration_source} link for {external_id} no longer "
                f"answers as {owner}; retrying resolves it again"
            )
        return link

    async def _fill_absorbing_contact(
        self,
        owner: SecondaryLink | Aliased,
        event_type: str,
        payload: ContactSyncEventData,
        contact_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Add a merged-away record's values where the absorbing contact has none.

        Never creates a contact, writes a new link, or changes a held value. A
        secondary link records the version and settles any owed import, so an
        unchanged record is skipped; its synced base is left alone, because the
        contact does not hold what the record did not get to add.
        """
        integration_source = _normalize_integration_source(payload.integration_source)
        external_id = payload.external_id
        version_hash = (
            payload.etag
            if payload.etag is not None
            else calculate_contact_version_hash(contact_data)
        )
        outcome = {
            "event_type": event_type,
            "contact_id": owner.contact_id,
            "integration_source": integration_source,
            "external_id": external_id,
        }
        linked = isinstance(owner, SecondaryLink)
        skip_reason: str | None = None
        reference_data: str | None = None
        skipped_addresses: list[SkippedAddress] = []

        async def _fill(stored: Contact) -> Contact | None:
            nonlocal skip_reason, reference_data, skipped_addresses
            if isinstance(owner, SecondaryLink):
                link = await self._lock_contact_link(
                    owner,
                    integration_source,
                    external_id,
                    user_id=payload.user_id,
                )
                skip_reason = self._update_skip_reason(
                    link,
                    stored,
                    version_hash,
                    payload.force_apply,
                    payload.source_versions,
                )
                if skip_reason is not None:
                    return None
                reference_data = settle_pending_import(link.reference_data)
            if not stored.addresses:
                skipped_addresses = payload.skipped_addresses
            try:
                incoming = _deserialize_owned_contact(contact_data, payload.user_id)
            except ContactDeserializationError as e:
                raise PermanentOutboxEventProcessingError(str(e)) from e
            incoming.id = owner.contact_id
            # The avatar is served through the link, so it needs one, and an
            # event queued before the merge names the merged-away contact.
            if incoming.photo_url:
                incoming.photo_url = (
                    str(ContactAvatarUrl(owner.contact_id)) if linked else None
                )
            if not fill_empty_fields(incoming, stored, payload.sync_scope):
                return None
            if incoming.tags:
                incoming.tags = await self._resolve_contact_tags(
                    contact_data, user_id=payload.user_id
                )
            return incoming

        try:
            async with self.connection.begin_nested():
                filled = await self.contact_service.modify_contact(
                    owner.contact_id,
                    _fill,
                    self.connection,
                    changed_by=f"{integration_source}_sync",
                    source=_map_provenance(integration_source),
                    user_id=payload.user_id,
                )
                if linked and skip_reason is None:
                    await self.sync_metadata_repo.upsert(
                        user_id=payload.user_id,
                        internal_id=owner.contact_id,
                        integration_source=integration_source,
                        external_id=external_id,
                        version_hash=version_hash,
                        reference_data=reference_data,
                    )
                    await self._record_skipped_addresses(
                        payload, owner.contact_id, skipped_addresses
                    )
        except DuplicateEmailError as e:
            logger.warning(
                "Merged-away record's email belongs to another contact", **outcome
            )
            return {
                "status": "conflict",
                "reason": "duplicate_email",
                "error": str(e),
                **outcome,
            }

        logger.info(
            "Routed a merged-away record to the contact that absorbed it",
            ownership=type(owner).__name__,
            filled=filled is not None,
            **outcome,
        )
        if filled is None:
            return {
                "status": "skipped",
                "reason": skip_reason or "nothing_to_fill",
                **outcome,
            }
        return {"status": "success", **outcome}

    async def _process_contact_updated(self, event: OutboxEvent) -> dict[str, Any]:
        """
        Process a contact update event with SELECT FOR UPDATE locking and idempotency.

        This method implements production-grade resilience patterns:
        1. Acquires exclusive lock on sync metadata using SELECT FOR UPDATE
        2. Checks version hash for idempotency (skip if unchanged)
        3. Updates contact and sync metadata atomically
        """
        event_data: dict[str, Any] = cast(dict[str, Any], event.event_data)
        payload = _parse_contact_sync_payload(event_data)
        integration_source: str = _normalize_integration_source(
            payload.integration_source
        )
        external_id: str = payload.external_id
        contact_data = self._normalize_contact_data(payload.contact_data)

        logger.info(
            "Processing contact update with locking",
            integration_source=integration_source,
            external_id=external_id,
        )

        # Calculate version hash for idempotency check
        # Use integration-provided etag if available, fallback to contact data hash
        new_version_hash = (
            payload.etag
            if payload.etag is not None
            else calculate_contact_version_hash(contact_data)
        )

        # Which contact the record names - an unlocked peek, one statement, so
        # it cannot straddle a merge the way a link read
        # followed by a contact read could. The locks come contact first, then
        # link, the order a contact merge takes them in (both contacts, then
        # it repoints their links): taken the other way round, an inbound
        # update overlapping a merge deadlocks. The link is read again under
        # its lock below and must still name this contact.
        owner = await self.identity_resolver.resolve(
            user_id=payload.user_id,
            integration_source=integration_source,
            external_id=external_id,
        )

        if isinstance(owner, SecondaryLink | Aliased):
            return await self._fill_absorbing_contact(
                owner, str(event.event_type), payload, contact_data
            )
        if isinstance(owner, Unknown):
            # Google's incremental sync emits contact.updated for contacts added
            # remotely after the initial full sync, so the backend may never have
            # seen them. Upsert via the create path instead of erroring; it owns
            # idempotency, email reconciliation, and external-reference creation.
            logger.info(
                "contact.updated for unknown contact - upserting via create path",
                integration_source=integration_source,
                external_id=external_id,
            )
            return await self._process_contact_created(event)
        contact_id = owner.contact_id

        skipped: dict[str, Any] | None = None
        # The link's version as first locked, to tell whether a newer sync
        # landed while a failed write's savepoint had released the lock.
        locked_version: str | None = None
        existing_link: dict[str, Any] | None = None
        existing_reference_data: Any = None

        async def _merge_inbound(stored: Contact) -> Contact | None:
            """The contact to save: the event's fields over ``stored``, read locked.

            Everything the event does not own - fields outside its scope,
            archived values, tags it never synced - comes from ``stored``,
            which is read under the contact's lock, so a local edit committed
            before this event is kept rather than written back over.
            """
            nonlocal skipped, existing_link, existing_reference_data, locked_version

            # Locks the link, second, under the contact's lock - which a merge
            # also needs before it can repoint the link, so it cannot move again.
            sync_metadata = await self._lock_contact_link(
                owner, integration_source, external_id, user_id=payload.user_id
            )
            locked_version = sync_metadata.version_hash

            reason = self._update_skip_reason(
                sync_metadata,
                stored,
                new_version_hash,
                payload.force_apply,
                payload.source_versions,
            )
            if reason is not None:
                logger.info(
                    "Contact update skipped",
                    reason=reason,
                    integration_source=integration_source,
                    external_id=external_id,
                    version_hash=new_version_hash,
                )
                skipped = _skipped_update(reason, integration_source, external_id)
                return None

            try:
                updated_contact_data = _deserialize_owned_contact(
                    contact_data, payload.user_id
                )
            except ContactDeserializationError as e:
                raise PermanentOutboxEventProcessingError(str(e)) from e
            # Preserve the existing contact ID. Its owner is the event's: the
            # lookup above is scoped to it, so another user's contact is never
            # found here.
            updated_contact_data.id = contact_id
            # Before archived values are kept: a cleared list keeps them too.
            if payload.empty_at_source:
                apply_source_deletions(
                    updated_contact_data,
                    payload.empty_at_source,
                    recorded_synced_entries(sync_metadata.reference_data),
                )
            _keep_archived_values(updated_contact_data, stored)

            # Find the existing integration link (canonical sync_metadata store)
            # to carry forward its reference_data (synced_tags/etag).
            existing_link = await self.link_repo.find_link_by_external(
                integration_source=integration_source,
                external_id=external_id,
                user_id=payload.user_id,
            )
            existing_reference_data = (
                existing_link["reference_data"] if existing_link else None
            )

            await self._apply_resolved_tags_to_contact_data(
                contact_data,
                updated_contact_data,
                existing_reference_data,
                stored.tags or [],
                user_id=payload.user_id,
            )
            apply_sync_scope(updated_contact_data, stored, payload.sync_scope)
            return updated_contact_data

        # Update the contact using the contact service
        sync_changed_by = f"{integration_source}_sync"
        provenance_source = _map_provenance(integration_source)
        try:
            # Wrap in a nested transaction (savepoint) so that if the save
            # fails with an IntegrityError (e.g. converted to DuplicateEmailError),
            # the transaction state is cleanly rolled back and unpoisoned.
            async with self.connection.begin_nested():
                updated_contact = await self.contact_service.modify_contact(
                    contact_id,
                    _merge_inbound,
                    self.connection,
                    changed_by=sync_changed_by,
                    source=provenance_source,
                    user_id=payload.user_id,
                )
        except DuplicateEmailError as e:
            logger.warning(
                "Contact update has duplicate email conflict - recording as conflict",
                integration_source=integration_source,
                external_id=external_id,
                error=str(e),
            )
            # Record conflict in sync_metadata so it's visible for resolution.
            # The failed savepoint has been rolled back, so the transaction is
            # healthy again - but the rollback also released the locks taken
            # inside it, so the link is locked and checked afresh: a merge that
            # got in meanwhile may have repointed it, and this write must not
            # point it back - nor, if another sync applied a newer version in
            # the gap, write this older event's state over its success.
            relocked = await self._lock_contact_link(
                owner, integration_source, external_id, user_id=payload.user_id
            )
            if relocked.version_hash != locked_version:
                logger.info(
                    "Duplicate-email conflict not recorded - a newer sync applied",
                    integration_source=integration_source,
                    external_id=external_id,
                )
                return _skipped_update("superseded", integration_source, external_id)
            await self.sync_metadata_repo.upsert(
                user_id=payload.user_id,
                internal_id=contact_id,
                integration_source=integration_source,
                external_id=external_id,
                version_hash=new_version_hash,
                sync_status=SyncStatus.CONFLICT,
                error_message=str(e),
            )
            return {
                "status": "conflict",
                "reason": "duplicate_email",
                "event_type": EVENT_TYPE_CONTACT_UPDATED,
                "integration_source": integration_source,
                "external_id": external_id,
                "error": str(e),
            }
        except ContactNotFoundError as e:
            # The contact the link named is not the owner's to write: gone, or
            # never theirs. If a merge moved the link meanwhile, retrying
            # resolves it again, onto the survivor. If the link still names
            # the same contact, nothing will change on a retry: the create
            # path decides, as for any link with no contact of the owner's.
            current = await self.sync_metadata_repo.find_by_external_id(
                integration_source=integration_source,
                external_id=external_id,
                user_id=payload.user_id,
            )
            if current is not None and current.internal_id not in (None, contact_id):
                raise OutboxEventProcessingError(
                    f"Contact {contact_id} is gone and its {integration_source} "
                    "link moved; retrying resolves it again"
                ) from e
            return await self._process_contact_created(event)
        except OutboxEventProcessingError:
            raise
        except Exception as e:
            raise OutboxEventProcessingError(
                f"Failed to update contact: {str(e)}"
            ) from e

        if updated_contact is None:
            # The event was skipped, decided against the locked contact.
            assert skipped is not None
            return skipped

        # Record what this update imported on the link. Not swallowed: the push
        # merge owns countryless addresses by the recorded fallback, so a stale
        # record could delete ones this pull did not import (#1820). A failure
        # fails the event, which rolls back and is retried.
        await self._update_link_reference_data(
            integration_source,
            external_id,
            user_id=payload.user_id,
            link_exists=existing_link is not None,
            existing_reference_data=existing_reference_data,
            contact_data=contact_data,
            address_fallback_country=payload.address_fallback_country,
            synced_entries=payload.synced_entries,
        )

        # Update sync metadata with new version hash
        # This is done atomically in the same transaction as the contact update
        if updated_contact.id is None:
            raise OutboxEventProcessingError("Updated contact has no ID")

        try:
            await self.sync_metadata_repo.upsert(
                user_id=payload.user_id,
                internal_id=updated_contact.id,
                integration_source=integration_source,
                external_id=external_id,
                version_hash=new_version_hash,
                sync_status=SyncStatus.SUCCESS,
                internal_entity_type="contact",
                external_entity_type="person",
            )
        except IntegrityError:
            # The write ran in a savepoint, so swallowing it would commit the
            # contact with a stale link: a concurrent insert of the owner's own
            # link fails the event to be retried.
            raise
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Failed to update sync metadata",
                contact_id=updated_contact.id,
                integration_source=integration_source,
                external_id=external_id,
                error=str(e),
            )
            # Don't fail the entire operation if sync metadata update fails
            # The contact was updated successfully

        await self._record_skipped_addresses(
            payload, updated_contact.id, payload.skipped_addresses
        )

        logger.info(
            "Successfully updated contact from outbox event",
            contact_id=updated_contact.id,
            integration_source=integration_source,
            external_id=external_id,
            version_hash=new_version_hash,
        )

        return {
            "status": "success",
            "event_type": EVENT_TYPE_CONTACT_UPDATED,
            "contact_id": updated_contact.id,
            "integration_source": integration_source,
            "external_id": external_id,
        }

    async def _record_skipped_addresses(
        self,
        payload: ContactSyncEventData,
        contact_id: int,
        skipped_addresses: Sequence[SkippedAddress],
    ) -> None:
        """Record what this applied import left out of the contact (#1820).

        Replaces the contact's skipped addresses from this record, so one fixed
        at the source clears and a dismissed one that is still skipped stays
        dismissed. Part of the event's unit of work: a failure retries it.
        """
        await self.import_issue_repo.replace(
            user_id=payload.user_id,
            contact_id=contact_id,
            integration_source=_normalize_integration_source(
                payload.integration_source
            ),
            external_id=payload.external_id,
            kind=SKIPPED_ADDRESS,
            issues=[
                (skipped.reason, skipped.model_dump(exclude={"reason"}))
                for skipped in skipped_addresses
            ],
        )

    def _process_sync_completed(self, event: OutboxEvent) -> dict[str, Any]:
        """Process a sync.completed event."""
        event_data: dict[str, Any] = cast(dict[str, Any], event.event_data)
        payload = SyncCompletedEventData.model_validate(event_data)
        integration_source = _normalize_integration_source(payload.integration_source)
        google_account_email = payload.google_account_email
        metrics = payload.metrics

        logger.info(
            "Processing sync completion",
            integration_source=integration_source,
            google_account_email=google_account_email,
            contacts_processed=metrics.get("contacts_processed", 0),
            contacts_created=metrics.get("contacts_created", 0),
            contacts_updated=metrics.get("contacts_updated", 0),
            errors=metrics.get("errors", 0),
        )

        # For sync completion events, we mainly log the metrics
        # In the future, this could update sync status, send notifications, etc.

        return {
            "status": "success",
            "event_type": EVENT_TYPE_SYNC_COMPLETED,
            "integration_source": integration_source,
            "google_account_email": google_account_email,
            "metrics": metrics,
        }
