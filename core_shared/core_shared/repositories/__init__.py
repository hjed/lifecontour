"""
Repositories for shared data access across workers and main application.

This package contains repository classes that provide data access methods
for shared models. These repositories can be used by both the main application
and integration workers.
"""

from core_shared.repositories.calendar_watch_repository import (
    ActiveCalendarChannel,
    CalendarWatchRenewal,
    CalendarWatchRepository,
)
from core_shared.repositories.contact_merged_alias_repository import (
    ContactMergedAliasRepository,
    ContactRecord,
    MergedContactAlias,
)
from core_shared.repositories.contact_push_intent_repository import (
    CREATED_BY_INTENT_KEY,
    ClosedIntent,
    ContactPushIntentRepository,
    KnownCreate,
)
from core_shared.repositories.integration_link_repository import (
    IntegrationLinkRepository,
)
from core_shared.repositories.merged_alias_repository import (
    ExternalRecord,
    MergedAlias,
    MergedAliasRepository,
)
from core_shared.repositories.sync_job_repository import SyncJobRepository
from core_shared.repositories.unmatched_participant_repository import (
    UnmatchedParticipantRepository,
)
from core_shared.repositories.user_settings_reader import UserSettingsReader

__all__ = [
    "ActiveCalendarChannel",
    "CalendarWatchRenewal",
    "CalendarWatchRepository",
    "CREATED_BY_INTENT_KEY",
    "ClosedIntent",
    "ContactMergedAliasRepository",
    "ContactPushIntentRepository",
    "ContactRecord",
    "ExternalRecord",
    "IntegrationLinkRepository",
    "KnownCreate",
    "MergedAlias",
    "MergedAliasRepository",
    "MergedContactAlias",
    "SyncJobRepository",
    "UnmatchedParticipantRepository",
    "UserSettingsReader",
]
