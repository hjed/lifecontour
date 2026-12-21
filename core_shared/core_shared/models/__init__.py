"""
Shared SQLAlchemy models for integration synchronization.

These models are used by both the main application and integration workers
to track synchronization state and external references.
"""

from core_shared.models.base import Base
from core_shared.models.contact_merged_alias import ContactMergedAlias
from core_shared.models.contact_push_intent import ContactPushIntent
from core_shared.models.journal_external_event_link import (
    ExternalEventLinkSyncCapability,
    ExternalEventLinkSyncStatus,
    JournalExternalEventLink,
)
from core_shared.models.journal_merged_alias import JournalMergedAlias
from core_shared.models.outbox import OutboxEvent
from core_shared.models.outbox_events import (
    ContactSyncEventData,
    ImmichAlbumSyncEventData,
    JournalStatusEventData,
    JournalSyncEventData,
    MatchDetectionEventData,
    OutboxEventData,
    SyncCompletedEventData,
    parse_outbox_event_data,
)
from core_shared.models.pending_entity_mapping import PendingEntityMapping
from core_shared.models.route import Route
from core_shared.models.sync_job import SyncJob, SyncJobStatus, SyncType
from core_shared.models.sync_metadata import SyncMetadata, SyncStatus

__all__ = [
    "Base",
    "ContactMergedAlias",
    "ContactPushIntent",
    "ContactSyncEventData",
    "PendingEntityMapping",
    "SyncMetadata",
    "SyncStatus",
    "SyncJob",
    "SyncJobStatus",
    "SyncType",
    "JournalExternalEventLink",
    "JournalMergedAlias",
    "ExternalEventLinkSyncCapability",
    "ExternalEventLinkSyncStatus",
    "ImmichAlbumSyncEventData",
    "JournalStatusEventData",
    "JournalSyncEventData",
    "MatchDetectionEventData",
    "OutboxEvent",
    "OutboxEventData",
    "Route",
    "SyncCompletedEventData",
    "parse_outbox_event_data",
]
