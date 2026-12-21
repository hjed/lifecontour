# Integration Architecture - Lifecontour

This document defines the architecture for external service integrations including Google Contacts, Immich, Strava, Firefly III, and communication platforms.


## Overview

The integration architecture uses an **Isolated Worker Architecture** pattern that provides dependency isolation while maintaining operational simplicity for self-hosted deployment.

### Core Principles

- **Dependency Isolation**: Each integration has isolated dependencies to prevent conflicts
- **Process Isolation**: Background workers can crash/restart independently
- **Domain Separation**: Integrations are cleanly separated from core business logic
- **Operational Simplicity**: Minimal additional infrastructure (just Redis)
- **AI-Friendly**: Each integration is self-contained and focused

## Architecture Pattern

### Integration Domain Structure

```
app/core/integrations/
├── shared/
│   ├── __init__.py
│   ├── base_models.py      # Common sync patterns (SyncMetadata — canonical link store)
│   ├── base_service.py     # Common integration logic
│   ├── task_queue.py       # ARQ setup and configuration
│   └── exceptions.py       # Integration-specific exceptions
├── google/
│   ├── __init__.py
│   ├── models.py           # Google-specific sync metadata
│   ├── service.py          # Business logic for Google Contacts sync
│   ├── api_client.py       # Google API wrapper
│   ├── tasks.py            # ARQ task definitions
│   └── README.md           # Integration-specific documentation
├── immich/
│   ├── __init__.py
│   ├── models.py           # Immich-specific models
│   ├── service.py          # Photo and album sync logic
│   ├── api_client.py       # Immich API wrapper
│   ├── tasks.py            # Background sync tasks
│   └── README.md
├── strava/
│   ├── __init__.py
│   ├── models.py           # Activity sync metadata
│   ├── service.py          # Activity to journal entry logic
│   ├── api_client.py       # Strava API wrapper
│   ├── tasks.py            # Activity sync tasks
│   └── README.md
└── firefly_iii/
    ├── __init__.py
    ├── models.py           # Transaction sync metadata
    ├── service.py          # Transaction linking logic
    ├── api_client.py       # Firefly III API wrapper
    ├── tasks.py            # Transaction sync tasks
    └── README.md
```

### Worker Process Structure

```
integration_workers/
├── google/
│   ├── requirements.txt    # Google-specific dependencies
│   ├── worker.py          # ARQ worker process
│   └── Dockerfile         # Optional: for container isolation
├── immich/
│   ├── requirements.txt   # Immich-specific dependencies
│   └── worker.py
├── strava/
│   ├── requirements.txt            # Strava-specific dependencies
│   ├── worker.py                   # ARQ worker process (webhook event + stream consumer)
│   ├── stream_consumer_tasks.py    # Redis Streams consumer (strava-worker group)
│   ├── strava_auth_service.py      # Token encryption/refresh for Strava OAuth
│   ├── strava_settings.py          # Worker-specific Pydantic settings
│   └── Dockerfile                  # Container isolation
└── firefly_iii/
    ├── requirements.txt   # Firefly III-specific dependencies
    └── worker.py
```

## Shared Code Strategy

### Core Shared Package

**Critical Implementation Detail**: All workers and the main application share code through a dedicated `core_shared` Python package.

#### Package Structure
```
core_shared/
├── pyproject.toml          # Minimal dependencies (SQLAlchemy, Pydantic)
├── core_shared/
│   ├── __init__.py
│   ├── models/             # SQLAlchemy models
│   │   ├── __init__.py
│   │   ├── contact.py      # Contact, ContactMethod, etc.
│   │   ├── sync_metadata.py # SyncMetadata (canonical integration link store)
│   │   └── base.py         # Base model classes
│   ├── database/           # Database session management
│   │   ├── __init__.py
│   │   ├── engine.py       # Engine and session factory
│   │   └── connection.py   # Connection pooling patterns
│   └── exceptions/         # Shared exception classes
│       ├── __init__.py
│       └── integration.py  # Integration-specific exceptions
```

#### Installation Pattern
- **Main App**: `pip install -e ../core_shared` in `pyproject.toml`
- **Workers**: `pip install -e ../core_shared` in `requirements.txt`
- **Docker**: Copy and install shared package in all containers

#### Benefits
- **Explicit Boundaries**: Only intentionally shared code is accessible
- **Dependency Safety**: Shared package declares its own minimal dependencies
- **Version Control**: Changes to shared models are explicit and testable
- **Import Safety**: Prevents accidental imports of core services

### Database Connection Management

#### Session-Per-Task Pattern
**Critical for Worker Efficiency**: Each worker uses connection pooling with session-per-task.

```python
# In core_shared/database/engine.py
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

def create_session_factory(database_url: str):
    engine = create_engine(database_url, pool_size=5, max_overflow=10)
    return sessionmaker(bind=engine)

# In worker.py
from core_shared.database import create_session_factory

session_factory = create_session_factory(DATABASE_URL)

async def sync_task(external_id: str):
    with session_factory() as session:
        # All database operations use this session
        # Session automatically returned to pool on exit
        pass
```

## Core Components

### 1. Shared Models (core_shared package)

The `core_shared` package contains SQLAlchemy models and utilities used across the main application and integration workers.

#### SyncMetadata
Tracks synchronization state between external systems and internal entities:

```python
from core_shared import SyncMetadata, SyncStatus

class SyncMetadata(Base):
    user_id: str                   # Owner of the linked entity; part of the link key
    internal_id: Optional[int]     # FK to internal entity (int); null when UUID-keyed
    internal_uuid: Optional[str]   # FK to internal entity (UUID, e.g. Snipe-IT)
    integration_source: str        # 'google', 'immich', etc.
    external_id: str              # External system's ID
    last_synced_at: datetime
    version_hash: str             # SHA-256 hash for change detection
    sync_status: str              # SUCCESS, FAILED, IN_PROGRESS, PENDING
    error_message: Optional[str]  # Last error if failed
    retry_count: int              # Number of retry attempts
    reference_data: Optional[str]      # Link metadata as JSON (e.g. album fields)
    internal_entity_type: Optional[str]  # 'contact', 'journal', 'gear_item'
    external_entity_type: Optional[str]  # 'person', 'album', 'activity'
```

#### Link Storage Consolidation (canonical link store)

Integration entity links were historically tracked in **two overlapping tables** —
`external_references` (read by the backend contact dedup/idempotency paths) and
`sync_metadata` (maintained by every integration worker for change detection,
concurrency and status). Because no writer kept both consistent, Immich-origin
(email-less) contacts could be duplicated when re-imported by Google sync.

`sync_metadata` is now the **single canonical store for all integration entity
links**, absorbing the fields `external_references` uniquely provided
(`reference_data`, and explicit `internal_entity_type` / `external_entity_type`).
**`external_references` has been dropped (Phase 5 complete); `sync_metadata` is the
sole link store.** See
[Iteration 15: Integration Link Consolidation](../tasks/iteration-15-integration-link-consolidation.md)
for the migration history (schema → dual-write + backfill → move reads → stop writing
`external_references` → drop + dedupe).

**Earlier transition state (dual-write).** During Phases 2–3 the consolidation
dual-wrote: every path that wrote `external_references` also wrote the paired
`sync_metadata` link in the same unit of work, so the canonical store stayed complete
and current while reads moved over.

A one-off, idempotent migration
(`0091_backfill_sync_metadata_from_external_references`) backfills rows that predate
dual-write: it upserts the matching `sync_metadata` link for every
`external_references` row (copying `reference_data` and entity types), preserving the
existing `internal_id` / `version_hash` and giving backfilled-only rows
`version_hash = ''` so the next sync re-validates. Where `external_references` holds
duplicate `(external_system, external_entity_id)` rows (which `sync_metadata`'s unique
key disallows), a deterministic winner is chosen and the losers are logged to the
temporary `link_backfill_quarantine` audit table for later reconciliation — nothing is
silently dropped.

**Reads now key on `sync_metadata` (Phase 3 complete).** With dual-write + backfill
guaranteeing the canonical store is complete and current, every integration-link
*reader* resolves links from `sync_metadata` via the shared
`IntegrationLinkRepository` (`find_link_by_external` / `find_internal_by_external` /
`find_external_by_internal`, `contact_external_ids`, plus the Immich
`get_contact_ids_by_immich_person_ids` helper):

- The inbound consumer's idempotency (`contact.created`) and contact lookup
  (`contact.updated`) read `sync_metadata`, so a Google re-import of an email-less
  Immich contact resolves the existing link and **updates rather than duplicates** it —
  this is the fix for the duplication loop.
- The contacts external-links API/MCP, the Immich worker's create-vs-update decision and
  outbound link lookup, the album display reads (`reference_data` from `sync_metadata`),
  and the contact-merge collision detection all read `sync_metadata`.

**Writes consolidated onto `sync_metadata` (Phase 4 complete).** The old half of the
dual-write has been removed: every writer now persists the canonical link (plus
`reference_data` and entity types) to `sync_metadata` **only** — nothing writes
`external_references` anymore:

- The inbound contact create/update paths write the link and its `reference_data`
  (`resource_name`/`etag`/`synced_tags`/`address_fallback_country`/
  `synced_entries`/`pending_import`) onto
  `sync_metadata` (the `synced_tags`/`etag` read/write moved here too, via
  `SyncMetadataRepository.update_reference_data`). `address_fallback_country`
  is the country the last *applied* pull gave addresses with none (#1820); a
  skipped event leaves it alone, and the Google push merge owns a countryless
  address only when that record says it was imported
  (`core_shared.models.sync_metadata.recorded_address_fallback`).
  `synced_entries` and `pending_import` are the synced base and its marker,
  below; `superseded_versions` and `merged_source_versions`, written by the
  push, mark the pulls it outdated.
- `SyncMetadataRepository.upsert_contact_link` (manual Immich linking) and
  `repoint_contact_links` (contact merge) write the link here. A contact merge keeps
  every link: see
  [Primary and Secondary Contact Links](#primary-and-secondary-contact-links).
- `SyncMetadataRepository.repoint_journal_links` does the same for journal merge.
  The table has no `ON DELETE CASCADE`, so a merge must move or remove the
  deleted source's rows rather than leave orphans that still look resolvable.
  Links for a service the target lacks always carry over; on a same-service
  collision the mode decides. An **additive fitness merge** re-points the
  source's row too, so one journal ends up linked to **several** Strava
  activities — the unique key is `(user_id, integration_source, external_id)`,
  not `internal_id`, so many rows may share one journal. Any other journal merge keeps the
  target's link and deletes the source's; the source's record
  is then kept as a [merged alias](#merged-aliases-a-sync-never-undoes-a-merge). This is why
  the Strava worker resolves journals through `sync_metadata` rather than
  `journal_fitness_data.strava_activity_id`, which holds only one id: see
  [Strava Integration → Fitness merge modes](../journal-system-specification.md#strava-integration).
- The Immich worker's name-match auto-link writes only `sync_metadata`.
- `AlbumSyncReadRepository.upsert_link` is the single writer of the album
  `sync_metadata` row (carrying `version_hash` + `reference_data` + the
  merge-protection anchor on `updated_at`); `find_link` and `delete` key on
  `sync_metadata`. Owning `updated_at` in `upsert_link` (rather than via a separate
  generic upsert that would unconditionally bump it) keeps the anchor meaningful on the
  consolidated store.

**`external_references` dropped (Phase 5 complete).** The table, its indexes, and the
temporary `link_backfill_quarantine` audit table were dropped
(`0093_drop_external_references`) after a data migration
(`0092_dedupe_bug_created_contacts`) merged the bug-created duplicate contacts and
reconciled orphaned links. The `ExternalReference` model, `ExternalReferenceService`
and `ExternalReferenceRepository` are deleted; their live link operations were
relocated to `SyncMetadataRepository` (`upsert_contact_link`, `repoint_contact_links`,
returning `IntegrationLinkCollision`), `IntegrationLinkRepository`
(`find_contact_with_birthday`) and `SqlContactRepository` (`contact_exists`).

**The link store is per-user (ITER20-004 Phases 14–15).** `sync_metadata.user_id`
(`NOT NULL`) records the owner of the linked entity, and the canonical link key is
**`(user_id, integration_source, external_id)`** — the unique index
`uq_sync_metadata_user_source_external`. Two users may each link the same external
id: Snipe-IT ids are per instance, so two users' instances hand out the same asset
and maintenance ids, and two users can link one Google or Immich person.

- **Writers** — the backend's `SyncMetadataRepository.upsert` /
  `upsert_contact_link` / `link_journal_if_unlinked`, `AlbumSyncReadRepository.upsert_link`,
  and the Google, Immich and Snipe-IT workers' inserts — stamp the owner and conflict
  on the per-user key. A second user's write for the same external id is that
  user's own row; nothing re-points or refuses it. A backend link write runs in a
  savepoint (`execute_link_write`), so the `IntegrityError` a concurrent insert of
  the same owner's link can raise (`ON CONFLICT` is race-safe only on its arbiter)
  leaves the caller's unit of work usable, and is re-raised for a retry.
- **Lookups, updates and deletes** take the owner. A statement that matches a link
  by its external id (`=`, `= ANY`, `LIKE`, a join, a `NOT EXISTS`) and every
  `UPDATE` / `DELETE` on `sync_metadata` filters `user_id = :user_id`:
  `SyncMetadataRepository.find_by_external_id` / `find_and_lock` /
  `update_reference_data` / the contact and journal merge repoints,
  `IntegrationLinkRepository.find_link_by_external` /
  `get_contact_ids_by_immich_person_ids`, `AlbumSyncReadRepository.find_link` /
  `delete`, `ContactRepository.find_by_external_reference`, and every worker
  statement. The owner is the event's (`payload.user_id`, or
  `journal_data["user_id"]` on album and Snipe-IT maintenance events, which fail
  when it is missing), the acting user's (REST, MCP, merges) or the sync job's.
- **A lookup keyed only by an internal id** (a contact, journal or gear item id), or
  joined through an owner-scoped entity (`journals.user_id`, `contacts.user_id`),
  needs no owner filter: the link is a child row of an aggregate the caller has
  already proven is the user's.

Migration `0126_add_user_id_to_sync_metadata` added the column and backfilled every
row from the entity it points at: a contact link from `contacts.user_id`
(`internal_id`), a journal link from `journals.user_id` (`internal_id`, or the
journal id stored as text in `internal_uuid` by Snipe-IT), a gear link from
`gear_items.user_id` (`internal_uuid`). A row without `internal_entity_type` — older
rows, and every row the Snipe-IT worker writes — is typed by its
`integration_source`. A row no entity owns (it names none, or one since deleted) is
logged and given the site's one owner (`app.migrations.sync_metadata_owner`, using
`app.migrations.owner_derivation`; `-x sync_metadata_owner=<id>` overrides).
Migration `0130_sync_metadata_user_scoped_unique_key` re-ran that assignment over
rows a not-yet-deployed writer left unowned, made the column `NOT NULL`, and dropped
the global `(integration_source, external_id)` index; its downgrade refuses while
two owners hold one external id.

Links are keyed by calendar, not owner: `journal_external_event_links` is unique on
`(calendar_id, external_event_id)`. An integration with no calendars of its own
(Strava, Snipe-IT) therefore never shares a synthetic calendar between users: one
shared calendar is owned by whoever synced first, hidden from everyone else, and a
cross-user key wherever ids are not globally unique. Each user's records are linked on
their own calendar, `synthetic_calendar_id(SyntheticCalendar.<X>, user_id)` in
`core_shared.integration_constants` (`uuid5(NAMESPACE_URL, "{namespace}:{user_id}")`).
A `SyntheticCalendar` value is a uuid5 namespace, not the event's
`integration_source` (`snipeit:maintenance` vs `snipeit_maintenance`), and is never
changed once used. The processor creates the calendar on the first event naming it,
owned by that event's user (`_ensure_calendar_exists`), and refuses an event naming a
calendar another user owns. Migrations `0138` (Snipe-IT, #1510) and `0142` (Strava,
#1856) moved each owner's rows off the old shared calendars, using
`app.migrations.synthetic_calendar_scoping`.

#### Merged Aliases: a Sync Never Undoes a Merge

A journal merge deletes the source journal, and every external link the target
cannot take over goes with it. `journal_external_event_links` holds one link per
journal **per calendar**, so a second event in a calendar the target is already
linked in has nowhere to go (Google, and Snipe-IT's and Strava's synthetic
calendars); a `replace` fitness merge deletes the rival Strava activity or Immich
album. A record that loses its link is one the next sync has never seen, so it was
imported again as a new journal: the merge undone by the sync.

The merge now keeps every such record as a **merged alias** of the survivor
(`journal_merged_aliases`, migration `0132`). An alias is recognition only: nothing
is ever pushed to it, and it is a table of its own so no outbound path, which reads
links, can reach it.

- **What counts.** Every `JournalLinkStore` in `JOURNAL_LINK_SOURCES`
  (`backend/app/core/integrations/link_sources.py`) declares a required
  `alias_policy`: `INBOUND` for records imported *from* the source, `NOT_ALIASABLE`
  for records pushed *to* it (Snipe-IT assets, check-outs and pushed maintenance:
  the source journal's own deletion undoes those upstream).
- **How the merge finds them.** `merge_journals` reads the source's records from
  every `INBOUND` store (`SqlExternalRecordRepository`) before anything moves, and,
  after the type-data merge, records each one the target does not hold as an alias.
  The source's own aliases move to the target. The merge never needs to know *why*
  a link was lost, so a store is covered as soon as it is registered.
- **One writer, one lookup.** `MergedAliasRepository` (`core_shared`) is the only code
  that writes the table and the only way to ask "did a merge absorb this record?". Two
  read-only joins also read it: the `MERGED_ALIAS` link stores (see below) and the
  deletion identifiers in `JournalService.delete_journal`. `core_shared.merged_alias_keys` maps the names a payload
  uses (`google`, `strava:<id>`) onto the link store's (`google_calendar`, `<id>`),
  so a worker asks in its own terms. A lookup matches on the record's id, then on
  its cross-calendar `external_identity` **from any calendar**.
- **Enforced where journals are created.** `JournalOutboxEventProcessor` (created,
  update-without-link, an update queued for the absorbed journal) and
  `ImmichAlbumOutboxEventProcessor._apply_create` skip an aliased record with
  `reason="merged_alias"`: no journal, no link written to the survivor (the link
  upsert would overwrite the survivor's own event), no edit. The workers' own checks
  are advisory, because a merge can land between a worker's read and this write.
- **Workers skip them too.** After their own lookup misses, the Google
  (`InboundSyncAction.SKIP_MERGED`), Snipe-IT, Strava and Immich workers ask
  `MergedAliasRepository.find_alias` and skip an aliased record, counting it
  (`events_skipped_merged`, `skipped_merged`), so a full sync does not send a create
  for every record a merge ever absorbed.
- **Read back as the survivor's.** The alias table is registered as a
  `MERGED_ALIAS` store on each source with inbound stores, so
  `get_journal_by_external_id` resolves an absorbed record, and a journal's
  `external_links` list its aliases.
- **Deleted with the survivor.** `JournalDeleted.external_identifiers` includes
  every alias with a calendar, filed exactly like a link, so the Google and Snipe-IT
  workers delete the absorbed record upstream too. Strava and Immich deletions do
  not reach upstream for the journal's own record either.
- **Guarded for new integrations.**
  `backend/tests/integration/core/integrations/test_merged_alias_guard.py` runs once
  per registered source: merge two journals in `replace` mode, replay the absorbed
  record in the worker's payload shape, and delete the survivor. A source added to
  the registry fails it until it has a seeder there or is listed as outbound-only.

Known limits: a Google "this and following" edit mints new event ids (and usually a
new iCalUID), so those instances are not recognised; and an absorbed event the app
itself created stays in Google, un-updated, until the merged journal is deleted.

#### Primary and Secondary Contact Links

A contact can hold several links from one source, because a merge can leave it with
its own link and the merged-away contact's. `sync_metadata.merged_from_contact_id`
tells them apart:

- **NULL is the primary link.** Every push goes to it, and every per-contact read
  returns it: the Google push selection and link read, the Immich push
  (`IntegrationLinkRepository.find_external_by_internal`) and the avatar, which
  moves on to the next link when Immich has no thumbnail for the first.
- **A value is a secondary link**, moved in from that merged-away contact. It keeps
  the record recognisable, and nothing is pushed to it while the contact has a
  primary.
- **With no primary left, the oldest secondary stands in.** A contact holding any link
  never reads as unlinked, so no push creates a second remote person for it. Every
  reader orders by `PRIMARY_LINK_FIRST` (`core_shared.models.sync_metadata`), never by
  `id` alone: a moved row is often the older one.
- **A secondary whose Google person is gone (404) is dropped**, and the push goes to
  the contact's next link. Only a primary, or the contact's last link, is recreated;
  the recreated link becomes the primary.

`contact_merged_aliases` records every external record a merge absorbed, and keeps it
after the link row is deleted. `ContactMergedAliasRepository` is the only code that
writes it; reads go through it or the resolver below. Like the journal aliases above, it
is recognition only.

**What a merge writes.** `SyncMetadataRepository.repoint_contact_links` moves every link
of the merged-away contact in the merge transaction. A link clashing with a primary link
the survivor already has becomes secondary and is listed in
`ContactMerged.external_collisions`; any other link keeps its standing, so a primary
arriving at a contact that holds only secondaries stays primary. Every moved record also
gets a merged alias, and the aliases the merged-away contact held move with it, so a
chain of merges leaves the last contact answering for them all.

**Clearing up in Google.** The worker's `ContactMerged` handler deletes each clashing
person and drops its link only once Google confirms, or answers 404, in every account the
owner has connected: a link does not record which account holds the person. If every delivery of
the event fails, the next contacts sync retries whatever secondary links still sit beside
a primary. Deleting a contact deletes every Google person it is linked to. The pull skips
people Google reports as deleted (`metadata.deleted`): they carry no fields, so one would
import as a contact called "Unknown", and a contact deleted only in Google stays in the
Journal.

**One check before any contact is created.** Every inbound path asks
`ContactIdentityResolver` (`core_shared.contact_identity`) who answers for a record:

| Answer | Meaning | What the event may do |
|---|---|---|
| `PrimaryLink` | the contact's own record, or the secondary standing in for it | apply in full, within its sync scope |
| `SecondaryLink` | moved in by a merge, still linked | fill the contact's empty fields only |
| `Aliased` | absorbed by a merge, link since removed | fill the contact's empty fields only; no link is written |
| `Unknown` | no contact answers for it | match by email or name, else create |

- The backend's `OutboxEventProcessor` is where this is enforced, for `contact.created`
  and `contact.updated` alike. The Google and Immich workers ask too, so they send an
  update rather than a create, and Immich never name-matches a person a merge absorbed.
- `fill_empty_fields` decides what "empty" means. The Journal's values win: a name is one
  value and is never completed from another record, a list is filled only when the contact
  has none, and a date only for a type it lacks. With nothing to add, the contact is not
  written, so no push follows.

**A person is created in Google at most once.** Google cannot be asked to ignore a repeated
create, and creating a person cannot share a transaction with saving its link. So
`create_person_once` (`integration_workers/google/person_creation.py`), the only caller of
`create_contact`, commits a `contact_push_intents` row first and closes it in the commit
that saves the link. The row records what the create sent: the contact's version and its
entries. While it is open no other push creates that contact. A closed row stays, as the
record of the create:

| What happens to the create | The intent | The next push |
|---|---|---|
| Google refuses it (4xx), or sign-in fails before it is sent | closed | creates |
| The link or its commit fails, and the new person is deleted again | closed | creates |
| The response is lost, Google returns 5xx, the worker stops, or that delete fails | stays, for 24 hours | skips the contact |
| The contact is deleted or merged away meanwhile | stays open for good | the new person is deleted |

Closing an intent locks its contact first, as a merge or a deletion does. So a contact
cannot be merged away or deleted between the moment its link is saved and the commit, which
would leave the link on a contact that no longer exists.

**The pull settles what an interrupted create left behind.** Each created person carries its
intent's random id in `clientData`, which users never see. For the people no contact answers
for, the pull reads `clientData` with one `people.getBatchGet` call per page, and fails if
Google could not read any of them. It is not in the listing's `personFields`, because Google
rejects a sync token issued for different fields. Then, for a person whose id this database
remembers, open or closed:

| The contact it was created for | What the pull does |
|---|---|
| has no Google link, and the create is unfinished | links the person, recorded as the create sent it: edits made since, here or in Google, are still owed to the other side, and the person is applied as an update unless the contact was edited |
| has no Google link, and the create finished | deletes the person: the link it saved was removed since |
| is linked to another person that still exists | deletes the person: one create made both, as when the HTTP library resends a dropped request |
| is linked to a person Google no longer has | moves the link to this one, as after merging people in Google |
| was deleted | deletes the person, and any other from the same create that turns up later |

A person with any other id, or several, is imported like one created in Google. A second
installation, or a database restored from a backup, therefore never deletes people it does
not remember. A failed deletion fails the sync, which keeps its sync token and tries again.

The link is read again once the intent is held, because the push lock ends with each commit:
a push that finished in between leaves only its link to show for it.

**Deploy order.** The Google and Immich workers read `merged_from_contact_id`, and the Google
worker writes `contact_push_intents`, so deploy
the backend (which runs migrations 0151 to 0154 at startup) with or before them, ideally with the
workers waiting on a healthy backend. A worker that starts first fails its contact
queries until the column exists; nothing is lost, because a failed stream event is
redelivered after a minute (up to five times) and the next cron push picks up the rest.

#### Contact Sync Events Name the Owner

`contact.created` / `contact.updated` events (`ContactSyncEventData`, built by
`OutboxEvent.create_contact_sync_event`) carry the owning user twice: top-level
`event_data.user_id`, and `event_data.contact_data.user_id` from the serialized
`Contact` entity. The worker stamps the user it is syncing for — the Google sync
job's `user_id` (passed to `GoogleContactTransformer`), and `ImmichSyncService`'s
own `user_id`. The top-level field is required (`ContactSyncEventData.user_id`,
non-empty) and is the one the backend reads:

- **No owner, no contact.** `OutboxEventProcessor` fails a contact sync event that
  names no owner with `PermanentOutboxEventProcessingError` ("contact sync event
  names no owner") rather than guess one; so does any other payload that fails
  validation. The stream layer does not yet treat that error specially: like any
  failure it stays pending and is dead-lettered after `max_delivery_count`
  deliveries.
- **A new contact is the event owner's.** The processor builds the inbound
  contact with the top-level `user_id`, whatever `contact_data` carries;
  `deserialize_contact` itself refuses a payload without an owner.
- **The processor acts as the event's owner.** Every contact lookup it makes —
  the external reference on `contact.updated`, email reconciliation on
  `contact.created`, the re-read of the stored contact — is owner-scoped to the
  event's `user_id`, so it only ever updates or reconciles that user's
  contacts. Its links are that user's too ([the per-user link
  store](#link-storage-consolidation-canonical-link-store)), so two users syncing the same external
  contact each get their own contact.

The other direction carries the owner too. Every contact domain event that workers push
(`CONTACT_PUSH_EVENT_TYPES`: the lifecycle events, `ContactMerged`, tag membership, methods,
addresses, notes and important dates) names the contact's owner in `event_data.user_id`. The
publishing service takes it from the contact it has already loaded; a merge names the survivor's
owner. A registry test (`test_contact_event_type_registry.py`) fails if a pushed event is
declared without it.

Outbound pushes go to that owner only:

- **Event pushes.** The Google and Immich `process_contact_event` read only the owner's
  credentials (`user_google_auth` / `user_immich_auth` `WHERE user_id = :user_id`) and push to
  those accounts; another user's connected account is never written. An owner with no account
  for that integration gets no push (Google skips the event; Immich reports a skipped result).
- **No owner, no push.** An event that names no owner is acknowledged as
  `{"status": "skipped", "reason": "no_owner"}` with a warning (the Snipe-IT rule), before any
  database work. It is never fanned out to every connected account.
- **Merges.** Google's `ContactMerged` handler is scoped the same way: it deletes the merged-away
  source's remote contact only in the owner's account(s) — the one destructive outbound call.
  Immich has no remote delete and does not consume the event: the merged-away person stays
  linked to the surviving contact as a secondary link.
- **Tag renames and deletes.** `TagUpdated` / `TagDeleted` carry the tag's owner, and Google
  `process_tag_event` renames or deletes the contact group only in that owner's account(s); an
  event without an owner is skipped as above. Contact tags are per user, so another user's group
  of the same name is a different group. Inbound, a Google group name resolves (or is created)
  among the event owner's tags only.
- **Per-user reads.** The Google push before each account's pull reads that account's user's
  contacts only (`find_contacts_to_push(session, user_id=…)`), and the Immich name-match
  auto-link considers only the syncing user's contacts as candidates.

### 2. Task Queue System

**Technology**: ARQ (asyncio-based, Redis-backed)
**Infrastructure**: Single Redis container

#### Task Types
- **Sync Tasks**: Periodic synchronization with external services
- **Webhook Tasks**: Process incoming webhooks from external services
- **Cleanup Tasks**: Maintenance and cleanup operations

#### Task Scheduling

Integration workers support three types of task scheduling:

##### 1. Periodic Scheduling (Automated Syncs)
Uses ARQ's `cron_jobs` feature for automatic, scheduled synchronization:

```python
from arq.cron import cron

class GoogleWorkerSettings:
    functions = [sync_google_contacts, push_local_contacts_to_google]

    # Periodic sync configuration
    cron_jobs = [
        # Sync every 6 hours at :00 minutes
        cron(sync_google_contacts, hour={0, 6, 12, 18}, minute=0),

        # Alternative: Daily sync at 2 AM
        # cron(sync_google_contacts, hour=2, minute=0),

        # Alternative: Hourly sync
        # cron(sync_google_contacts, minute=0),
    ]

    # ... other settings ...
```

**Configuration Options:**
- `minute`: 0-59 or set of minutes (e.g., `{0, 15, 30, 45}`)
- `hour`: 0-23 or set of hours (e.g., `{0, 6, 12, 18}`)
- `day`: 1-31 or set of days
- `month`: 1-12 or set of months
- `weekday`: 0-6 (Monday=0) or set of weekdays

**Environment-Based Configuration:**
```python
# In worker settings
import os

class WorkerSettings(BaseSettings):
    sync_interval_hours: int = Field(
        default=6,
        description="Hours between automatic syncs"
    )

class GoogleWorkerSettings:
    # Generate cron schedule from environment variable
    cron_jobs = [
        cron(
            sync_google_contacts,
            hour=set(range(0, 24, settings.sync_interval_hours)),
            minute=0
        )
    ] if os.getenv('ENABLE_PERIODIC_SYNC', 'false').lower() == 'true' else []
```

##### 2. Event-Driven Scheduling
Triggered by domain events from the main application:

```python
# In main application - triggered by user actions
async def on_contact_updated(contact_id: UUID):
    """Push local contact changes to Google."""
    await task_queue.enqueue_job(
        'push_local_contacts_to_google',
        contact_id=contact_id
    )
```

##### 3. Manual Scheduling
User-initiated sync operations via API endpoints:

```python
# In API controller
@router.post("/integrations/google/contacts/sync")
async def trigger_sync(
    user: SessionUser,
    task_queue_service: TaskQueueService
):
    """Manually trigger Google Contacts sync."""
    job_id = await task_queue_service.enqueue_google_sync(
        google_account_email=user.email,
        user_id=user.id,
        sync_type="smart"
    )
    # JSON:API response (camelCase attributes)
    return {
        "data": {
            "id": job_id,
            "type": "sync-job",
            "attributes": {"status": "queued", "syncType": "smart"},
        }
    }
```

#### Non-Blocking Fan-Outs and Reconciliation

Orchestrator (fan-out) jobs split a large sync into many child batch jobs. Rather than
**blocking** on `asyncio.gather(*[job.result()])` — which holds an ARQ worker slot for the whole
fan-out and relies on a brittle hard-coded timeout — orchestrators dispatch their children and
return immediately. Parent completion is decided out-of-band by a shared reconciliation job.

**Data model** (`core_shared/models/sync_job.py`):

- `SyncJobStatus.IN_PROGRESS` — a parent that has dispatched its children and is awaiting them
  (distinct from `RUNNING`, which means a job is actively executing on a worker).
- `sync_jobs.parent_job_id` — self-referencing link from a child to its orchestrator (`NULL` for
  top-level jobs).
- `expected_children`, `completed_children`, `failed_children` — child counters on the parent.

**Enqueueing a tracked job:** every job with a `sync_jobs` row — backend-triggered syncs
(`TaskQueueService.enqueue_*`) and worker periodic syncs alike — is queued through
`core_shared.tracked_enqueue.enqueue_tracked_job`. It commits the `queued` row under a
pre-generated id, then enqueues with that `_job_id`, and fails the row if the job is not queued.
An orchestrator that runs at once therefore always finds its parent row, so its status updates
match and its children satisfy the `parent_job_id` foreign key; queueing first would leave a late
row `queued` for ever, since the reconciler only scans `IN_PROGRESS` parents.

**A sync that left something behind.** A Google contacts or calendar sync whose single contacts,
events or calendars failed still completes, and records what it could not do in its row's
`error_message` ("3 contacts could not be sent to Google"). The sync history shows that message,
and the Google `sync_summary` counts such a sync in both `sync_count` and `error_count`
(`SyncJobRepository.summarise`), so a contact Google rejects on every sync stays visible.

**Non-blocking lifecycle:**

1. The orchestrator persists a `sync_jobs` row per child linked via `parent_job_id`, records
   `expected_children`, marks itself `IN_PROGRESS` (or `COMPLETED` when there is nothing to fan
   out), commits, and only then enqueues the children and returns
   (`core_shared.fanout.persist_fanout_children`). Immich, Strava and Snipe-IT use this pattern.
2. Each child, on completion, updates its own row and atomically increments the parent's
   `completed_children` / `failed_children` counter.
3. A periodic **reconciliation job** finalises the parent.

**Reconciliation job** (`core_shared/sync_reconciliation.py`):

`reconcile_in_progress_parents(ctx)` scans every `IN_PROGRESS` parent
(`SyncJobRepository.list_in_progress_parents()`) and transitions each based on the **actual child
rows** (`aggregate_children` is authoritative; the parent's counters are only a fast path, so a
missed increment cannot strand a parent):

- All expected children present and completed → `COMPLETED`.
- Any child failed or was cancelled (fail-if-any policy; a cancelled child is
  terminal-but-unsuccessful) → `FAILED`, with a failure summary on the parent.
- Children that have not progressed within `reconciliation_stale_after_seconds`
  (a `BaseWorkerSettings` field, default 30 min) → `FAILED` (stuck/timeout), rather than left
  `IN_PROGRESS` forever. Staleness is measured from the parent's `updated_at`, which bumps on each
  child counter increment.

The pure decision rules live in `decide_parent_outcome(...)` for unit testing; `reconcile_parents`
drives the repository loop; `reconcile_in_progress_parents` is the ARQ entry point (opens a session,
reconciles, commits). It is a safe no-op when no `IN_PROGRESS` parents exist.

**Scheduling.** Any worker that uses fan-outs registers the reconciler on a frequent cron via the
shared helper, far more often than the hourly periodic-sync cadence:

```python
from core_shared import generate_reconciliation_cron, reconcile_in_progress_parents

class WorkerSettings(SharedARQWorkerSettings, WorkerSettingsBase):
    functions = [reconcile_in_progress_parents, ...]
    # Reconcile in-progress fan-out parents every 5 minutes.
    cron_jobs = generate_reconciliation_cron(reconcile_in_progress_parents)
```

### 3. Integration Services

Each integration implements a common interface:

```python
class BaseIntegrationService(Protocol):
    async def authenticate(self) -> bool
    async def sync_data(self, user_id: UUID) -> SyncResult
    async def handle_webhook(self, payload: dict) -> None
    async def get_sync_status(self, user_id: UUID) -> SyncStatus
```

## Worker Design Patterns

### Mandatory Idempotency

**Critical Requirement**: Every worker task MUST be idempotent to handle retries safely.

#### Idempotency Pattern
```python
async def sync_external_entity(user_id: str, external_id: str, integration_source: str):
    with session_factory() as session:
        # 1. Check if work is already done
        existing = session.query(SyncMetadata).filter_by(
            user_id=user_id,  # links are per owner
            integration_source=integration_source,
            external_id=external_id
        ).first()

        # 2. Calculate current version hash
        current_hash = calculate_version_hash(external_data)

        # 3. Skip if already synced with same version
        if existing and existing.version_hash == current_hash:
            logger.info(f"Skipping {external_id}, already synced")
            return

        # 4. Perform sync work
        # ... sync logic here ...

        # 5. Update sync metadata
        if existing:
            existing.version_hash = current_hash
            existing.last_synced_at = datetime.utcnow()
        else:
            session.add(SyncMetadata(user_id=user_id, ...))
        session.commit()
```

### Dead Letter Queue (DLQ) Strategy

**Critical for Operational Safety**: Handle persistent task failures without blocking the queue.

#### ARQ Configuration
```python
# In worker.py
from arq import create_pool
from arq.connections import RedisSettings

async def startup(ctx):
    ctx['redis'] = await create_pool(RedisSettings())

async def shutdown(ctx):
    await ctx['redis'].close()

class WorkerSettings:
    functions = [sync_task]
    on_startup = startup
    on_shutdown = shutdown

    # DLQ Configuration
    max_tries = 5                    # Retry failed tasks 5 times
    retry_delay = 60                 # Wait 60 seconds between retries
    keep_result = 3600               # Keep results for 1 hour

    # Failed tasks go to DLQ after max_tries
    job_timeout = 300                # 5 minute timeout per task
```

#### DLQ Monitoring
- Failed tasks after max_tries are moved to `arq:dlq` queue
- Monitor DLQ depth for operational alerts
- Manual inspection and reprocessing of poison pill tasks
- Prevents single bad task from blocking entire integration

## Integration Patterns

### 1. Two-Way Sync (Google Contacts)

**Challenge**: Conflict resolution and data consistency
**Solution**: Last-write-wins with version hashing

**Process**:
1. Fetch all contacts from Google
2. Compare version hashes with stored metadata
3. Determine which side has newer data
4. Update the stale side and record new hash
5. Handle conflicts with user-defined rules

### Archived contact values

A contact's archived emails, phones and addresses (`is_archived`) are kept for
reference and matching but are never synced out:

- **Outbound (Google worker):** `_transform_contact_methods` and
  `_transform_addresses` leave archived rows out of the Person payload. The
  payload replaces Google's lists whole, so archiving a value that was already
  synced removes it from Google on the next push — the archive `touch`es the
  contact, which queues that push.
- **Inbound (`OutboxEventProcessor`):** a provider's whole-list payload never
  holds archived values, so both the `contact.updated` path and the
  reconcile-by-email branch of `contact.created` pass it through
  `keep_archived` before saving. Archived rows are kept under their ids; an
  incoming value matching an archived one (emails case-insensitively, phones on
  their digits, addresses on every line) restores that row rather than adding a
  second one — the provider holding it again means it is back in use.

### Contact sync scope (field ownership)

A contact sync event carries the whole serialized contact, but a source only
knows part of it, and `ContactRepository.save` writes every scalar column. Each
event therefore names a `sync_scope` (`core_shared/models/contacts/sync_scope.py`):
the `ContactSyncField`s and `ImportantDateType`s its source owns. Both
`OutboxEventProcessor` update paths (`contact.updated` and the reconcile-by-email
branch of `contact.created`) pass the incoming contact through
`apply_sync_scope` before saving:

- **Unowned scalar** (nickname, avatar, …): keeps the stored value.
- **Unowned list** (methods, addresses, notes, tags): set to None, which the save
  leaves untouched.
- **Emptied at the source:** a source sends None for a list it holds no entries
  in, so a contact it never held entries for keeps its local ones. The event's
  `empty_at_source` names those lists, each with the `synced_entries` field that
  records them. When the link's base (below) recorded entries there, the source
  deleted them all since the last sync, and `apply_source_deletions` clears the
  list instead (archived values are still kept; #1909). Google reports
  addresses and notes (biographies, #1925) only when its raw list is empty: an
  entry inbound cannot import still counts as held. A contact whose last address was deleted before this
  shipped already has an empty base, so the next push recreates the address
  once.
- **Important dates:** owned per type. Incoming dates of owned types replace the
  stored ones (an empty list clears them); stored dates of every other type are
  kept. A None list still means "leave the dates alone": the transformers send
  None when the provider holds an owned date that could not be read.
- **No scope** (an event queued before scopes existed): overwrites the contact
  whole, as before.

An event's etag normally gates it: the processor skips a person whose etag
matches the stored one. A full sync sets `force_apply`, so every person is
re-applied. That is how a field a source newly claims, such as Google's nickname,
reaches contacts the provider has not changed since. A migration that clears the
accounts' contacts sync tokens forces that full sync once (`0131`).

The scope is an allow-list declared by the worker beside the fields it requests
(`GOOGLE_CONTACT_SYNC_SCOPE` in the Google transformer, `IMMICH_CONTACT_SYNC_SCOPE`
in the Immich sync service), so a field added to contacts later is safe from every
sync until a source claims it. Immich owns only the avatar and birthday of a
linked contact; its names apply only when it creates the contact.

**Push field ownership (Google).** The outbound push mirrors the scope per
entry. Google's `updatePersonFields` replaces each named field wholesale, so
`person_merge.merge_with_current_person` keeps every entry of a pushed field that
inbound sync would not import, judged by the transformer's own per-entry
functions rather than a second list. Each pushed field declares a policy in
`FIELD_POLICIES`, and a round-trip test (import a person, push it back
unchanged) fails if anything inbound skipped is lost. See the Google worker
README for the per-field table.

**Synced base and pending import (any pushing integration).** A push that
merges local values into the remote record as it stands cannot tell an entry
the remote *gained* since the last sync from one the local side *deleted*; both
are "in the remote, not in local" (#1861). `core_shared.sync_base` gives every
integration the missing piece, the **base**: per field, opaque keys
(`entry_key`, hashed) of what both sides last agreed on, stored on the link as
`reference_data.synced_entries`.

- Every **applied pull** records the base it read (the worker sends it on the
  event; the backend stores it and clears `pending_import`). An event without
  one clears the base.
- Before recording it, a pull reads the base it replaces: a list the event
  reports `empty_at_source` is cleared when that base held entries for it
  (see *Emptied at the source* above).
- Every **push** records the base it leaves — read from the remote's
  *response*, since providers reformat values — merged into `reference_data`
  in one statement (`IntegrationLinkRepository.patch_reference_data`), so it
  never races the backend's own keys.
- Creating a remote person and recording its link can't share a transaction, so
  a push that created the person deletes it again if the link can't be
  recorded. Left behind, the next pull would import it as a new contact and the
  original would be pushed as new again, a duplicate on every sync.
- The push merges three ways: `three_way_keys` for a list field (kept, dropped,
  suppressed), `three_way_entries` when an entry can be written several ways
  and carries a key per spelling (a phone in E.164 or as typed), and
  `three_way_value` for a scalar (local, remote, same, conflict).
- The link records the contact version the push *sent* as `last_synced_at`,
  not the time it finished, so an edit landing mid-push is still owed a push
  and a pull never applies over it.
- A push that leaves the remote holding what local does not sets
  `pending_import`. That includes a field the push did not load, and so left
  out, while the remote holds a value: nothing merged it, and the pulls older
  than the push are skipped (#1938). Every field local owns is sent once
  loaded, empty included, so a local clear reaches the merge and the base
  decides it. The backend then applies the next pull even though its
  version is the push's own — but never over a local edit still to push, so a
  failed push stays as safe as before. The stored version always stays the
  push's own.
- A pull read before a push but processed after it would replace every list
  the remote owns with its older copy, undoing the push. The push records two
  things, so the backend skips such a pull (`superseded_by_push`) before any
  other check, full syncs and `pending_import` included (#1938):
  - **The versions it replaced:** every etag it merged into (the read, and a
    conflict retry's refetch) plus the one the link last synced, in
    `reference_data.superseded_versions`
    (`IntegrationLinkRepository.record_superseded_versions`: one statement,
    oldest first, the newest `MAX_SUPERSEDED_VERSIONS` kept). This catches a
    pull at a version the push saw.
  - **The source versions it merged:** each remote source's own version time
    (Google's `metadata.sources[].updateTime`, keyed `<type>/<id>`) of the
    person the push merged into, in `reference_data.merged_source_versions`
    (`record_merged_source_versions`: one statement, each source keeps its later
    time). Pull events carry the same map as `source_versions`. An event no
    newer in every source (`core_shared.sync_base.is_dominated`) is that person
    or an older one, even at an etag the push never saw — read before a Google
    edit the push then merged. Etags alone cannot order that.
  - **Why this is safe:** the push writes under the person-etag precondition,
    so it wrote over exactly the person it merged. Whatever an older event held
    went through the push's merge, which decided its fate: kept and marked
    `pending_import` when local lacks it, kept but never imported, or replaced
    where local owns the field.
  - **What still applies:** an event newer in any source, with a source the
    merged person lacked, or without readable versions is applied as before.
    So is the push's own version, so `pending_import` still imports it.
  - **Clocks:** only the remote's version times are compared, with each other.
    Our own timestamps are never used: a pull event is stamped after its read,
    and worker and database clocks need not agree.
  - **Scope:** Google contacts records both. The helpers in `core_shared` take
    any source, so other inbound paths can adopt them (#1981).
- A link recorded before bases existed falls back on the version:
  `remote_unchanged_since_sync` means the remote is its own base; otherwise
  the base is empty and the push keeps everything. A field that joined the
  base later gets that fallback only if every older push sent it once loaded;
  otherwise (Google's organizations, biographies and nicknames, which older
  pushes left out when local held none) a matching etag may be that push's own over a
  value local never imported, so the field's base is empty. Either way the
  field is recorded rather than left absent, so the next push, at its own
  etag, does not reread the remote as unchanged and own what it just kept.
  A company or note cleared locally before the deploy is therefore restored
  once by the next pull, never deleted on a guess.

Google contacts uses it for emails, phones, addresses, birthdays,
organizations, biographies, nicknames, anniversary events and names
(`integration_workers/google/synced_entries.py`, `person_merge.py`):

- **Organizations** key only the one inbound reads into company and job title
  (`transformer.imported_organization_index`: the current one, else the first),
  by those two parts. A company cleared locally while Google still holds the
  base one drops it and keeps Google's other organizations; one Google added
  or edited since is kept and owed to the pull. If clearing promotes another
  organization to the one inbound reads, the push keeps it out of the next
  base and marks it `pending_import`, so the next pull imports it as the
  company rather than a second push deleting it.
- **Names and organization parts** merge part by part (#1901): the given,
  family and middle name of the name inbound reads, and the company and job
  title of the organization it reads, each through `three_way_value` (the side
  whose key the base holds stands for the base value; a conflict goes to
  local). So a middle name or title Google added survives a local rename or
  company edit, and a name Google deleted whole is not pushed back. Each part
  is keyed apart, empty included (a missing given name, or no name at all, as
  the "Unknown" inbound reads), beside the organization's combined key,
  which still decides the whole-entry cases above. A base from before the part
  keys holds only that combined key, so its parts merge as before (local wins)
  until the next sync records them. A part Google won is kept out of the next
  base, and an organization holding a company and title local never held
  together keeps its combined key out too. A profile's name is never merged.
- **Biographies** key each note's text, case and all. Notes cleared locally
  clear Google's when every biography is in the base; one Google added or
  edited since is kept. Google deleting the last note clears the local notes
  through `empty_at_source` (#1925).
- **Nicknames** key only the one inbound reads (`transformer.select_nickname`:
  the primary, else the first with a value), by its text. A pushed nickname
  replaces the base one, keeping Google's others beside it; one Google edited
  or deleted while local's is unchanged is not pushed back. A nickname cleared
  locally clears every contact nickname when the one inbound reads is in the
  base (a survivor would be imported as the nickname), and is left alone when
  Google added it since (#1901). The trade-off: an unchosen nickname Google
  added since the last sync goes with that clear, as the base records only the
  chosen one.
- **Events** key each `anniversary` inbound imports by its date
  (`transformer.import_event`) and merge as a list, like emails. Every other
  event, and an anniversary with no usable date, has no key and is kept.
- A value from a linked profile can't be cleared, so it is owed to the pull.

Immich people use it for `name` and `birthDate` (#1900,
`integration_workers/immich/person_base.py`), each merged with
`three_way_value`:

- A field changed only in Immich is not sent. A conflict is won by local: the
  push follows a local edit, and the pull never imports a linked contact's
  name, so only local-wins lets a name converge.
- The pull imports a linked contact's birthday but never its name, so it
  records Immich's birthday and carries the recorded `name` base forward
  rather than recording Immich's name. A pull creating the contact records
  both.
- What the push leaves is read from Immich's PUT response, not the person it
  fetched first: a field takes its base from the response only when the
  response holds local's value, so one Immich changed mid-push keeps its old
  base. `pending_import` is set only for a birthday the response holds
  differently from both local and the base.
- The Immich pull skips an unchanged person itself, before the backend sees
  it, so it honours `pending_import` too — but not while the contact holds an
  unpushed edit (`contacts.updated_at > last_synced_at`), since the backend
  would skip that event anyway.
- The name-match auto-link emits its event with `force_apply` (the link
  already carries the person's version) and leaves the contact's birthday alone
  when Immich has none.
- Known limits: a link from before bases records no name, so an Immich rename
  before its first push after a birthday-only pull is a conflict local wins;
  the auto-link's echo push renames a fuzzy-matched person to the local name;
  and an `updated_at` bump that pushes nothing (a tag merge) holds a
  `pending_import` until the next push.

Snipe-IT gear uses `three_way_value` per pushed column (`name`, `serial_number`,
`purchase_date`; `integration_workers/snipeit/asset_merge.py`, #1898):

- The push sends only the columns local changed; a conflict sends the local
  value, an edit made here on purpose. It reads the asset again after the PATCH,
  whose payload is the raw record rather than the GET form, so the link records
  the version and values the next pull sees.
- A column only Snipe-IT changed keeps its old base and sets `pending_import`,
  so the next pull imports it. The pull (in the worker, not the backend) merges
  the same way: it keeps a local edit still to push rather than overwriting it.
- `model` and `manufacturer` are pull-only: Snipe-IT holds them as references
  to other records, so its value always wins.
- Maintenance journals merge the same way, per pushed field (`name`, `notes`,
  `asset_maintenance_type`, `start_date`, `completion_date`, compared in the
  shape a push sends them; `maintenance_merge.py`), with the base on the
  record's `snipeit_maintenance` sync row. Only a record imported from Snipe-IT
  is pulled, so only an import is marked `pending_import`. A record the app
  created is never pulled: the push leaves a field changed in Snipe-IT alone,
  but the journal does not import it.
- Maintenance fields are keyed as an import holds them, so what an import fills
  in (a missing completion date, an unknown type, an empty title) never reads as
  an edit. A merge that would invert the date range takes both dates from the
  journal.
- The maintenance pull reaches the journal through the outbox, so the journal
  lags it. A field the pull changes is recorded as `queued_entries`, not as
  agreed: a merge treats the queued value as the base once the journal holds it,
  and the recorded base until then. A push clears it, because its version
  supersedes the queued event.
- While the owner's zone differs from the one the dates were agreed in
  (`synced_zone`), maintenance dates are re-anchored, not kept or pushed.
- A pull that fetched a record before a push synced it (the row moved in
  between) leaves it for the next pull. A push with nothing to send still
  records the values both sides now hold as the base, which covers a retry
  after a PATCH whose read-back failed.
- The per-field reconciliation both share is `field_merge.py`.

**Google calendar journals (#1899)** keep the base on the link itself
(`journal_external_event_links.reference_data`), for the four fields the push
writes: `summary`, `description`, `location` and `when` (start and end as one
field, since Google refuses a timed start with an all-day end).
`core_shared.calendar_sync_base` keys them for both sides — the journal's
values in the form the push sends them (`local_when`), Google's as the API
returns them (`google_event_keys`) — and a field's base is a *set* of keys, the
value sent and the value Google answered with, so a reformatted value still
counts as agreed.

- **Push** (`calendar_push_merge.py`, `bidirectional` links only): PATCHes only
  the fields whose local key is not in the base, with no read of Google first;
  nothing changed means no call. A location cleared locally is sent as `""`.
  For a field it left alone, Google's PATCH response shows what Google holds:
  if that is not in the base, the base stays and the link is marked
  `pending_import`. A link without a base pushes every field and records one.
  A push that fails after Google may have applied it leaves the fields it sent
  `unconfirmed` (a key no value matches), so the next push re-sends them and a
  pull keeps local's value meanwhile.
  `outbound` links are never pulled, so they keep pushing every field.
- **Pull** sends Google's keys on the event (`JournalSyncEventData.synced_entries`)
  and does not skip an unchanged etag on a `pending_import` link.
- **Apply** (backend, displayed calendar's link with a base): Google's value is
  taken for every field whose local key is still in the base, and local's kept
  for the rest — decided under the journal's row lock, calendar info included.
  The new base takes Google's key only for a field the journal now holds, so
  the description, which an update never writes, keeps its old key and the
  next push still leaves Google's description alone. Links without a base, or
  on a de-duplicated other calendar, keep the journal-wide `updated_at` rule.
- **Base writes are per field.** The push and an applied pull can each read
  the base before the other commits, so each writes only the fields it decided
  (`MERGED_REFERENCE_DATA_SQL`): the push the fields it sent, the pull the
  fields the journal now holds Google's value for. A field either one left
  alone keeps whatever key the other recorded meanwhile.

Accepted divergences: a Google description edit stays in Google and is not
imported on update; a local value whose push fails for good (dead-lettered,
or an `eventTypeRestriction` Google refuses) is kept locally rather than
overwritten by the next pull.

**Deploy order:** `ContactSyncEventData` ignores unknown keys, so a backend older
than its workers drops `sync_scope` and falls back to the whole overwrite. Deploy
the backend no later than the workers.

### 2. External Data References (Immich)

**Challenge**: Large binary data should stay external
**Solution**: Store references, not copies

**Process**:
1. Poll Immich for new photos/albums
2. Create Photo entities with external references
3. Link faces to contacts via person matching
4. Store thumbnails and metadata locally

**Person conflicts.** A person whose name matches more than one of the owner's contacts is held
in `pending_entity_mappings` (per user) for the user to resolve on the
Integrations page or with the `resolve_immich_conflict` MCP tool. Both surfaces go through
`ImmichConflictResolutionService.resolve`, which loads the conflict for the acting user and, for
**link**, checks the chosen contact with `contact_exists(contact_id, user_id=…)`: another user's
contact is `ContactNotFoundError` (404, identical to a missing id), and neither the conflict nor
any `sync_metadata` link is written. **Create** makes a contact owned by the acting user. The
conflict update and the link are one unit of work. The link candidate is not restricted to the
conflict's `candidate_contact_ids`; any contact the user owns may be chosen.

### 3. One-Way Import (Strava, Firefly III)

**Challenge**: Transform external data to internal entities
**Solution**: ETL pattern with deduplication

**Process**:
1. Fetch new data from external service
2. Transform to internal domain entities
3. Check for duplicates using external references
4. Create/update internal entities
5. Record sync metadata

**Journal Integration Example**: Strava activities are imported as journal entries with FITNESS + OUTDOOR_ACTIVITY types. See [Journal System Specification](../journal-system-specification.md) for merge behavior and conflict resolution patterns.

#### Strava Athletes as Participants

Each athlete on an imported activity becomes a PARTICIPANT of the journal when it resolves to one
of the **journal owner's** contacts (`JournalOutboxEventProcessor._resolve_strava_athlete_to_contact`):
first through the owner's `strava_athlete_mappings` row, otherwise by a case-insensitive exact
name match (first and last name, or the first name of a contact with no last name) among the
owner's contacts only (`ContactRepository.search(…, user_id=…)`, top 10 results). A unique match
is saved as a mapping; an athlete that resolves to nothing — including one whose name only another
user's contact holds — is recorded in `journal_unmatched_strava_athletes`.

The user maps an unmatched athlete by hand with `POST /api/integrations/strava/athlete-mappings`
(`StravaAthleteMappingService.create_mapping`), which reads the contact with
`find_by_id(contact_id, user_id=…)` before anything is written. Another user's contact is
`ContactNotFoundError` (404, identical to a missing id): no mapping is saved, no journal gains a
participant, and the athlete stays unmatched. On success the mapping, the retroactive participant
links on every journal that held the athlete, and the removal of those unmatched rows commit
together.

#### Strava Webhook Push Subscription

Strava uses a push subscription model for real-time event delivery. The system implements the full webhook lifecycle:

1. **Subscription Creation**: When a user connects Strava via OAuth, a push subscription is created automatically. A random `verify_token` is generated and stored alongside the subscription ID in `user_strava_auth`.
2. **Validation Handshake**: Strava sends a GET request to `GET /api/integrations/strava/webhook` with `hub.mode`, `hub.challenge`, and `hub.verify_token`. The endpoint validates the token against the stored value and echoes the challenge.
3. **Event Delivery**: Strava sends POST requests to `POST /api/integrations/strava/webhook` for activity create/update/delete events. The endpoint responds 200 immediately (within 2 seconds) and enqueues an ARQ task on the `strava` queue for async processing.
4. **Worker Processing**: The Strava ARQ worker (`integration_workers/strava/worker.py`) picks up enqueued tasks and dispatches them based on `aspect_type` (create/update/delete).
5. **Stream Consumer**: The `StravaWorkerStreamConsumer` registers as the `strava-worker` consumer group on the `pms:domain-events` Redis Stream for future domain event fan-out.
6. **Subscription Lifecycle**: Subscriptions are deleted on OAuth disconnect. A `verify_subscription()` method checks if the subscription is still active, and `force_resubscribe()` deletes and recreates if needed.

#### Snipe-IT Webhook Authentication

Snipe-IT's General webhook has no signing secret or verification handshake, so the secret lives in the URL:

1. **Token**: Saving Snipe-IT settings for the first time generates a random `webhook_token` (`secrets.token_urlsafe(32)`) in `snipeit_settings`; later saves keep it. `GET /api/integrations/snipeit/webhook-url` returns `<webhook_base_url>/api/integrations/snipeit/webhook/<token>` for the user to paste into Snipe-IT.
2. **Event Delivery**: `POST /api/integrations/snipeit/webhook/{token}` looks up the token's owner before reading the body. An unknown token raises Starlette's own 404, identical to a path that does not exist. Each linked asset is published to `pms:domain-events` as `snipeit.webhook_received` with the owner's `user_id`.
3. **Stream Consumer**: `SnipeItWorkerStreamConsumer` syncs the asset for that `user_id` only. Events without one are skipped, never fanned out to every configured user.
4. **Keeping the token out of telemetry**: `app/infrastructure/secret_paths.py` replaces the token with `{webhook_token}` in every structlog event (a processor in `setup_logging`) and in the URL attributes of OpenTelemetry request spans (the `server_request_hook` passed to `setup_telemetry`). Span names already use the route template.
5. **Rotation**: `POST /api/integrations/snipeit/webhook-url/rotate` replaces the token (`SnipeItSettingsService.rotate_webhook_token`) and returns the new URL; the old URL 404s from then on.

### 4. Bi-Directional Sync (Google Calendar)

**Challenge**: Keep two systems in sync with conflict resolution
**Solution**: Last-write-wins with change tracking

**Process**:
1. Poll external service for changes
2. Compare with local change tracking
3. Determine which side has newer data
4. Update stale side
5. Record sync metadata

**Journal Integration Example**: Calendar events sync bi-directionally with journal EVENT type entries. See [Journal System Specification](../journal-system-specification.md) for sync behavior and attendee handling.

#### Google Calendar Push Channels

Polling is the floor, not the ceiling: inbound calendar changes also arrive as
Google Calendar push notifications, which depend on a per-calendar *watch
channel*. Channels carry a 7-day TTL, after which Google discards the channel
and silently stops delivering — so the lifecycle has three stages, not two.

```mermaid
stateDiagram-v2
    [*] --> Registered: setup_calendar_webhook -> events().watch()
    Registered --> Registered: renew_calendar_webhooks re-registers before expiry
    Registered --> Expired: 7-day TTL elapses with no renewal
    Registered --> Stopped: channels().stop()
    Expired --> [*]: push sync silently dead until re-registered
    Stopped --> [*]
```

1. **Register** — `setup_calendar_webhook` (google-worker) calls
   `events().watch()` and stores `channel_id`, `channel_resource_id` and
   `channel_expiration` in `calendar_sync_tokens`. Users can force this for
   every synced calendar via `POST /api/integrations/google/webhooks/reregister`.
2. **Notify** — Google POSTs to `/api/integrations/google/calendar/webhook`.
   The endpoint is unauthenticated (Google sends no token), so it validates the
   `X-Goog-Channel-ID` / `X-Goog-Resource-ID` header pair against
   `calendar_sync_tokens` before enqueueing a smart calendar sync.
3. **Renew** — `renew_calendar_webhooks` runs on a cron every 6 hours and
   re-registers any synced calendar whose channel expires within
   `WEBHOOK_RENEWAL_THRESHOLD_HOURS` (48 by default), was never registered, or
   has no recorded expiry.

Two design notes:

- Renewal is **not** gated on `ENABLE_PERIODIC_SYNC`. Push notifications are
  what keeps calendars fresh when periodic sync is off, so that is precisely
  when a lapsed channel does the most damage.
- Stopping a channel is **idempotent**: 404 and 410 from `channels().stop()`
  mean the channel is already gone, which is the state the call exists to
  produce, so they are not treated as failures.
- Setup is **serialised per calendar** by a transaction-scoped advisory lock
  (`CalendarWatchRepository.lock_calendar`), keyed by (user, calendar) and
  deliberately not by account — renewal and manual re-registration can resolve
  different accounts for the same calendar, and keying on it would hand them
  separate locks. Renewal jobs also carry a job id keyed to the calendar. Two
  overlapping setups would otherwise each register a replacement channel,
  leaving one live at Google but unrecorded — and so delivering notifications
  the webhook endpoint rejects until it expires.

The whole mechanism no-ops when `WEBHOOK_BASE_URL` is unset, leaving periodic
sync as the only inbound path.

#### Outbound Push and Calendar Access Roles

A connected Google calendar is not necessarily one the account may **write**
to. A work calendar shared with a personal account, or one shared as "see all
event details", lists its events happily and refuses every write with `403`.
The sync is therefore asymmetric by design: **inbound for any calendar,
outbound only where Google grants write access.**

`calendars.access_role` holds Google's own answer (`owner`, `writer`,
`reader`, `freeBusyReader`, or `none`), and every write to Google — the push,
journal deletion and orphan pruning — asks `is_read_only_calendar` before
calling the API at all. A role that is missing or unrecognised counts as
writable, so a calendar we have never asked about does not silently stop
syncing.

The role is **refreshed from `calendarList` on every calendar sync**
(`_refresh_calendar_access_roles`), not captured once when the calendar is
connected. Google can change it at any time and nothing announces it — a
snapshot taken at connection time goes stale silently, and the guard is only
as good as the value behind it. The refresh never fails its caller: a
calendar list that cannot be fetched leaves the stored roles as they were.

Revoking a share does not come back as a lesser role: Google drops the
calendar from `calendarList` altogether. Calendars the list no longer
mentions are therefore recorded as `none`, Google's own ACL value for no
access, which the guard treats like any other non-writable role. That
inference only holds while the user has **one** connected Google account —
`calendars` records no account of its own, so one account's list cannot
speak for another's calendars — and the sweep stands down when there is more
than one.

#### Transient vs Permanent Google Errors

Google answers `403` to two unrelated situations, and they need opposite
handling. `google_client.py` classifies them, alongside the `400` it uses for
event-type restrictions:

| Status and reason | Meaning | Handling |
|---|---|---|
| `403` `rateLimitExceeded`, `userRateLimitExceeded`, `quotaExceeded` | Going too fast | **Transient** — raise, retry with backoff |
| `403` `forbidden`, `forbiddenForNonOrganizer`, `requiredAccessLevel`, `insufficientPermissions` | Not allowed | **Permanent** — stop, do not retry |
| `403` with an unreadable body | unknown | Treated as permanent: an unreadable `403` is far more likely a refusal, and mis-classifying a quota `403` costs one skipped request rather than an endless retry |
| `400` `eventTypeRestriction` | Google derives this event (a birthday, a Gmail event) and accepts almost no change | **Permanent** — stop, do not retry |

On either permanent rejection the push marks the link `errored` and returns
without raising; a refusal also refreshes the stored access role, since a
stale role is why the push was attempted at all. See
<https://developers.google.com/workspace/calendar/api/guides/errors>.

#### Handler Convention: Returning vs Raising

Stream-consumed handlers signal retryability by **whether they raise**, not by
their return value, which the consumer discards:

- **Return** `{"status": "ignored", "reason": "..."}` — the work cannot succeed
  and retrying will not change that. The message is acknowledged.
- **Raise** — the failure may be transient. The message stays pending, is
  retried up to `max_delivery_count`, and is then dead-lettered.

Anything a retry cannot fix (a read-only calendar, a refused write, a journal
that no longer exists) must return rather than raise, or it burns the full
retry budget on every occurrence before dead-lettering.

### Participant Emails and Contact Suggestions

Any integration that publishes `journal_event.*` events can report a journal's
participants in `contact_relationships`. The backend
(`JournalOutboxEventProcessor._sync_contact_relationships`) links each email
that resolves to a contact, and records the rest in
`journal_unmatched_participant_emails`. Emails seen on at least five of a
user's journals become contact suggestions on the Integrations page
(`ContactSuggestionService`; REST under `/api/integrations/contact-suggestions`,
and the `*_contact_suggestion(s)` MCP tools). Accepting one creates a contact,
or adds the email to an existing one, and links it to every journal the email
was recorded on; ignoring one hides it for that user until restored. Nothing in that path is
Google-specific, so a new integration gets suggestions by sending:

| Key | Required | Meaning |
|---|---|---|
| `email` | yes | The participant's email address |
| `relationship_type` | yes | A `JournalContactRelationshipType` value, e.g. `INVITEE` |
| `status` / `role` | no | `AttendeeStatus` / `ContactEventRole` values |
| `display_name` | no | Prefills the name of a contact created from a suggestion |
| `is_self` | no | The account owner's own address, which is never recorded |

Emails are compared in one canonical form -- trimmed and lower-cased
(`core_shared.models.participant_email.normalise_participant_email`) -- when
resolving, recording and suggesting. Addresses longer than 320 characters are
not recorded and display names are truncated to 255, so odd provider data
never fails a sync. Each sync replaces the journal's unmatched rows, so emails
that leave the event, or start resolving to a contact, drop out. Leave out participants that
are not people (the Google worker skips attendees marked `resource`, such as
meeting rooms).

The Google worker backfills events synced before this existed. An
ETag-unchanged event that has an attendee email matching no contact and not
yet recorded for its journal is promoted to an update once. Only full syncs
revisit unchanged events, so history fills in on the next full sync.

## Deployment Architecture

### Development Environment
- **Mandatory**: Docker Compose with full worker isolation
- **Rationale**: Maintains dependency isolation and dev/prod parity
- **Components**: FastAPI web server, Redis, PostgreSQL, worker containers
- **Shared Code**: `core_shared` package mounted in all containers

### Production (Self-Hosted)
- FastAPI web server (core app only)
- Separate worker processes per integration
- Redis for task queue
- PostgreSQL for data storage
- Docker Compose orchestration

### Canonical Worker Dockerfile

Every integration worker builds from the **same canonical Dockerfile template** so a new
worker copies a known-good pattern rather than an arbitrary existing one. All four workers
(`google`, `immich`, `strava`, `snipeit`) conform to it:

```dockerfile
# <Worker> Integration Worker
# Extends the shared python-base image which provides:
#   - Python 3.14, system deps, uv, core_shared, and the appuser account

FROM pms-python-base

# Install dependencies from uv.lock, before the source so code edits keep this
# layer cached (the full Dockerfiles explain each flag)
COPY ./integration_workers/<worker>/pyproject.toml ./integration_workers/<worker>/uv.lock /integration_workers/<worker>/
RUN uv export -q --locked --no-dev --no-emit-project --no-emit-package core_shared \
        --project /integration_workers/<worker> -o /tmp/requirements.txt \
 && uv pip install --system --no-cache --no-deps -r /tmp/requirements.txt

# Copy the worker source and install the worker itself (dependencies above)
COPY ./integration_workers/<worker>/ .
RUN uv pip install --system --no-cache-dir --no-deps --no-sources .

# Health check — Python reads REDIS_URL from the environment at runtime
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import redis, os; r=redis.Redis.from_url(os.environ['REDIS_URL']); r.ping()" || exit 1

# Switch to non-root user
USER appuser

# Run the ARQ worker
CMD ["python", "worker.py"]
```

Key invariants (enforced by
`core_shared/tests/unit/test_worker_tooling_standardisation.py` and
`core_shared/tests/unit/test_locked_dependency_installs.py`):

- **`FROM pms-python-base`** — the shared base image supplies Python 3.14, system deps, `uv`,
  the `core_shared` package, and the non-root `appuser` account.
- **Dependencies come from `uv.lock`.**
  - Copy `pyproject.toml` and `uv.lock` to `/integration_workers/<worker>/`, because from
    `/app` the lock's `../../core_shared` path source would climb above `/`.
  - `uv export --locked --no-dev` there, and install the export with `--no-deps`. A stale
    lock fails the build, and dev tools never ship.
  - See [CI/CD Setup → Locked Python installs](../ci-cd-setup.md#locked-python-installs).
- **Then the source, then `uv pip install … --no-deps --no-sources .`**: the source must be
  present before install so the worker package is actually installed rather than an empty
  wheel.
- **Redis-ping `HEALTHCHECK`** via `os.environ['REDIS_URL']` (not a bare `${REDIS_URL}`).
- **`USER appuser`** — run as non-root.
- **`CMD ["python", "worker.py"]`** — start the ARQ consumer.

The tooling configuration these images build against
(`ruff.toml`/`mypy.ini`/`pytest.ini`) is shared at the repo root — see
[Code Quality Standards → Shared Worker Tooling Configuration](../code-quality-standards.md#shared-worker-tooling-configuration).

### Docker Compose Structure

```yaml
version: '3.8'
services:
  app:
    build: .
    ports: ["8000:8000"]
    environment:
      - DATABASE_URL=postgresql://postgres:postgres@db:5432/personal_management
      - REDIS_URL=redis://redis:6379
    volumes:
      - ./core_shared:/app/core_shared:ro
    depends_on: [db, redis]

  google-worker:
    build: ./integration_workers/google
    env_file: ./integration_workers/google/.env
    environment:
      - DATABASE_URL=postgresql://postgres:postgres@db:5432/personal_management
      - REDIS_URL=redis://redis:6379
    volumes:
      - ./core_shared:/app/core_shared:ro
    depends_on: [db, redis]
    restart: unless-stopped

  immich-worker:
    build: ./integration_workers/immich
    env_file: ./integration_workers/immich/.env
    environment:
      - DATABASE_URL=postgresql://postgres:postgres@db:5432/personal_management
      - REDIS_URL=redis://redis:6379
    volumes:
      - ./core_shared:/app/core_shared:ro
    depends_on: [db, redis]
    restart: unless-stopped

  strava-worker:
    build: ./integration_workers/strava
    env_file: ./integration_workers/strava/.env
    environment:
      - DATABASE_URL=postgresql://postgres:postgres@db:5432/personal_management
      - REDIS_URL=redis://redis:6379
    volumes:
      - ./core_shared:/app/core_shared:ro
    depends_on: [db, redis]
    restart: unless-stopped

  redis:
    image: redis:7-alpine
    command: redis-server --appendonly yes
    volumes:
      - redis_data:/data

  db:
    image: postgres:18-alpine
    environment:
      - POSTGRES_DB=personal_management
      - POSTGRES_USER=postgres
      - POSTGRES_PASSWORD=postgres
    volumes:
      - postgres_data:/var/lib/postgresql

volumes:
  redis_data:
  postgres_data:
```

## Configuration and Secrets Management

### Worker Configuration Pattern

**Critical for Security**: Each worker has isolated configuration and secrets.

#### Docker Compose Configuration
```yaml
version: '3.8'
services:
  app:
    build: .
    environment:
      - DATABASE_URL=postgresql://...
      - REDIS_URL=redis://redis:6379
    depends_on: [db, redis]

  google-worker:
    build: ./integration_workers/google
    env_file: ./integration_workers/google/.env
    environment:
      - DATABASE_URL=postgresql://...
      - REDIS_URL=redis://redis:6379
    depends_on: [db, redis]

  immich-worker:
    build: ./integration_workers/immich
    env_file: ./integration_workers/immich/.env
    environment:
      - DATABASE_URL=postgresql://...
      - REDIS_URL=redis://redis:6379
    depends_on: [db, redis]
```

#### Worker-Specific Environment Files
```bash
# integration_workers/google/.env
GOOGLE_CLIENT_ID=your-google-client-id
GOOGLE_CLIENT_SECRET=your-google-client-secret
GOOGLE_REDIRECT_URI=http://localhost:8000/auth/google/callback

# integration_workers/immich/.env
IMMICH_BASE_URL=http://your-immich-instance
IMMICH_API_KEY=your-immich-api-key

# integration_workers/strava/.env
STRAVA_CLIENT_ID=your-strava-client-id
STRAVA_CLIENT_SECRET=your-strava-client-secret
```

#### Worker Configuration Loading (legacy pattern)
```python
# Legacy per-worker pattern — superseded by core_shared.BaseWorkerSettings below.
import os
from pydantic import BaseSettings

class GoogleWorkerSettings(BaseSettings):
    google_client_id: str
    google_client_secret: str
    google_redirect_uri: str
    database_url: str
    redis_url: str

    class Config:
        env_file = ".env"

settings = GoogleWorkerSettings()
```

#### Shared Base Settings (`core_shared.BaseWorkerSettings`)

`core_shared` provides `BaseWorkerSettings` as the **canonical worker settings base**.
Every worker subclasses it and declares only its integration-specific fields, so the
common surface is defined once. It is a Pydantic v2 `BaseSettings` model loaded from the
process environment or a `.env` file, with
`model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore")`.

Standard field set and documented defaults:

| Field | Type | Default | Notes |
|---|---|---|---|
| `database_url` | `SecretStr` | *(required)* | Always a `SecretStr` — keeps the DSN out of logs/tracebacks. Read via `.get_secret_value()`. |
| `redis_url` | `str` | `redis://redis:6379` | Backs both the ARQ queue and the event stream. |
| `stream_name` | `str` | `pms:domain-events` | Shared domain-events Redis stream the worker consumes. |
| `worker_id` | `str` | `worker` | Per-worker identifier (override, e.g. `immich-worker`). |
| `queue_name` | `str` | `arq:queue` | Matches arq's own default queue; override per worker (e.g. `arq:immich`). |
| `log_level` | `str` | `INFO` | |
| `enable_periodic_sync` | `bool` | `False` | |
| `sync_interval_hours` | `int` | `6` | |
| `enable_telemetry` | `bool` | `False` | OpenTelemetry block. |
| `otel_exporter_otlp_endpoint` | `str` | `""` | |
| `otel_service_name` | `str` | `worker` | Override per worker. |
| `otel_resource_attributes` | `str` | `""` | |

All secret-bearing settings (e.g. `database_url`, `encryption_key`, API client secrets)
must use `SecretStr`.

A companion helper, `redis_settings_from_url(redis_url) -> arq.connections.RedisSettings`,
derives ARQ `RedisSettings` from a `redis://` URL (wrapping `RedisSettings.from_dsn`,
handling host/port/database/password forms). It is the single shared replacement for the
duplicated `_parse_redis_url` helpers in the immich/snipeit workers.

```python
# In a worker's settings module
from pydantic import SecretStr
from core_shared import BaseWorkerSettings, redis_settings_from_url


class ImmichWorkerSettings(BaseWorkerSettings):
    """Adds only integration-specific fields; common fields come from the base."""

    worker_id: str = "immich-worker"
    queue_name: str = "arq:immich"
    otel_service_name: str = "immich-worker"
    encryption_key: SecretStr = SecretStr("")


settings = ImmichWorkerSettings()
redis_settings = redis_settings_from_url(settings.redis_url)
```

> **Rollout (iteration 14, ITER14-001).** This base is **additive** in Phase 1 — it lands
> in `core_shared` behind no runtime path. Phase 2 migrates `google`/`strava` onto it and
> Phase 3 migrates `immich`/`snipeit` (converting their bare-`str` secrets to `SecretStr`),
> deleting the duplicated `_parse_redis_url` copies in the same phase.

#### Shared ARQ Toolkit (`core_shared.worker_arq`)

`core_shared` provides the **standard ARQ worker bootstrap** so operational defaults, cron
generation, and the `on_startup`/`on_shutdown` lifecycle are defined once instead of
hand-written (and drifting) per worker. A worker's ARQ `WorkerSettings` then reduces to its
`functions` list, its consumer registration, and any documented override.

**Operational defaults.** `SharedARQWorkerSettings` carries the canonical ARQ settings as
class attributes; a worker subclasses it and **overrides a default only by redeclaring that
attribute, with a documented reason**. The shared backoff `default_retry_delay(retry_count)`
(exponential with ±20% jitter, capped at 900s) is the default `retry_delay`.

| Attribute | Default constant | Value | Notes |
|---|---|---|---|
| `job_timeout` | `DEFAULT_JOB_TIMEOUT` | `300` | Hard cap on a single job's runtime (seconds). |
| `keep_result` | `DEFAULT_KEEP_RESULT` | `3600` | How long job results are retained. |
| `max_tries` | `DEFAULT_MAX_TRIES` | `5` | Attempts before a job is dead-lettered. |
| `health_check_interval` | `DEFAULT_HEALTH_CHECK_INTERVAL` | `30` | Seconds between ARQ health-check writes. |
| `retry_delay` | `default_retry_delay` | — | Exponential backoff with jitter, capped at 900s. |

**Cron generation.** `generate_cron_jobs(func, *, enable_periodic_sync, sync_interval_hours, minute=0, unique=True)`
returns the ARQ cron list (empty when disabled), scheduling `func` at the top of every
`sync_interval_hours`-th hour (e.g. `6` → hours `{0, 6, 12, 18}`; `0` is floored to `1`). It
replaces `immich._generate_cron_jobs` and the inline google/strava cron blocks.

**Lifecycle factory.** `build_worker_lifecycle(*, settings, consumer_factory, close_session_factory=False)`
returns the `(on_startup, on_shutdown)` pair. `on_startup` creates the DB session factory from
`settings.database_url`, stores it and `settings` in the ARQ `ctx`, and launches
`consumer_factory(session_factory, settings)` as the stream-consumer task, started with
`core_shared.background_tasks.start_logged_task` so a consumer that crashes is logged the moment
it dies rather than only at shutdown. `on_shutdown`
cancels and reaps that task (handling `CancelledError`, and surfacing a crash even for an
already-completed task) and, when `close_session_factory` is set, disposes the session
factory's bound engine (releasing the connection pool — an `async_sessionmaker` has no `close`
of its own).

**Consumer startup.** `StreamConsumer.start` creates its consumer group inside its read loop,
the same loop that logs and retries every other Redis failure. A worker or backend that starts
while Redis is down or still loading its dataset (`BusyLoadingError`) therefore keeps retrying
and begins consuming once Redis answers, instead of losing the consumer until the next restart.
`Stream consumer started` is logged only once the group exists. The backend starts all of its
background tasks (relay, sweepers, consumers) with `start_logged_task` too.

```python
# In a worker's ARQ worker module
from typing import cast

from arq.typing import StartupShutdown, WorkerSettingsBase
from core_shared import (
    SharedARQWorkerSettings,
    build_worker_lifecycle,
    generate_cron_jobs,
    redis_settings_from_url,
)
from .immich_settings import ImmichWorkerSettings
from .stream_consumer_tasks import run_immich_stream_consumer

settings = ImmichWorkerSettings()


async def _consumer(session_factory, settings):
    await run_immich_stream_consumer(
        session_factory=session_factory,
        redis_url=settings.redis_url,
        stream_name=settings.stream_name,
    )


_on_startup, _on_shutdown = build_worker_lifecycle(
    settings=settings, consumer_factory=_consumer
)


class WorkerSettings(SharedARQWorkerSettings, WorkerSettingsBase):
    functions = [sync_immich_people, sync_immich_albums]  # tasks only
    redis_settings = redis_settings_from_url(settings.redis_url)
    # cast to arq's StartupShutdown Protocol — the shared LifecycleHook alias is a
    # positional Callable, which the Protocol's named-`ctx` form rejects.
    on_startup: StartupShutdown = cast("StartupShutdown", _on_startup)
    on_shutdown: StartupShutdown = cast("StartupShutdown", _on_shutdown)
    cron_jobs = generate_cron_jobs(
        periodic_sync_all_immich_accounts,
        enable_periodic_sync=settings.enable_periodic_sync,
        sync_interval_hours=settings.sync_interval_hours,
    )
```

The leaf also inherits `arq.typing.WorkerSettingsBase` so `run_worker` accepts it nominally.
As with `redis_settings_from_url`, `arq` is imported lazily (only `generate_cron_jobs` needs
it), so `import core_shared` works without `arq` installed.

> **Subtlety — defaults must coincide with arq's, or be redeclared on the leaf.** arq builds the
> worker via `get_kwargs`, which reads only the **leaf** `WorkerSettings.__dict__` (inherited
> `SharedARQWorkerSettings` attributes are invisible to it) and falls back to arq's own `Worker`
> defaults for anything absent. The shared defaults for `job_timeout` (300), `keep_result` (3600)
> and `max_tries` (5) equal arq's, so inheritance is behaviourally transparent. `health_check_interval`
> is the exception (shared 30 vs arq 3600): a worker that wants 30 must **redeclare it on the leaf**
> (e.g. snipeit). google/strava never set it and stay on arq's 3600. Any genuine override
> (`google` `job_timeout=600`, `strava` `max_tries=20`/`max_jobs=5`, `google` `max_jobs`) is
> declared on the leaf with a comment.

> **Rollout (iteration 14, ITER14-002).** The toolkit is **additive** in Phase 1 — it lands
> in `core_shared` behind no runtime path, fully unit-tested. Phase 2 migrates `google`/`strava`
> onto it and Phase 3 migrates `immich`/`snipeit`, deleting each worker's hand-written
> startup/shutdown, inline cron, and `_parse_redis_url` in the same phase.

## Security Considerations

### Credential Management
- OAuth tokens stored encrypted in database
- API keys in environment variables per worker
- Automatic token refresh handling
- Credential isolation per integration
- No shared secrets between integrations

### Data Privacy
- External data references only (no copies of sensitive data)
- User consent required for each integration
- Granular permission controls
- Audit logging for all external API calls

## Production Resilience Patterns

### Mandatory Idempotency Implementation

**Critical Requirement**: Every worker operation MUST be idempotent to handle message redelivery safely.

#### Idempotency Strategy
```python
async def sync_external_entity(user_id: str, external_id: str, integration_source: str):
    """
    Idempotent sync operation using SyncMetadata for state tracking.
    Safe to retry - will not create duplicates or corrupt data.
    """
    with session_factory() as session:
        # 1. Begin transaction for atomic operation
        with session.begin():
            # 2. Check existing sync state
            sync_metadata = session.query(SyncMetadata).filter_by(
                user_id=user_id,  # links are per owner
                integration_source=integration_source,
                external_id=external_id
            ).with_for_update().first()  # Lock for concurrent safety

            # 3. Fetch current external data
            external_data = await fetch_external_data(external_id)
            current_hash = calculate_version_hash(external_data)

            # 4. Skip if already processed with same version
            if sync_metadata and sync_metadata.version_hash == current_hash:
                logger.info(f"Skipping {external_id}, already synced",
                           extra={"external_id": external_id, "version_hash": current_hash})
                return SyncResult.ALREADY_SYNCED

            # 5. Perform sync work (create/update internal entities)
            try:
                internal_entity = await sync_to_internal_model(external_data)

                # 6. Update sync metadata atomically
                if sync_metadata:
                    sync_metadata.version_hash = current_hash
                    sync_metadata.last_synced_at = datetime.utcnow()
                    sync_metadata.sync_status = SyncStatus.SUCCESS
                    sync_metadata.error_message = None
                else:
                    session.add(SyncMetadata(
                        user_id=user_id,
                        integration_source=integration_source,
                        external_id=external_id,
                        internal_id=internal_entity.id,
                        version_hash=current_hash,
                        last_synced_at=datetime.utcnow(),
                        sync_status=SyncStatus.SUCCESS
                    ))

                return SyncResult.SUCCESS

            except Exception as e:
                # 7. Record failure in sync metadata
                if sync_metadata:
                    sync_metadata.sync_status = SyncStatus.FAILED
                    sync_metadata.error_message = str(e)
                else:
                    session.add(SyncMetadata(
                        user_id=user_id,
                        integration_source=integration_source,
                        external_id=external_id,
                        sync_status=SyncStatus.FAILED,
                        error_message=str(e),
                        last_synced_at=datetime.utcnow()
                    ))
                raise  # Re-raise for ARQ retry handling
```

### Retry and Dead Letter Queue Strategy

#### ARQ Retry Configuration
```python
# In worker.py
from arq import create_pool
from arq.connections import RedisSettings
import asyncio

class WorkerSettings:
    functions = [sync_google_contacts, sync_contact_batch]

    # Retry Strategy
    max_tries = 5                    # Total attempts (1 initial + 4 retries)
    retry_delay = 60                 # Base delay between retries (seconds)

    # Exponential backoff with jitter
    def retry_delay_func(retry_count: int) -> float:
        """
        Exponential backoff: 60s, 120s, 240s, 480s
        With jitter to prevent thundering herd
        """
        import random
        base_delay = 60 * (2 ** retry_count)
        jitter = random.uniform(0.8, 1.2)  # ±20% jitter
        return min(base_delay * jitter, 900)  # Cap at 15 minutes

    # Job lifecycle
    job_timeout = 600                # 10 minute timeout per job
    keep_result = 3600               # Keep results for 1 hour

    # Health check
    health_check_interval = 30       # Health check every 30 seconds
```

#### Dead Letter Queue Monitoring
```python
# In monitoring/dlq_monitor.py
async def monitor_dlq():
    """
    Monitor dead letter queue and alert on poison pill messages.
    Run as separate monitoring process.
    """
    redis = await create_pool(RedisSettings())

    while True:
        # Check DLQ depth
        dlq_length = await redis.llen('arq:dlq')

        if dlq_length > 10:  # Alert threshold
            await send_alert(f"DLQ has {dlq_length} failed jobs")

            # Log failed job details for analysis
            failed_jobs = await redis.lrange('arq:dlq', 0, 5)
            for job in failed_jobs:
                logger.error("DLQ job analysis needed",
                           extra={"job_data": job, "dlq_length": dlq_length})

        await asyncio.sleep(300)  # Check every 5 minutes
```

### Transactional Outbox Pattern

**Critical for Data Consistency**: Ensures atomic database updates and event publishing.

#### Implementation Pattern
```python
# In core_shared/models/outbox.py
class OutboxEvent(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    event_type: str                  # 'contact.created', 'sync.completed'
    aggregate_id: UUID               # ID of the entity that changed
    event_data: dict                 # JSON payload
    created_at: datetime = Field(default_factory=datetime.utcnow)
    relayed_at: Optional[datetime] = None  # Set when published to Redis Stream
    retry_count: int = 0

# In integration service
async def sync_contact_with_outbox(contact_data: dict):
    """
    Sync contact and publish event atomically using outbox pattern.
    """
    with session_factory() as session:
        with session.begin():
            # 1. Update contact in database
            contact = await update_contact(session, contact_data)

            # 2. Add event to outbox in SAME transaction
            outbox_event = OutboxEvent(
                event_type='contact.synced',
                aggregate_id=contact.id,
                event_data={
                    'contact_id': str(contact.id),
                    'integration_source': 'google',
                    'sync_timestamp': datetime.utcnow().isoformat()
                }
            )
            session.add(outbox_event)

            # 3. Both operations commit together or fail together
            # No risk of database update without event or vice versa
```

#### Outbox Relay
```python
# In app/infrastructure/events/outbox_relay.py
async def run_outbox_relay_loop():
    """
    Reliable event relay that publishes outbox events to a Redis Stream.
    Runs as a FastAPI lifespan background task.
    """
    while True:
        async with engine.begin() as conn:
            # Get unrelayed events
            events = await repository.get_unrelayed_events()

            for event in events:
                try:
                    # Publish to Redis Stream (pms:domain-events)
                    await stream_client.publish(event)

                    # Mark as relayed
                    await repository.mark_as_relayed(event.event_id)

                except Exception as e:
                    logger.error("Failed to relay event",
                               event_id=event.event_id, error=str(e))

        await asyncio.sleep(10)  # Poll every 10 seconds
```

### Redis Stream Consumer Architecture

The `OutboxRelay` publishes events to a Redis Stream (`pms:domain-events`) and independent
consumers handle all event processing. Each consumer group processes independently, providing
failure isolation. Events that exceed `max_delivery_count` are routed to a `dead_letter_events`
table via the `DeadLetterConsumerMixin`.

#### Consumer Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│ OutboxRelay (FastAPI lifespan task)                                │
│   - Polls outbox_events WHERE relayed_at IS NULL                  │
│   - XADD to pms:domain-events stream                             │
│   - Marks rows as relayed                                         │
└──────────────────────────┬─────────────────────────────────────────┘
                           │ Redis Stream (pms:domain-events)
                           │
      ┌──────────┬─────────┼──────────┬────────────────────┐
      │          │         │          │                    │
      ▼          ▼         ▼          ▼                    ▼
┌──────────┐ ┌────────┐ ┌──────────┐ ┌──────────────┐ ┌──────────┐
│ search-  │ │summary-│ │ inbound- │ │ google-      │ │ (future) │
│ indexer  │ │generat-│ │ processor│ │ worker       │ │ Phase 4  │
│ consumer │ │or      │ │ consumer │ │ consumer     │ │ cleanup  │
│ group    │ │consumer│ │ group    │ │ group        │ │          │
│          │ │group   │ │          │ │              │ │          │
│ Handles: │ │Handles:│ │ Handles: │ │ Handles:     │ │          │
│ •Contact*│ │•Contact│ │•contact.*│ │•JournalC/U/D │ │          │
│ •Journal*│ │ Summary│ │•journal_ │ │•TagUpdated   │ │          │
│ •Tag*    │ │ Refresh│ │ event.*  │ │•TagDeleted   │ │          │
│ •Import- │ │ Request│ │•journal_ │ │              │ │          │
│  antDate*│ │        │ │ review.* │ │ → ARQ broad- │ │          │
│          │ │        │ │          │ │   cast to    │ │          │
│          │ │        │ │          │ │   Google     │ │          │
│          │ │        │ │          │ │   worker     │ │          │
└──────────┘ └────────┘ └──────────┘ └──────────────┘ └──────────┘
```

#### Key Components

| Component | Module | Consumer Group | Responsibility |
|-----------|--------|----------------|----------------|
| `SearchIndexerConsumer` | `app.infrastructure.events.search_indexer_consumer` | `search-indexer` | MeiliSearch indexing. Indexes contacts and journals only — **task events are permanently ignored**: no task type is in its pattern list and `SearchIndexer.process_event` has no branch for one, so a task event is skip-acknowledged rather than dead-lettered. That is the specification's *"tasks are not indexed and do not appear in global search"*, and it is pinned by tests at both levels rather than left to hold by construction |
| `HistoryProjectionConsumer` | `app.infrastructure.events.history_projection_consumer` | `history-projection` | Field-level activity history projection for contacts, journals and tasks (idempotent; see [Activity History Spec](../product-specifications/activity-history-product-specification.md) / [Iteration 12](../tasks/iteration-12-activity-history.md)). **Every** task event type is projected under `entity_type='task'` — `TaskCreated`, `TaskUpdated`, `TaskDueJournalRetargeted`, `TaskJournalLinked`, `TaskJournalUnlinked`, `TaskDeleted` (ITER18-003 Phases 6–7) and `TaskJournalLinksRepointed` (Phase 10, the re-point a **journal merge** performs on every task the absorbed journal held; it shares `TaskUpdated`'s handler because it carries `changed_fields` for that purpose) — so nothing a task write announces reaches the stream unread, including the one write no task write path performs. **Task-list events** (`TaskListCreated`, `TaskListUpdated`; ITER21-001 Phase 7) are projected under their own `entity_type='task_list'`, keyed on the list id, with the owner stamped on every row; the subscription is derived from `TASK_LIST_EVENT_TYPES` and asserted against the list events module the same way. The subscription list and `HistoryService._HANDLERS` are asserted against each other in both directions, and against the event classes in `app.core.tasks.models.events`, so a new type fails the suite until it has both halves. **Widening a consumer group's patterns does not recover what it already acknowledged** — a group sees each message once, so the task events published between Phase 1 and the Phase 6/7 deploys were skip-acknowledged and will never be redelivered. `TaskHistoryBackfill` (`app.core.history.services.task_history_backfill`) repairs those at application start by re-projecting the retained `outbox_events` rows through the **same** `HistoryService`, and fills `field_history.user_id` on task rows written before that column existed. It re-projects the task-list types too, which the group skip-acknowledged from ITER21-001 Phase 3 until Phase 7 subscribed to them. It is idempotent (`ON CONFLICT DO NOTHING`) and bounded by an anti-join, so it is safe to run beside this consumer and costs one indexed query once the repair is done |
| `SummaryConsumer` | `app.infrastructure.events.summary_consumer` | `summary-generator` | AI contact summary generation + post-generation index update |
| `SummaryInvalidationConsumer` | `app.infrastructure.events.summary_invalidation_consumer` | `summary-invalidation` | Daily summary freshness: marks stale the days a change affects, and **never generates one** — the next read does. Owns what used to run inside `SearchIndexerConsumer` for journal events; it could not stay there, because that consumer permanently ignores task events and a task change makes a summary stale (ITER18-005 Phase 7). Its group is created at the stream's **latest** id rather than `0`: the stream is untrimmed, so the default would replay every event ever published on the deploy that introduces it |
| `InboundEventConsumer` | `app.infrastructure.events.inbound_event_consumer` | `inbound-processor` | Contact sync (`contact.*`), journal sync (`journal_event.*`), Immich album import (`immich_album.*`), and match detection (`journal_review.*`) |
| `GoogleWorkerStreamConsumer` | `integration_workers/google` | `google-worker` | Journal/tag events for Google Calendar sync, and contact events for outbound Google Contacts sync (contact routes derived from `CONTACT_PUSH_EVENT_TYPES`) |
| `StreamConsumer` (base) | `core_shared.stream_consumer` | — | XREADGROUP loop, event filtering, XACK, retry; declarative route dispatch (see below) |
| `EventRoute` | `core_shared.stream_consumer` | — | Declarative `pattern → handler` route used by route-based consumers |
| `stream_event_to_outbox_event` | `app.infrastructure.events.stream_event_adapter` | — | Converts `StreamEvent` → `OutboxEvent` for reuse of existing processors |
| `DeadLetterConsumerMixin` | `app.infrastructure.events.dead_letter_consumer_mixin` | — | Persists permanently failed events to `dead_letter_events` table |

#### Stream-Consumer Route Registration

The standard way a worker declares which domain events it consumes is a **route table** — a
list of `EventRoute(pattern, handler)` entries passed to `StreamConsumer(..., routes=[...])`. The
shared `core_shared.stream_consumer` infrastructure runs the `XREADGROUP`/ack/retry loop and
dispatches each matched event to the **first** route whose pattern matches; events matching no
route pattern are acknowledged immediately. Pattern matching follows `event_type_matches`:

- **Prefix match** — a pattern ending in `.` (e.g. `"strava."`) matches any event type with that
  prefix.
- **Exact match** — a pattern without a trailing `.` (e.g. `"ContactCreated"`) matches exactly.

```python
from core_shared import EventRoute, StreamConsumer

consumer = StreamConsumer(
    stream_client=stream_client,
    stream_name="pms:domain-events",
    group_name="example-worker",
    consumer_name="example-worker-1",
    routes=[
        EventRoute("ContactCreated", handle_contact_event),
        EventRoute("strava.", handle_strava_event),  # prefix route
    ],
)
```

When `routes` are supplied and `event_type_patterns` is omitted, the consumed-event set is derived
from the route patterns, so **the route table is the single, reviewable source of truth** for what
a worker consumes. Failure isolation and at-least-once semantics are unchanged: a handler that
raises leaves its event unacknowledged for retry via the pending-entries path.

A handler is an `async def handler(event: StreamEvent) -> None`. For backward compatibility during
migration, the legacy path — subclassing `StreamConsumer` and overriding `_handle_event` with
`event_type_patterns` — remains fully supported; route-based and override-based consumers coexist.

The `google` and `immich` workers have been migrated to declarative route tables (see their
`stream_consumer_tasks.py` and the "Stream Consumer" section in each worker `README.md`); `strava`
and `snipeit` follow in a later phase.

### Inbound Sync Flow (Pulling Data from External Systems)

**Critical Architecture Pattern**: The outbox pattern is used for BOTH outbound events (local → external) AND inbound sync processing (external → local).

#### Two-Way Sync Architecture

The system supports bidirectional synchronization:

1. **Outbound Sync** (Local Changes → External Systems)
   - User updates contact in local database
   - Domain event triggers worker task
   - Worker pushes changes to external API (e.g., Google Contacts), in the accounts of the
     contact's owner only (see [Shared Models](#1-shared-models-core_shared-package))

2. **Inbound Sync** (External Systems → Local Database)
   - Worker pulls data from external API (periodic, manual, or webhook-triggered)
   - Worker creates OutboxEvent records for each external entity
   - OutboxRelay publishes events to the Redis Stream
   - InboundEventConsumer processes events via its consumer group
   - Domain services create/update local entities

#### The two halves meet: echoes and permanent rejections

The two directions share one event stream, so **an inbound sync's own writes come
back round to the outbound push**. Applying an external entity locally publishes
an ordinary domain event, and the worker that consumes those events is the same
worker that just fetched the entity. A worker must therefore not push back what
it applied itself: it reads the event's provenance (`event_data["source"]`, or
`changed_by` where a worker has no `Provenance` of its own) and skips its own.
The Google calendar push skips `google_calendar`; the Snipe-IT worker skips
`snipeit_maintenance`. The guard is on the *event's* provenance rather than the
entity's origin, so a user's later edit to an imported entity still syncs.

The other half is knowing when a provider's refusal is **final**. Raising leaves
the stream message unacknowledged, so the consumer redelivers it until it
dead-letters — right for a timeout or a 500, wrong for a rejection that no retry
can change. A permanently rejected push is acknowledged instead: the failure is
recorded on the link (`sync_status = 'errored'`) so the divergence is visible,
and the handler returns rather than raises. Google Calendar's
`eventTypeRestriction` is this case — birthday and from-Gmail events are derived
by Google and accept almost no change.

#### Inbound Sync Flow Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│ Integration Worker (Isolated Process)                              │
│                                                                     │
│  1. Periodic/Manual Trigger                                        │
│     ↓                                                               │
│  2. sync_google_contacts(ctx, email, sync_type)                   │
│     ↓                                                               │
│  3. Fetch contacts from Google API                                 │
│     ↓                                                               │
│  4. For each contact:                                              │
│     - Create OutboxEvent with event_type='contact.created'         │
│     - Store Google Person data in event_data                       │
│     - Commit to database                                           │
│                                                                     │
│  ⚠️  Worker does NOT directly create/update Contact entities       │
└─────────────────────────────────────────────────────────────────────┘
                              ↓
                    OutboxEvent Table
                              ↓
┌─────────────────────────────────────────────────────────────────────┐
│ Main Application (FastAPI Process)                                 │
│                                                                     │
│  5. OutboxRelay publishes events to Redis Stream                    │
│     ↓                                                               │
│  6. InboundEventConsumer picks up contact.* events                  │
│     ↓                                                               │
│  7. JournalOutboxEventProcessor.process_event(event)                │
│     ↓                                                               │
│  8. Transform Google Person → Contact entity                        │
│     (using GoogleContactTransformer)                               │
│     ↓                                                               │
│  9. Create/Update Contact via ContactService                        │
│     ↓                                                               │
│ 10. ACK the stream message                                          │
└─────────────────────────────────────────────────────────────────────┘
```

#### Implementation: Worker Side (Inbound Sync)

```python
# In integration_workers/google/worker.py

async def sync_google_contacts(
    ctx: dict[str, Any],
    google_account_email: str,
    sync_type: str = "smart"
) -> dict[str, Any]:
    """
    Pull contacts from Google and create OutboxEvents for processing.

    This task:
    1. Fetches contacts from Google API
    2. Creates OutboxEvent records (NOT Contact entities directly)
    3. Returns sync metrics

    The actual Contact creation happens in the main app via InboundEventConsumer.
    """
    logger.info("Starting Google Contacts sync", email=google_account_email)

    # Get database session from worker context
    session = ctx['session']

    # Fetch contacts from Google API
    google_client = await get_google_client(session, google_account_email)
    contacts = await google_client.fetch_contacts()

    # Create OutboxEvent for each contact
    for person in contacts:
        outbox_event = OutboxEvent(
            event_type='contact.created',  # or 'contact.updated'
            aggregate_id=None,  # Will be set when Contact is created
            event_data={
                'google_account_email': google_account_email,
                'person_data': person.to_dict(),  # Full Google Person object
                'integration_source': 'google',
                'external_id': person.resource_name
            },
            retry_count=0,
            max_retries=3
        )
        session.add(outbox_event)

    session.commit()

    logger.info(
        "Created outbox events for Google contacts",
        count=len(contacts),
        email=google_account_email
    )

    return {
        'status': 'success',
        'contacts_fetched': len(contacts),
        'events_created': len(contacts)
    }
```

#### Implementation: Main App Side (Event Processing)

```python
# In backend/app/infrastructure/events/outbox_processor.py

class OutboxProcessor:
    """Processes outbox events in the main application."""

    async def process_events(self) -> None:
        """Process unprocessed events from outbox table."""
        async with engine.begin() as conn:
            repository = OutboxRepository(conn)
            events = await repository.get_unprocessed_events(limit=50)

            for event in events:
                try:
                    # Route contact.* events to OutboxEventProcessor
                    if event.event_type.startswith("contact."):
                        await self._process_contact_event(event, conn)
                    else:
                        # Other events (search indexing, etc.)
                        await search_indexer.process_event(event)

                    # Mark as processed
                    await repository.mark_as_processed(event.event_id)

                except Exception as e:
                    logger.error("Failed to process event", event_id=event.event_id)
                    await repository.increment_retry_count(event.event_id)

# In backend/app/core/integrations/outbox_event_processor.py

class OutboxEventProcessor:
    """Processes contact sync events from integration workers."""

    def __init__(
        self,
        contact_service: ContactService,
        transformer: GoogleContactTransformer,
        db_connection: AsyncConnection
    ):
        self.contact_service = contact_service
        self.transformer = transformer
        self.db_connection = db_connection

    async def process_event(self, event: OutboxEvent) -> dict[str, Any]:
        """Process a single outbox event."""
        if event.event_type == "contact.created":
            return await self._process_contact_created(event)
        elif event.event_type == "contact.updated":
            return await self._process_contact_updated(event)
        else:
            raise OutboxEventProcessingError(f"Unknown event type: {event.event_type}")

    async def _process_contact_created(self, event: OutboxEvent) -> dict[str, Any]:
        """Transform Google Person data and create local Contact."""
        # Extract Google Person data from event
        person_data = event.event_data['person_data']
        google_account_email = event.event_data['google_account_email']
        external_id = event.event_data['external_id']

        # Transform Google Person to Contact entity
        contact_data = self.transformer.transform_person(person_data)

        # Create Contact via domain service
        contact = await self.contact_service.create_contact(
            user_id=user_id,
            contact_data=contact_data,
            db_connection=self.db_connection
        )

        # Create sync metadata
        await self._create_sync_metadata(
            contact_id=contact.id,
            external_id=external_id,
            integration_source='google',
            version_hash=calculate_hash(person_data)
        )

        logger.info(
            "Created contact from Google sync",
            contact_id=contact.id,
            external_id=external_id
        )

        return {'contact_id': str(contact.id), 'status': 'created'}
```

#### Why This Architecture?

**Contract Enforcement with Pydantic:**
- Both the integration worker (producer) and backend `OutboxEventProcessor` (consumer) MUST enforce strict contract boundaries using Pydantic models.
- When extracting nested event data (like `fitness_data` or `gpx_xml`), use Pydantic `BaseModel.model_validate()` to catch malformed payloads early, skipping or failing gracefully if constraints (like string length or required fields) are violated.

**Separation of Concerns:**
- Worker handles API communication, pagination, and transformation.
- Core handles domain logic, validation, and database persistence.
- Redis streams handle reliable delivery and retry logic.

**Reliability:**
- OutboxEvent provides transactional guarantee
- If worker crashes after creating events, they're still processed
- If main app crashes, events remain in outbox for retry

**Dependency Isolation:**
- Workers don't need domain service dependencies
- Main app doesn't need external API client dependencies
- Each can be deployed/scaled independently

**Testability:**
- Worker tests focus on API integration
- Domain tests focus on business logic
- Event processing can be tested independently

## Observability and Monitoring

### Structured Logging with Context Propagation

**Critical for Debugging**: All services must use structured logging with correlation IDs.

#### Logging Configuration
```python
# In core_shared/logging/config.py
import structlog
import uuid
from contextvars import ContextVar

# Context variables for request tracing
trace_id_var: ContextVar[str] = ContextVar('trace_id', default='')
job_id_var: ContextVar[str] = ContextVar('job_id', default='')
worker_id_var: ContextVar[str] = ContextVar('worker_id', default='')

def configure_logging():
    """
    Configure structured logging for all services.
    """
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            add_trace_context,
            structlog.processors.JSONRenderer()
        ],
        wrapper_class=structlog.make_filtering_bound_logger(20),  # INFO level
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

def add_trace_context(logger, method_name, event_dict):
    """Add tracing context to every log entry."""
    event_dict['trace_id'] = trace_id_var.get()
    event_dict['job_id'] = job_id_var.get()
    event_dict['worker_id'] = worker_id_var.get()
    return event_dict

# Usage in worker
async def sync_task(external_id: str):
    job_id = str(uuid.uuid4())
    job_id_var.set(job_id)
    worker_id_var.set('google-worker')

    logger = structlog.get_logger()
    logger.info("Starting sync task", external_id=external_id)
    # All subsequent logs will include job_id and worker_id
```

### Key Metrics (Golden Signals)

#### Metrics Collection
```python
# In core_shared/metrics/collector.py
from prometheus_client import Counter, Histogram, Gauge

# Job processing metrics
job_duration = Histogram(
    'worker_job_duration_seconds',
    'Time spent processing jobs',
    ['worker_type', 'job_type', 'status']
)

job_total = Counter(
    'worker_jobs_total',
    'Total number of jobs processed',
    ['worker_type', 'job_type', 'status']
)

queue_depth = Gauge(
    'worker_queue_depth',
    'Number of jobs waiting in queue',
    ['worker_type']
)

# Usage in worker
@job_duration.labels(worker_type='google', job_type='sync', status='success').time()
async def sync_contact(contact_id: str):
    try:
        # ... sync logic ...
        job_total.labels(worker_type='google', job_type='sync', status='success').inc()
    except Exception:
        job_total.labels(worker_type='google', job_type='sync', status='error').inc()
        raise
```

## Operational Readiness

### Graceful Shutdown Pattern

**Critical for Data Integrity**: Workers must complete in-flight jobs before termination.

#### Implementation
```python
# In worker.py
import signal
import asyncio
from typing import Optional

class GracefulWorker:
    def __init__(self):
        self.shutdown_event = asyncio.Event()
        self.current_job: Optional[str] = None

    async def setup_signal_handlers(self):
        """Setup graceful shutdown on SIGTERM/SIGINT."""
        loop = asyncio.get_event_loop()

        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(
                sig,
                lambda: asyncio.create_task(self.shutdown())
            )

    async def shutdown(self):
        """Graceful shutdown - finish current job, reject new ones."""
        logger.info("Shutdown signal received, finishing current job")
        self.shutdown_event.set()

        # Wait for current job to complete (max 5 minutes)
        if self.current_job:
            logger.info(f"Waiting for job {self.current_job} to complete")
            await asyncio.sleep(0.1)  # Allow job to finish naturally

        logger.info("Worker shutdown complete")

    async def process_job(self, job_data):
        """Process job with shutdown awareness."""
        if self.shutdown_event.is_set():
            logger.info("Rejecting new job due to shutdown")
            raise Exception("Worker shutting down")

        self.current_job = job_data.get('job_id')
        try:
            # ... actual job processing ...
            pass
        finally:
            self.current_job = None

# Docker configuration for graceful shutdown
# In Dockerfile:
# STOPSIGNAL SIGTERM
#
# In docker-compose.yml:
# stop_grace_period: 300s  # 5 minutes for jobs to complete
```

### Configuration and Secrets Management

#### Secure Configuration Pattern
```python
# In worker configuration
from pydantic import BaseSettings, SecretStr
import boto3

class WorkerSettings(BaseSettings):
    # Database connection
    database_url: SecretStr
    redis_url: str

    # Integration-specific secrets
    google_client_id: str
    google_client_secret: SecretStr

    # Operational settings
    worker_id: str = "google-worker"
    log_level: str = "INFO"
    max_concurrent_jobs: int = 5

    class Config:
        env_file = ".env"

    @classmethod
    def from_secrets_manager(cls, secret_name: str):
        """Load configuration from AWS Secrets Manager."""
        client = boto3.client('secretsmanager')
        response = client.get_secret_value(SecretId=secret_name)
        secrets = json.loads(response['SecretValue'])
        return cls(**secrets)

# Usage
settings = WorkerSettings.from_secrets_manager("prod/google-worker")
```

#### Docker Secrets Integration
```yaml
# docker-compose.prod.yml
version: '3.8'
services:
  google-worker:
    image: personal-mgmt/google-worker:latest
    secrets:
      - google_client_secret
      - database_password
    environment:
      - GOOGLE_CLIENT_ID=your-client-id
      - GOOGLE_CLIENT_SECRET_FILE=/run/secrets/google_client_secret
      - DATABASE_PASSWORD_FILE=/run/secrets/database_password
    deploy:
      restart_policy:
        condition: on-failure
        delay: 30s
        max_attempts: 3

secrets:
  google_client_secret:
    external: true
  database_password:
    external: true
```

### Long-Running Job Management

#### Progress Tracking Pattern
```python
# In core_shared/models/job_progress.py
class JobProgress(BaseModel):
    job_id: UUID
    worker_type: str
    status: JobStatus  # PENDING, RUNNING, COMPLETED, FAILED, CANCELLED
    progress_percent: int = 0
    current_step: str = ""
    total_items: Optional[int] = None
    processed_items: int = 0
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None

# In worker implementation
async def sync_all_contacts(job_id: UUID):
    """Long-running sync with progress tracking."""
    progress = JobProgress(
        job_id=job_id,
        worker_type='google',
        status=JobStatus.RUNNING,
        current_step='Fetching contact list'
    )
    await update_job_progress(progress)

    try:
        # Get total count
        total_contacts = await get_total_contact_count()
        progress.total_items = total_contacts
        progress.current_step = 'Syncing contacts'
        await update_job_progress(progress)

        # Process in batches with progress updates
        for i, contact_batch in enumerate(get_contact_batches()):
            if await is_job_cancelled(job_id):
                progress.status = JobStatus.CANCELLED
                await update_job_progress(progress)
                return

            await sync_contact_batch(contact_batch)

            # Update progress every batch
            progress.processed_items = (i + 1) * BATCH_SIZE
            progress.progress_percent = min(
                int((progress.processed_items / total_contacts) * 100),
                100
            )
            await update_job_progress(progress)

        progress.status = JobStatus.COMPLETED
        progress.completed_at = datetime.utcnow()
        await update_job_progress(progress)

    except Exception as e:
        progress.status = JobStatus.FAILED
        progress.error_message = str(e)
        progress.completed_at = datetime.utcnow()
        await update_job_progress(progress)
        raise
```

#### Job Cancellation Support
```python
# API endpoint for job cancellation
@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: UUID):
    """Cancel a running integration job."""
    await mark_job_cancelled(job_id)
    return {"message": "Job cancellation requested"}

# Worker checks for cancellation
async def sync_contact_batch(contacts):
    for contact in contacts:
        # Check for cancellation before each contact
        if await is_job_cancelled(current_job_id):
            logger.info("Job cancelled, stopping sync")
            return

        await sync_single_contact(contact)
```

## Pluggable Integration Registry

### Overview

The **Integration Registry** provides a unified API for listing all registered integrations and their current status. Instead of individual status endpoints per integration (e.g. `/api/integrations/google/contacts/status`), the registry aggregates information from all providers into a single response.

### Architecture

```
┌─────────────────────────────┐
│  GET /api/integrations      │
│  (IntegrationsController)   │
└───────┬─────────────────────┘
        │
        ▼
┌─────────────────────────────┐
│ IntegrationRegistryService  │  ← Aggregates results from all providers
│                             │     Error-isolating: one provider failure
│                             │     does not affect others
└───────┬─────────────────────┘
        │  list[IntegrationProvider]
        ├────────────────────────┐
        ▼                        ▼
┌──────────────────┐   ┌──────────────────┐
│ GoogleIntegration │   │ StravaIntegration │  (future)
│    Provider       │   │    Provider       │
└──────────────────┘   └──────────────────┘
```

### Provider Protocol

Every integration must implement the `IntegrationProvider` protocol:

```python
class IntegrationProvider(Protocol):
    async def get_integration_info(
        self, user_id: str, connection: AsyncConnection
    ) -> IntegrationInfo:
        ...
```

`IntegrationInfo` is a frozen dataclass containing:

| Field | Type | Description |
|-------|------|-------------|
| `id` | `str` | Unique integration identifier (e.g. `"google"`) |
| `name` | `str` | Human-readable name |
| `status` | `IntegrationStatus` | `connected`, `disconnected`, `error`, `token_expired` |
| `capabilities` | `list[IntegrationCapability]` | `contacts_sync`, `calendar_sync`, `activity_import` |
| `sync_summary` | `SyncSummary` | `last_sync_time`, `sync_count`, `error_count` |
| `needs_reauth` | `bool` | Token expired or revoked |
| `needs_reconsent` | `bool` | Missing required OAuth scopes |

### DI Registration

Providers are registered as a `list[IntegrationProvider]` via Dishka. The registry service receives this list at construction time:

```python
# In app/infrastructure/di/integrations.py
@provide(scope=Scope.APP)
def provide_integration_registry_service(
    google_provider: GoogleIntegrationProvider,
) -> IntegrationRegistryService:
    return IntegrationRegistryService(providers=[google_provider])
```

### Error Isolation

If a provider raises an exception, the registry returns an error entry for that integration and continues querying remaining providers:

```python
IntegrationInfo(
    id=integration_id,
    name=integration_id.title(),
    status=IntegrationStatus.ERROR,
)
```

### REST API: `GET /api/integrations`

Returns a JSON API response listing all registered integrations:

```json
{
  "data": [
    {
      "id": "google",
      "type": "integration",
      "attributes": {
        "status": "connected",
        "capabilities": ["contacts_sync", "calendar_sync"],
        "sync_summary": {
          "last_sync_time": "2024-01-15T10:30:00",
          "sync_count": 42,
          "error_count": 0
        },
        "needs_reauth": false,
        "needs_reconsent": false
      }
    }
  ]
}
```

### MCP Tool: `list_integrations`

The same data is exposed via the MCP `list_integrations` tool in `app/mcp/domains/integrations/tools.py`. It returns `IntegrationListResponse` (`app/mcp/domains/integrations/schemas.py`), published as the tool's output schema, including an AI-friendly `summary` field (e.g. `"1/1 integrations connected"`).

### Adding a New Integration Provider

1. Create a class implementing `IntegrationProvider` (e.g. `StravaIntegrationProvider`, `SnipeItIntegrationProvider`)
2. Register it in the Dishka DI container (`app/infrastructure/di/integrations.py`)
3. Add it to the `providers` list in `provide_integration_registry_service`
4. The REST and MCP endpoints automatically include the new integration

Currently registered providers: `GoogleIntegrationProvider`, `StravaIntegrationProvider`, `SnipeItIntegrationProvider`.

### Adding a New Integration Worker

The steps above register a provider on the backend (REST/MCP surface). To scaffold the
**worker process** itself — its uv project, settings, ARQ lifecycle, stream consumer, tests,
Dockerfile, and CI/release entries on the standardised `core_shared` platform — follow the
[`creating-a-new-worker`](../../.claude/skills/creating-a-new-worker/SKILL.md) skill. It is the
canonical, end-to-end path for adding a worker and keeps a new worker consistent with the shared
surfaces introduced in iteration 14 (`BaseWorkerSettings`, the shared ARQ factory/lifecycle,
stream-consumer registration, `core_shared/testing/` fixtures, the shared tooling config, and the
canonical Dockerfile). `integration_workers/snipeit/` is the reference worker.

## Future Considerations

### Advanced Scalability Patterns
- **Queue-Based Autoscaling**: Scale workers based on queue depth using KEDA
- **Resource Isolation**: Dedicated worker pools for different job types (fast vs. slow)
- **Intelligent Load Balancing**: Route jobs based on worker capacity and job characteristics
- **Horizontal Sharding**: Partition large datasets across multiple worker instances
- **Caching Layers**: Redis-based caching for frequently accessed external data

### Advanced Operational Safety
- **API-Level Rate Limiting**: Protect system from runaway clients and DoS attacks
- **Poison Pill Handling**: Check-in/check-out mechanism to prevent crash loops
- **Canary Deployments**: Gradual rollout of worker updates with automatic rollback
- **Circuit Breaker Pattern**: Fail fast when external services are unavailable
- **Bulkhead Isolation**: Isolate failures to prevent cascade effects

### Additional Integrations
- Communication platforms (Signal, WhatsApp)
- Email providers (Zoho Mail, Gmail)
- Calendar systems (CalDAV)
- Financial services beyond Firefly III
- Social media platforms (Twitter, LinkedIn)
- Productivity tools (Notion, Obsidian)

### Advanced Features
- Real-time sync via webhooks and Server-Sent Events
- Conflict resolution UI with merge strategies
- Integration health dashboard with predictive analytics
- Data export/import tools with format conversion
- Multi-tenant support for shared hosting
- AI-powered data enrichment and deduplication
- Cross-integration data correlation and insights
