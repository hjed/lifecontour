# Database Design - Lifecontour

This document outlines the database approach and initial schema for Lifecontour. The design will evolve through agile iterations as features are implemented.

## PostgreSQL Database Approach

### Design Philosophy
- **Iterative Schema Development**: Start with core tables, expand as features are built
- **PostgreSQL Features**: Leverage JSON columns, full-text search, and advanced indexing
- **Explicit SQL**: Use SQLAlchemy Core with readable SQL queries
- **Migration-Driven**: Schema changes through Alembic migrations

### Ownership

Every row a user creates or syncs has exactly one owner. The rules below are not visible in any one
table's DDL:

- **The owner is a string, not a foreign key.** `user_id` holds the OAuth subject (`VARCHAR(50)`;
  `VARCHAR(255)` on `strava_athlete_mappings` and `journal_merged_aliases`). There is no `users`
  table. The owner is set on insert and never changed.
- **Aggregates carry the owner; their children inherit it.** A table keyed by its parent's id has
  no `user_id`: contact methods, addresses, notes, important dates, relationships and summaries;
  the journal type-data tables; `template_pitches`; `task_intermediate_journals`. A read proves the
  parent is the user's first. A row joining two aggregates (`contact_tags`,
  `journal_tag_assignments`, `journal_contact_relationships`, `task_contacts`) only ever joins two
  of one owner, and a tag hierarchy (`parent_id`) never crosses owners.
- **Two polymorphic tables carry their own owner.** `sync_metadata` names its entity by type and id
  with no foreign key, so it records `user_id` and is unique on
  `(user_id, integration_source, external_id)`: two users' integrations may hold the same external
  id. `field_history.user_id` is set on task rows only (see [Field History](#field-history-table-shared-entity-agnostic)).
- **Names are unique per owner:** `tags` and `journal_tags` case-insensitively, `custom_date_types`
  exactly.

| Area | Owner-bearing tables |
|---|---|
| Contacts | `contacts`, `tags`, `custom_date_types`, `contact_suggestion_ignores`, `contact_import_issues` |
| Journals | `journals`, `journal_tags`, `journal_series`, `journal_series_recurrence_aliases`, `journal_merged_aliases`, `journal_review_items`, `journal_daily_summaries`, `outdoor_activity_dismissals`, `activity_templates`, `gear_items`, `calendars` |
| Tasks | `tasks`, `task_lists`; `field_history` (task rows) |
| Integrations | `sync_metadata`, `sync_jobs`, `pending_entity_mappings`, `strava_athlete_mappings`, `calendar_sync_tokens`, and the per-user credentials and settings: `user_google_auth`, `user_google_integration`, `user_strava_auth`, `user_snipe_it_auth`, `snipeit_settings`, `user_immich_auth` |
| Settings | `user_settings` |

`user_settings` holds one row per user: `timezone` (IANA name), `default_country` (ISO 3166-1
alpha-2, filled in for imported addresses that have no country — #1820) and `theme_palette` (the
frontend colour palette, e.g. `emerald`; a plain string the API validates against `ThemePalette`, so a
new palette needs no migration). All are nullable, and NULL means "not chosen", the same as no row
(#1401); for the palette that renders the default.

`contact_import_issues` holds what an integration import left out of a contact for the user to
review (#1820) - today, a Google address whose AU/US/CA region names no state, province or
territory. Each applied import replaces the contact's rows from that source, so fixing it at the
source clears it; a `dismissed` row stays dismissed while the same payload keeps arriving.

**Known gap:** email uniqueness on `contact_methods` (`0027`, `LOWER(BTRIM(value))`) is
system-wide, because the table has no owner. A second user cannot store an address another user's
contact holds, and the 409 reveals that it exists somewhere. Fixing it needs the owner in the index.

#### Assigning owners to existing rows

Iteration 20 gave already-populated tables an owner. Where a row's use names an owner, that owner
wins, and a row used by two owners makes the migration refuse, naming it. Otherwise
`app/migrations/owner_derivation.py` derives the site's owner from the tables that already record
one (each revision pins its own evidence list):

- exactly one real owner → that owner;
- only synthetic owners (`dev-user`, `debug-client`: local dev, CI, e2e) → that owner, preferring
  `dev-user`;
- no evidence, or more than one real owner → the migration refuses and names what it found. The
  operator then names the owner: `alembic -x <key>=<user_id> upgrade head`.

| Table | Migrations | Owner taken from | `-x` key |
|---|---|---|---|
| `contacts` | `0123` assign, `0124` `NOT NULL` | derivation | `contacts_owner` |
| `sync_metadata` | `0126` assign + per-owner key, `0130` `NOT NULL` + drop the global key | the linked contact, journal or gear item | `sync_metadata_owner` |
| `journal_tags` | `0127` assign, `0128` `NOT NULL`, `0129` per-owner name | the journals carrying it | `journal_tags_owner` |
| `custom_date_types` | `0133` assign, `0134` `NOT NULL` + per-owner name | the contacts whose dates use it | `custom_date_types_owner` |
| `tags` | `0135` assign + `NOT NULL`, `0136` per-owner name | the contacts carrying it | `tags_owner` |

Each key-swap downgrade refuses while two owners share a name or external id, rather than dropping
a row. Earlier, `0106` reassigned rows owned by the synthetic owners to the one real owner.

### Initial Core Tables (Iteration 1)

#### Contacts Table
```sql
CREATE TABLE contacts (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(50) NOT NULL, -- owner; set on insert, never changed
    first_name VARCHAR(100) NOT NULL,
    last_name VARCHAR(100),
    middle_name VARCHAR(100),
    nick_name VARCHAR(100),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
CREATE INDEX idx_contacts_user_id ON contacts(user_id);
```

**Owner** ([Ownership](#ownership)). `SqlContactRepository.save` writes `user_id` only on insert,
and its update matches only a contact that owner holds. Every creation path stamps the acting
user: REST and MCP the signed-in user, the inbound consumer the sync event's `user_id`,
suggestion accept and Immich-conflict "create" the acting user, a merge the survivor's owner.

#### Contact Methods Table
```sql
CREATE TABLE contact_methods (
    id SERIAL PRIMARY KEY,
    contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    method_type VARCHAR(20) NOT NULL CHECK (method_type IN ('email', 'phone')),
    value TEXT NOT NULL,
    label VARCHAR(50), -- e.g., 'work', 'home', 'mobile'
    is_primary BOOLEAN DEFAULT FALSE,
    is_archived BOOLEAN NOT NULL DEFAULT FALSE, -- no longer in use, kept for reference
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(contact_id, method_type, is_primary) WHERE is_primary = TRUE,
    CONSTRAINT ck_contact_methods_archived_not_primary CHECK (NOT (is_primary AND is_archived))
);
```

**Note:** In the application layer, `method_type` is represented as a Python enum (`MethodType.EMAIL`, `MethodType.PHONE`) for type safety, but stored as strings in the database.

**Archived values** (`is_archived`, on methods and addresses alike) are ones the person no longer uses — an old number, a childhood home. They are never primary (the CHECK constraint), never pushed to an integration, and still count wherever a value is matched: search, calendar attendee resolution, contact suggestions and the system-wide email uniqueness index. See [Integration Architecture](integration-architecture.md#archived-contact-values).

#### Contact Addresses Table
```sql
CREATE TABLE contact_addresses (
    id SERIAL PRIMARY KEY,
    contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    label VARCHAR(50), -- e.g., 'home', 'work', 'billing'
    street_line_1 VARCHAR(255) NOT NULL,
    street_line_2 VARCHAR(255),
    locality VARCHAR(100), -- city/town
    region VARCHAR(100), -- state/province/region
    postal_code VARCHAR(20),
    country_code VARCHAR(2) NOT NULL, -- ISO 3166-1 alpha-2
    is_primary BOOLEAN DEFAULT FALSE,
    is_archived BOOLEAN NOT NULL DEFAULT FALSE, -- see contact_methods
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(contact_id, is_primary) WHERE is_primary = TRUE,
    CONSTRAINT ck_contact_addresses_archived_not_primary CHECK (NOT (is_primary AND is_archived))
);
```

#### Contact Notes Table
```sql
CREATE TABLE contact_notes (
    id SERIAL PRIMARY KEY,
    contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

#### Tags Table
```sql
CREATE TABLE tags (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(50) NOT NULL, -- the owner; set on create, never changed
    name VARCHAR(100) NOT NULL,
    parent_id INTEGER REFERENCES tags(id) ON DELETE SET NULL,
    color VARCHAR(7), -- Hex color code
    description TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    CONSTRAINT ck_tags_name_format CHECK (name ~ '^[a-zA-Z0-9_&-]+(/[a-zA-Z0-9_&-]+)*$')
);
CREATE INDEX idx_tags_user_id ON tags (user_id);
-- Names are unique per owner, case-insensitively.
CREATE UNIQUE INDEX uq_tags_user_id_name_lower ON tags (user_id, LOWER(name));
```

Contact tags are owned, and a tag's `parent_id` names a tag of the same owner only
([Ownership](#ownership)).

#### Custom Date Types Table
```sql
CREATE TABLE custom_date_types (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    user_id VARCHAR(50) NOT NULL,           -- the owner (OAuth subject); no FK
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_custom_date_types_user_id_name UNIQUE (user_id, name)
);
CREATE INDEX idx_custom_date_types_user_id ON custom_date_types (user_id);
```

A user's own labels for important dates (`contact_important_dates.custom_date_type_id`, required
when `date_type = 'custom'`). Each type has one owner, and names are unique per owner and
case-sensitive, so two users may each hold a `Sobriety` type. A date may only carry a type its
contact's owner owns; the important-date INSERT and UPDATE check that in SQL and write nothing
otherwise.

#### Contact Tags Junction Table
```sql
CREATE TABLE contact_tags (
    id SERIAL PRIMARY KEY,
    contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(contact_id, tag_id)
);
```

A contact only ever holds its owner's tags: `ContactRepository.assign_tag` inserts its row only
when the contact and the tag share an owner.

#### Field History Table (shared, entity-agnostic)

Field-level activity history is recorded in a single entity-agnostic `field_history`
table shared by both the contacts and journals domains (introduced as
`contact_field_history` and generalised/renamed to `field_history` in migration
`0087` — see [Iteration 12](../tasks/iteration-12-activity-history.md)). Every row
records a single field change to some entity, identified by an
`(entity_type, entity_id)` pair, with provenance (`source`) and an optional
originating `event_id`.

```sql
CREATE TABLE field_history (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(50) NOT NULL, -- 'contact', 'contact_method', 'journal', 'route', 'gear_item', 'task', 'task_list', ...
    entity_id INTEGER NOT NULL,
    field_name VARCHAR(100) NOT NULL, -- field that changed; marker fields for create/delete/type changes
    old_value TEXT,
    new_value TEXT,
    changed_by VARCHAR(100), -- user/agent identifier
    source VARCHAR(50) NOT NULL DEFAULT 'system', -- Provenance: ui, mcp, google_contacts, google_calendar, strava, immich, summary_regeneration, system
    event_id VARCHAR, -- originating domain event id; NULL for the synchronous contact dual-write
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(), -- set from event.occurred_at by the projection
    user_id VARCHAR(50) -- owner of the entity; TASK AND TASK-LIST ROWS ONLY (migration 0107; task lists since ITER21-001 Phase 7)
);

-- Idempotency for the event-driven history projection: re-delivered events never
-- duplicate rows. NULL event_ids are treated as distinct by PostgreSQL, so the
-- synchronous contact dual-write (event_id = NULL) is never deduplicated.
CREATE UNIQUE INDEX ux_field_history_event_dedup
    ON field_history (event_id, entity_type, entity_id, field_name);

-- Added with user_id (0107): the owner lookup and the 'task' aggregation
-- predicate both filter on this pair, as do the journal and contact aggregate
-- reads, which previously had no index for it.
CREATE INDEX idx_field_history_entity ON field_history (entity_type, entity_id);
```

**`user_id` is deliberately half-populated, and the reason is deletion.** Every
history read authorises the same way — load the aggregate under its owner — and
for journals and contacts that is enough: a hard-deleted contact's history is
meant to be unreachable. **A task's is not.** `TaskService.delete_task` removes the row while the `TaskDeleted`
event projects a `__deleted__` marker, so a task-scoped read has to answer *"is
this yours?"* with nothing left to load. The owner therefore rides on the row,
stamped by the projection from the event payload (every task event carries
`user_id`) rather than from the `tasks` table, which may already be gone when
the projection runs. Journal and contact rows carry NULL here and need nothing:
stamping them would imply a check nothing performs. `HistoryService._owner_for`
derives it from the entity type in one place, so a future task event type cannot
land with unowned rows. Not to be confused with `changed_by`, which records who
*acted* — an assistant editing your task writes `changed_by = 'mcp'` on a row
that is still yours.

Historic rows are repaired by `TaskHistoryBackfill`, which runs once at
application start. It fills `user_id` on task rows written before the column
existed **and** re-projects task events the `history-projection` group
acknowledged before its patterns matched them (ITER18-003 Phases 6–7 widened
those patterns, but a consumer group sees each message only once, so events
published before the deploy are never redelivered). Both halves read
`outbox_events`, which retains every event forever. It is idempotent and bounded
by an anti-join, so a repaired database pays one indexed query per start.

Reads are aggregated per root entity via a pluggable aggregation strategy
(`HistoryAggregationStrategy`): the `contact` strategy resolves the contact plus all
its related sub-entities; a `journal` strategy is added in ITER12-002 and a
`task` strategy in ITER18-003 Phase 8. The `task` predicate deliberately does
**not** join to `tasks` — that join would silently empty a deleted task's feed,
which is the one thing this surface exists to serve. A `task_list` strategy
(ITER21-001 Phase 8) is the same shape — `entity_type = 'task_list' AND
entity_id = :root_id`, no join to `task_lists` — because lists will be
hard-deleted too. Both reads authorise on the rows' own `user_id` first and fall
back to the owner-scoped live row only when no row carries an owner yet
(`OwnerScopedHistory`, `app/core/history/services/owner_scoped_history.py`).

**The `contact` predicate reaches one row that is not a contact row.**
ITER18-003 Phase 9 adds a branch matching `entity_type = 'task'` and
`field_name = 'contact:' || :root_id_text`, so a task linked to a person appears
on their activity history as the read-only record the specification's *Contacts
on tasks* asks for. Three properties of that branch are deliberate:

- **It keys on the field name, never on `task_contacts`.** The link row cascades
  away when the task is hard-deleted and disappears when the task is unlinked, so
  a joined predicate would erase what the feed had already recorded. Same
  argument as the `task` predicate above, one level out.
- **It is equality, not a prefix match** — `contact:1` must not match
  `contact:12`.
- **The link rows are reached, and the delete marker of a task they name.** A
  task's text, status and retarget rows stay on its own history: the
  specification allows two working surfaces, and a person's page is not a third
  (ITER18-003 open decision 3). A hard delete is the exception, because it is
  not progress — it is the end of the thing the record points at, and without it
  the feed keeps "linked to a task" for ever for a task that no longer exists.
  That second branch is narrowed by a subquery over `field_history` itself: the
  link row is the only record of the link that survives the task.

Because the field name carries the root id, the strategy contract gained a
second bind. `SqlFieldHistoryRepository` supplies **both** `:root_id` (integer)
and `:root_id_text` on every aggregate read and count, whether or not the
strategy names the second — reusing the integer bind inside a string
concatenation would ask PostgreSQL to infer two types for one parameter.

A task row on a contact's feed is **named** by the read, not by the row.
`ContactHistoryService` stamps `entity_label` on the task rows of each page from
`FieldHistoryRepository.get_task_labels`, which resolves a task's newest `text`
row (falling back to its `__created__` marker) in one query. It reads
`field_history` rather than `tasks` for the same reason the predicate does not
join it: the entry that most needs a name is the one a hard-deleted task left
behind. `entity_label` is never stored, and is null wherever a row names itself.

Both task branches, and the delete branch's subquery, filter on
`user_id = :reader_user_id`: task rows record their owner, while the contact rows
are reached only after the contact was read under its owner.

On contact merge (ITER13-004), `FieldHistoryRepository.repoint_entity_history` moves the
source contact's top-level (`entity_type='contact'`) rows onto the survivor so the unified
record carries both contacts' audit trail. It is a single copy-then-delete statement that
respects `ux_field_history_event_dedup` via `ON CONFLICT DO NOTHING`, preserving each row's
`event_id` / `created_at` / `source` / `changed_by`. Sub-entity rows are untouched — they
keep their own ids (already re-pointed by ITER13-001), so the `contact` aggregation strategy
already resolves them to the survivor.

**A merge moves the contact's task records too, and needs a second statement to do it**
(`repoint_contact_task_history`, ITER18-006 Phase 2). The two are not one statement that
could have been widened: a contact's own rows are found by `entity_id`, while a person's
record of a task is filed on the *task* (`entity_type='task'`) and names them only in
`field_name`, as `contact:{id}`. So the second statement matches on the field name and
rewrites it to `contact:{survivor}`, in the same copy-then-delete form and preserving the
same columns plus `user_id`.

*Why rewriting history is the non-destructive option here, which is the opposite of how it
sounds.* `field_history` has no foreign key to `contacts`, so a merge never deletes these
rows — it strands them. Nothing raises, and nothing can read them again, because the only
predicate that selects them matches on a contact id that no longer exists. The merge
specification's *non-destructive history* requires the source's trail to reach the survivor,
and for a row that names the person in its field name that means rewriting the name.

*Two columns on the moved row are load-bearing.* `user_id`, because both task branches of
the contact predicate are owner-scoped — a row that lost its owner would vanish from every
feed rather than surface on the wrong one. And `event_id`, because `TaskHistoryBackfill`
treats any row bearing an event's id as proof that the event was projected: a re-point that
dropped it, or that deleted rather than moved, would have the next application start rebuild
every row the merge had just carried across, under the absorbed contact's name.

*One row is deliberately left behind, and it is not an orphan.* Phase 1's merge publishes a
`TaskUpdated` per affected task naming the absorbed contact leaving, and the projection
writes that row **after** the merge commits — out of reach of a statement inside it. It stays
under `contact:{absorbed}`, where the task's own history reads it (that predicate matches
every field name on the task) as the task's record of who it used to reference. Moved onto
the survivor it would render as a removal, paired with the arrival row from the same merge.

`field_name` also encodes changes to a journal's **sub-rows**, so they group under the
parent journal (`entity_type='journal'`, `entity_id=<journal id>`) without a join and
survive sub-row deletion. The convention is `<prefix>:<key>:<field>`, where the key is a
short, stable surrogate kept within the `VARCHAR(100)` column:

- `route:<route_id>:<field>` / `gear:<gear_item_id>:<field>` — route/gear edits (ITER12-002 P1/2)
- `plan:doc:<document_id>:<field>` — PLAN document edits (document ids are preserved across
  updates by matching on `url`; ITER12-002 P4)
- `abseil:pitch:<pitch_number>:<field>` — ABSEILING per-pitch edits (ITER12-002 P4)

Marker fields (`__created__`, `__deleted__`, `types`) record create/delete/type changes.

#### Event Outbox Table (Transactional Event Publishing)
```sql
CREATE TABLE event_outbox (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id VARCHAR(255) NOT NULL UNIQUE,
    event_type VARCHAR(100) NOT NULL,
    aggregate_id INTEGER NOT NULL,
    aggregate_type VARCHAR(50) NOT NULL, -- 'contact', 'journal', 'calendar', etc.
    event_data JSONB NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    processed_at TIMESTAMP WITH TIME ZONE NULL,
    retry_count INTEGER DEFAULT 0,
    error_message TEXT NULL,
    correlation_id VARCHAR(255) NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

**Note:** The outbox table stores domain events from all domains (contacts, journal, calendar, etc.) for transactional publishing to MeiliSearch and other external systems.

#### Basic Indexing (Iteration 1)
```sql
-- Essential indexes for contact operations
CREATE INDEX idx_contacts_first_name ON contacts USING gin(to_tsvector('english', first_name));
CREATE INDEX idx_contacts_last_name ON contacts USING gin(to_tsvector('english', last_name));
CREATE INDEX idx_contacts_full_name ON contacts USING gin(to_tsvector('english',
    COALESCE(first_name, '') || ' ' || COALESCE(last_name, '') || ' ' || COALESCE(nick_name, '')));

-- Contact methods indexes
CREATE INDEX idx_contact_methods_contact_id ON contact_methods(contact_id);
CREATE INDEX idx_contact_methods_type ON contact_methods(method_type);
CREATE INDEX idx_contact_methods_value ON contact_methods(value);
CREATE INDEX idx_contact_methods_primary ON contact_methods(contact_id, method_type) WHERE is_primary = TRUE;

-- Contact addresses indexes
CREATE INDEX idx_contact_addresses_contact_id ON contact_addresses(contact_id);
CREATE INDEX idx_contact_addresses_country ON contact_addresses(country_code);
CREATE INDEX idx_contact_addresses_locality ON contact_addresses(locality);
CREATE INDEX idx_contact_addresses_primary ON contact_addresses(contact_id) WHERE is_primary = TRUE;

-- Contact notes indexes
CREATE INDEX idx_contact_notes_contact_id ON contact_notes(contact_id);
CREATE INDEX idx_contact_notes_content ON contact_notes USING gin(to_tsvector('english', content));

-- Tags indexes
CREATE INDEX idx_tags_name ON tags(name);
CREATE INDEX idx_tags_parent_id ON tags(parent_id);

-- Contact tags indexes
CREATE INDEX idx_contact_tags_contact_id ON contact_tags(contact_id);
CREATE INDEX idx_contact_tags_tag_id ON contact_tags(tag_id);

-- Field history indexes
CREATE INDEX idx_field_history_field_name ON field_history(field_name);
CREATE INDEX idx_field_history_created_at ON field_history(created_at);
-- Unique idempotency index (see Field History Table above)
-- CREATE UNIQUE INDEX ux_field_history_event_dedup ON field_history(event_id, entity_type, entity_id, field_name);

-- Event outbox indexes
CREATE INDEX idx_event_outbox_unprocessed ON event_outbox(processed_at) WHERE processed_at IS NULL;
CREATE INDEX idx_event_outbox_aggregate ON event_outbox(aggregate_type, aggregate_id);
CREATE INDEX idx_event_outbox_occurred_at ON event_outbox(occurred_at);
CREATE INDEX idx_event_outbox_retry_count ON event_outbox(retry_count) WHERE processed_at IS NULL;
```

## Future Tables (Later Iterations)

### Calendar and Events (Iteration 2)
```sql
-- To be implemented when calendar features are added
CREATE TABLE events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title VARCHAR(255) NOT NULL,
    description TEXT,
    start_time TIMESTAMP WITH TIME ZONE NOT NULL,
    end_time TIMESTAMP WITH TIME ZONE NOT NULL,
    location TEXT,
    attendees JSONB DEFAULT '[]',
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

### Journal System (Iteration 3+)
See [Journal System Specification](../journal-system-specification.md) for complete database schema including:
- Base `journals` table with title, content, event_date_range, parent_id, order
- Type-specific data tables (15 types):
  - Base types: `journal_calendar_info`, `journal_mood_data`, `journal_plan_data`, `journal_travel_data`, `journal_photo_album_data`
  - Activity types: `journal_fitness_data`, `journal_outdoor_activity_data`, `journal_bushwalking_data`, `journal_abseiling_data`, `journal_canyoning_data`, `journal_climbing_data`, `journal_kayaking_data`, `journal_skiing_data`, `journal_jogging_data`
- Supporting tables: `routes`, `journal_tags`, `journal_contacts`, `journal_events`
- Journal tags: `journal_tags` (UUID pk, `user_id VARCHAR(50) NOT NULL`, `name`, `parent_id`
  self-FK `ON DELETE SET NULL`, `color`, `description`), indexed by `idx_journal_tags_user_id`;
  names are unique per owner and case-insensitive through
  `uq_journal_tags_user_id_name_lower (user_id, LOWER(name))`. `journal_tag_assignments`
  (`journal_id`, `tag_id` pk, both FKs cascade) only ever pairs a journal and a tag of one owner:
  the repository's insert selects its row only when the acting user owns both (owner migrations
  in [Ownership](#assigning-owners-to-existing-rows))
- Proper foreign key constraints and indexes for search/filtering
- Merged aliases: `journal_merged_aliases` (migration `0132`, bigint pk; `journal_id` FK cascade, `user_id`, `integration_source` + `external_id` named as the link store names them, unique per owner through `uq_journal_merged_aliases_user_source_external`; optional `calendar_id` FK `ON DELETE SET NULL`, `external_identity` (partial index with `user_id`) and `recurring_event_id` carried over from a calendar link). A row is an inbound record a merge absorbed but could not keep as a live link, so the sync recognises it instead of importing it again. Written, and looked up by record, only through `core_shared`'s `MergedAliasRepository`; the link-source registry and journal deletion join it read-only. See [Integration Architecture → Merged Aliases](integration-architecture.md#merged-aliases-a-sync-never-undoes-a-merge)
- Template system: `activity_templates` (UUID pk, user-owned, `template_type` ∈ {`abseiling`, `canyoning`, `caving`, `climbing`} enforced by `ck_activity_templates_type`, type-specific columns for canyoning/caving/climbing; an `abseiling` template uses only the common fields — name, region, description, standard pitches), `template_pitches` (FK to activity_templates, cascade delete, unique template_id+pitch_number)
- Gear item tracking: `gear_items` (UUID pk, user-owned, name required, model/serial_number/purchase_date/manufacturer optional, timestamps, indexed by user_id and name)
- Series: `journal_series` (UUID pk, user-owned; `calendar_id` + `recurring_event_id` are set only on a series auto-created from a recurring calendar event, unique together through the partial index `uq_journal_series_recurrence`), `journal_series_members` (series_id + journal_id pk, both FKs cascade), and `journal_series_recurrence_aliases` (migration `0121`, pk `(calendar_id, recurring_event_id)`, `series_id` FK cascade). An alias records the recurrence of a series that was merged away, so `get_or_create_by_recurrence` resolves it to the surviving series rather than re-creating the merged one. That lookup and alias writes take a per-key `pg_advisory_xact_lock`, so a sync cannot re-create a series between reading "no alias" and inserting. A recurring series' key is the **root** recurring id: a Google "this and following" edit gives the rest of a recurrence a new master id (`<master>_R<start>`), and the worker sends the id with every such suffix stripped as `series_recurring_event_id`, so all splits share one series. `journal_external_event_links.recurring_event_id` keeps each split's own id, which scopes a series cancellation to that split. Migration `0122` folded the split series created before this into one survivor per root, and recorded every folded key as an alias of it. See *Merging series* in the [Journal System Specification](../journal-system-specification.md#merging-series)

#### Consolidated abseiling template reference (ITER16-001)

Abseiling-derived activities (CANYONING, CLIMBING, CAVING, and plain ABSEILING_TRIP) carry a durable reference to the template they were based on. Because all three subtypes depend on ABSEILING_TRIP, every abseiling-derived journal already has a `journal_abseiling_data` row, so the reference is consolidated there:

- `journal_abseiling_data.template_id` — nullable UUID FK → `activity_templates.id`, `ON DELETE SET NULL`. Single source of truth for the "based on: \<template\>" reference (preserved across pitch edits).
- **Phase 1 (additive, migration `0094`)**: the column is added and **backfilled** from the existing per-subtype `template_id` columns on `journal_canyoning_data` / `journal_climbing_data` / `journal_caving_data`. Those columns are **left in place** for now (both coexist). The abseiling repository reads/writes the new column; the journal write-service is wired in Phase 2.
- **Phase 4 (PDF)**: the logbook PDF export resolves the template name from `journal_abseiling_data.template_id` (rendered as "based on: \<template\>"), so it appears for every abseiling-derived type — including plain ABSEILING_TRIP — and is unaffected by the Phase 5 column drop.
- **Phase 5 (cleanup, migration `0097`)**: **done** — with all reads/writes on `journal_abseiling_data.template_id`, the now-retired per-subtype `template_id` columns (and their FKs) were **dropped** from `journal_canyoning_data` / `journal_climbing_data` / `journal_caving_data`. `journal_abseiling_data.template_id` is now the sole template reference across all abseiling-derived types. (The migration's downgrade re-adds the columns and re-backfills them from the consolidated column, so the round-trip is reversible.)

#### Outdoor activity review dismissals (ITER16-002)

The Incomplete Outdoor Activities Review lets a user dismiss a whole outdoor activity journal from the
review (e.g. a genuine solo trip with no participants). Dismissals are stored in their own
journal-scoped table, **separate from the merge `journal_review_items` queue** (which holds pairwise
merge candidates — a different concept):

- `outdoor_activity_dismissals` — `id` (serial pk), `journal_id` (int, FK → `journals.id`,
  `ON DELETE CASCADE`), `user_id` (varchar), `provenance` (varchar; where the dismiss came from — `ui`,
  `mcp`, … per the shared activity-history `Provenance`), `created_at` / `updated_at`. A
  `UNIQUE(user_id, journal_id)` constraint means one dismissal per user per journal; its leftmost
  `user_id` prefix also serves per-user lookups (`list_dismissed_journal_ids`), so no separate index
  is needed.
- **Presence = dismissed.** A row's existence means the journal is excluded from the review regardless
  of which incompleteness rules it matches. Dismiss is an idempotent upsert (`ON CONFLICT (user_id,
  journal_id) DO UPDATE` refreshes provenance/`updated_at`); un-dismiss is an idempotent hard delete.
- Introduced additively by migration `0098` (create/drop round-trip); not yet consumed by the review
  projection at this phase.

#### Gear usage entries and their items (#1574)

One `GEAR_USAGE` entry records **many** gear items, the way an `ABSEILING_TRIP` entry holds its
pitches, so the gear used on a trip lives on the trip's own journal:

- `journal_gear_usage_data` — the **entry**, `journal_id` pk. Its presence is what gives a journal the
  `GEAR_USAGE` type, whether or not it holds any items.
- `journal_gear_usage_items` — one row per item: pk `(journal_id, gear_item_id)` (a gear item appears
  at most once per journal), `position` (the order the items were given in), optional
  `checkout_date` / `checkin_date` buffers, timestamps. `journal_id` → the entry, `ON DELETE CASCADE`
  and `ON UPDATE CASCADE` (a merge moves an entry by rewriting its `journal_id`); `gear_item_id` →
  `gear_items.id`, `ON DELETE CASCADE` (deleting a gear item removes only its item).
- **Migrations**: `0119` copied every existing entry's gear item and dates into one item (writing no
  events, so nothing was pushed to Snipe-IT); the entry kept them as a mirror of its first item while
  readers moved to the items table, and `0120` dropped them.

A `GEAR_MAINTENANCE` entry lists many gear items the same way:

- `journal_gear_maintenance_data` — the **entry**, `journal_id` pk, with what applies to all its gear:
  `maintenance_type`, `activity_types`, `retirement_reason`.
- `journal_gear_maintenance_items` — one row per item: pk `(journal_id, gear_item_id)`, `position`, timestamps,
  with the same foreign keys as `journal_gear_usage_items`. Deleting a gear item keeps the entry and
  its other items.
- **Migration** `0156` copied every existing entry's gear item into one item, writing no events. The
  entry's own `gear_item_id` mirrors its first item until every reader uses the items table.

#### Gear checkout state — the "checked out" definition (ITER16-003)

The outdoor dashboard's "gear currently checked out" widget derives checkout state from existing
tables — no new state is stored. A gear item is **currently checked out** when a `GEAR_USAGE`
journal lists it (a `journal_gear_usage_items` row) such that:

1. **The resolved checkout window contains now** — `COALESCE(checkout_date,
   journals.event_date_range_start) <= now() < COALESCE(checkin_date, journals.event_date_range_end)`.
   The `checkout_date`/`checkin_date` columns are optional *buffer overrides* (pack the day before,
   return the day after); they are **never written back** by the Snipe-IT worker, so `checkin_date IS
   NULL` does **not** mean "still out" — the window falls back to the journal's event range. This is
   the same `COALESCE` resolution the Snipe-IT check-in sweep uses. The checkout bound is inclusive
   and the check-in bound exclusive (at the resolved check-in instant the sweep returns the asset).
2. **Snipe-IT hasn't already recorded the return** — no successful `snipeit_checkin` `sync_metadata`
   row for that item's (asset, journal) pair (`external_id = 'snipeit_checkin:<asset id>:<journal
   id>'`, the asset id being the gear item's `snipeit` sync row). A journal's items are returned one
   by one. This keeps the dashboard consistent with an early return recorded in
   Snipe-IT while still working when the Snipe-IT integration isn't connected (rule 1 alone then
   decides).

Scope: **all** of the user's open gear checkouts count, regardless of what kind of journal the
`GEAR_USAGE` entry is attached to (gear state is physical — hiding a checkout made for a travel
journal would misreport what's out). One entry per gear item: when several open usages reference the
same item, the earliest active checkout wins (that's when it left), ordered longest-out first.

The rule lives in `core_shared.models.journals.outdoor_dashboard.is_currently_checked_out` (pure,
unit-tested); `SqlOutdoorDashboardRepository.list_gear_checkout_facts` resolves the window bounds in
SQL and applies only a cheap already-ended bound (`resolved check-in > now`).

#### Tasks — journal-anchored commitments (ITER18-001)

A task is a short plain-text commitment anchored to exactly **two** journals: the *creating*
journal where it arose, and the *due* journal where it matters. See the
[Home Dashboard & Tasks specification](../product-specifications/home-dashboard-and-tasks-product-specification.md#tasks).
Introduced by migration `0105` (create/drop round-trip).

- `tasks` — `id` (serial pk), `user_id` (varchar 50), `text` (TEXT), `status` (varchar 20, default
  `'not_done'`), `creating_journal_id` / `due_journal_id` (int, FK → `journals.id`), `created_at` /
  `updated_at`. Indexed by `user_id` and by each anchor. Since migration `0146` (ITER21-001) also
  `task_list_id` (int, nullable, FK → `task_lists.id`), `position` (int, nullable), `due_date`
  (date, nullable — a calendar day in the user's timezone), `flagged` (boolean, default `false`) and
  `icon` (varchar 50, nullable); indexed by `(task_list_id, position)`. Since migration `0147` also
  `closed_at` (timestamptz, nullable — when the task was last closed). Since migration `0150`
  (ITER21-006) also the recurrence setting — `recurrence_mode` (varchar 20, nullable), the interval
  `recurrence_interval_count` (int) and `recurrence_interval_unit` (varchar 10), and
  `recurrence_series_id` (UUID) — plus `recurrence_of_task_id` (int), the task a copy was made from.
  See *Tasks on a list* and *Recurring tasks* below.
- `task_intermediate_journals` — `task_id` (FK → `tasks.id`), `journal_id` (FK → `journals.id`),
  `created_at`; `PRIMARY KEY (task_id, journal_id)`, indexed by `journal_id`. Journals where the
  task was discussed, revisited, or previously due.
- `task_contacts` — `task_id` (FK → `tasks.id`), `contact_id` (FK → `contacts.id`), `created_at`;
  `PRIMARY KEY (task_id, contact_id)`, indexed by `contact_id`. A **plain reference** — no
  relationship type, role or attendance status, unlike `journal_contact_relationships`.

**A task on no list holds both anchors.** This is core invariants 1–3 expressed in the schema: a
journal-only task can never exist with only one anchor at any point in its life. Migration `0105`
made both columns `NOT NULL`; `0146` relaxed them for list tasks and moved the guarantee into
`ck_tasks_journal_only_has_both_anchors` (see *Tasks on a list*). Nothing forbids the two columns holding
the same journal (invariant 6). The remaining invariants — the due journal must exist, be owned by
the acting user, and be future-dated *at the moment it is set* — need journal data and the user's
timezone, so they live in the service layer where REST and MCP both inherit them.

**Foreign-key directions carry the *Journal Anchor Integrity* rules:**

| From | To | Action | Why |
|---|---|---|---|
| `tasks.creating_journal_id` / `due_journal_id` | `journals.id` | **`RESTRICT`** | Deleting a journal that anchors a **journal-only** task is *blocked*, not cascaded, with an explanatory refusal naming the blocking tasks. A task **on a list** never blocks: the delete service nulls its anchor on the journal first, with a `TaskJournalLinksRemoved` event, so the constraint is only the backstop for a row that races the delete — `SET NULL` would trip `ck_tasks_journal_only_has_both_anchors` for journal-only tasks and publish nothing. **Merge is the exception** — it re-points the anchors onto the survivor first, so it is never blocked (see below). |
| `task_lists.associated_journal_id` | `journals.id` | **`RESTRICT`** | Deleting a journal leaves its lists unassociated and merging moves them to the survivor (spec *Association with a journal*), but each of those changes is a list-history event, so the journal services unassociate or re-point the lists themselves before the journal row goes. A delete does it in `TaskJournalDeletionService.unassociate_lists`, inside the delete's savepoint and after its task detach (ITER21-005 Phase 2a); a merge in `TaskJournalMergeService.repoint_list_associations`, in step 0 after the task re-point (Phase 2c). Each publishes a `TaskListUpdated` per list. The constraint is the backstop that makes a path which forgot fail, where `SET NULL` would drop the association silently. Those services land before anything can write an association. PostgreSQL reports the refusal as SQLSTATE `23001`. |
| `tasks.task_list_id` | `task_lists.id` | **`RESTRICT`** | Deleting a list deletes some of its tasks and turns those holding both journals back into journal-only tasks, each with a domain event, so the list-delete service settles every task first and a raw delete can never destroy tasks silently. PostgreSQL reports the refusal as SQLSTATE `23001` (`restrict_violation`), not `23503`. |
| `tasks.recurrence_series_id` | `journal_series.id` | **`RESTRICT`** | A series delete ends its tasks' recurrence (`TaskSeriesRecurrenceService.stop_recurring`, one `TaskUpdated` per task), and a series merge moves them to the survivor (spec *Recurring Tasks*). Both are recurrence changes with history, so the series services settle every task — closed ones included, since a completed task keeps its setting — before the series row goes. `SET NULL` would leave a series-mode task with no series and fail `ck_tasks_recurrence_series_matches_mode`. SQLSTATE `23001`. |
| `tasks.recurrence_of_task_id` | `tasks.id` | `SET NULL` | A copy outlives the task it was made from; deleting the original only forgets the link, and history keeps the chain through events. |
| `task_lists.attached_series_id` | `journal_series.id` | **`RESTRICT`** | Deleting a series detaches its templates and merging moves them to the survivor (spec *Series Template Lists*). Both are list changes with history, so the series services settle the templates before the series row goes. SQLSTATE `23001`. |
| `task_lists.copied_from_template_id` | `task_lists.id` | `SET NULL` | A list made from a template outlives it; deleting the template only forgets the link. |
| `task_intermediate_journals.journal_id` | `journals.id` | `CASCADE` | Deleting a journal that is only an intermediate link is permitted; the link goes and the task is unaffected. A list task's link is deleted explicitly by the delete service first, so its removal is announced; a journal-only task's cascades silently. |
| `task_contacts.contact_id` | `contacts.id` | `CASCADE` | Deleting a contact drops its task links without touching tasks. **Merge is the exception** — it re-points the links onto the survivor first, because otherwise this cascade destroys them (see below). |
| both link tables' `task_id` | `tasks.id` | `CASCADE` | Deleting a task takes its links with it. |

**A journal merge re-points task links rather than being blocked by them** (ITER18-002 Phase 3).
Merge is core to making calendar sync usable, so unlike delete it is never refused. `JournalMergeService`
calls `TaskAnchorRepository.repoint_journal_links(source_journal_id=…, target_journal_id=…)` as its
second-to-last step, **before** it deletes the absorbed journal — the `RESTRICT` anchors would
otherwise refuse the delete, and the `CASCADE` intermediate links would be destroyed rather than
moved. The repository runs four statements whose order is the design:

1. delete the source-side intermediate link where the task already holds one for the target, so the
   re-point cannot violate `PRIMARY KEY (task_id, journal_id)` — `ON CONFLICT` is unavailable on an
   `UPDATE`, the same lesson `JournalTagRepository.merge_into` records;
2. re-point the surviving intermediate links;
3. re-point both anchors in one `UPDATE`, leaving `status` and `text` alone — a survivor that becomes
   both the creating *and* the due journal of a task is a permitted outcome;
4. drop the intermediate link that has become redundant with one of the task's own anchors, which
   must run after step 3 because it reads the anchors that step has just moved.

Before the affected tasks are read, **both** journals are taken `FOR UPDATE`, in ascending id order. The
re-point is therefore the merge's *first* write: the ordering only prevents two merges from deadlocking
if nothing in the transaction has already locked one of the pair, and `journal_repo.save(target)` would. The absorbed journal, because inserting a
task takes `FOR KEY SHARE` on each anchor journal to hold its own foreign key and `FOR UPDATE` is the
weakest mode conflicting with it — otherwise a concurrent `create_task` could anchor to the absorbed
journal after the re-point and before the delete, and `RESTRICT` would block the merge. The survivor,
because two merges absorbing different journals into the same target could both clear the de-duplication
step before either wrote its `(task_id, target)` link, colliding on the composite primary key.

**Retargeting a task takes the same rows in the same order** (ITER18-002 Phase 6). A retarget writes an
intermediate link for the journal the task is leaving and updates the due anchor to the journal it is
moving to, and both statements take `FOR KEY SHARE` on their journal through a foreign key. Taking those
locks *implicitly*, after the task's own `FOR NO KEY UPDATE`, put the retarget in the opposite order to
the merge — journals after the task, where the merge has journals before it — so retargeting a task while
a merge absorbed the journal it was due in deadlocked, and PostgreSQL aborted one side. `TaskService.
retarget_due_journal` therefore now acquires them **up front**, through
`JournalRepository.find_and_lock_by_ids_for_user`: owner-scoped, `FOR KEY SHARE`, one statement per id in
ascending order, before it locks the task row. Whichever of the *two* arrives first, the other queues.

`FOR KEY SHARE` is the weakest mode that conflicts with the merge's `FOR UPDATE` and with the `DELETE`
that ends it, and it is exactly the lock the retarget's own foreign keys would have taken a moment later —
so nothing new is held, only held earlier and in order. It deliberately does **not** conflict with a plain
journal `UPDATE`, so editing a journal never waits behind a task move, and the specification's rule that a
task whose due journal later slips into the past is *lapsed rather than invalid* keeps the window it needs.

The journal a task is **leaving** is not knowable until the task has been read, so the retarget reads it
twice: a non-locking peek that names the two journals to lock (and answers the same-journal no-op, which
takes no lock at all), then the locking read from which every rule — the status, the acknowledgement, the
previous due journal — is actually decided.

That leaves **two windows, both deliberate and both documented on the method rather than smoothed over**.
A *third* writer committing between the peek and the task lock can move the due journal onto a journal the
retarget did not lock, and the link insert's foreign key then takes it after the task row; locking it
explicitly there was tried and removed, because the foreign key acquires the identical lock at the
identical point in the order. And the same-journal **no-op** is decided from the peek, because deciding it
under the task lock would mean either taking that lock first — the inversion — or taking journal locks for
a call that writes nothing. A no-op returns a read, and a read is a snapshot whatever lock produced it.

**Task creation is the one pairing no lock order can fix**, and it is unchanged: an `INSERT` takes its
foreign-key locks in *declaration* order — creating anchor, then due anchor — which is the task's own
pairing rather than an ordering of ids, so a task created with its creating anchor on the survivor and its
due anchor on the absorbed journal grabs the higher id first. That window is far smaller than the one the
merge's lock closes, but it is not zero.

`repoint_journal_links` sits on `TaskAnchorRepository` — the port the delete guard uses — rather than on
`TaskRepository`, so
the journal domain can move task links without also being able to change a task's text, status or
contacts. Like everything on that port it is **journal-scoped rather than owner-scoped**: it is data
integrity for a journal about to be deleted, and a row skipped by an owner filter would fail the merge.
The merge has already established that both journals share an owner.

#### A contact merge re-points task links

The same problem on the other link table, arrived at from the opposite direction (ITER18-006 Phase 1).
Where the journal anchors are `RESTRICT` and so *refuse* a delete loudly, `task_contacts.contact_id` is
`CASCADE` and so accepted one silently: `ContactMergeService.merge_contacts` ends by deleting the
absorbed contact, and the cascade took every task link that contact held with it. A task that
referenced the absorbed person came back referencing nobody, with nothing raised anywhere. It went
unnoticed for thirty-one phases across two iterations, which is what a cascade doing the wrong thing
looks like. **The generalisation is worth more than the fix: a merge is a list of tables, and every new
table referencing the merged entity is a line somebody has to remember to add here.**

`ContactMergeService` calls `TaskContactMergeService.repoint_contact_links(source_contact_id=…,
survivor_contact_id=…)` as step **0** — its *first* write, well before it deletes the absorbed contact,
and inside the merge's existing unit of work. `SqlTaskContactRepository` runs two statements whose order
is the design:

1. delete the absorbed contact's link where the task already holds the survivor's, so the re-point
   cannot violate `PRIMARY KEY (task_id, contact_id)` — `ON CONFLICT` is unavailable on an `UPDATE`,
   the same lesson the journal re-point above records and `JournalTagRepository.merge_into` before it;
2. re-point what is left.

Both carry `RETURNING`, joined back to `tasks` for the owner id: the merge reached these tasks through
a contact and never read the task row. Unlike the journal re-point there is **no pre-read**, because
nothing here becomes unreadable once the statements run: which statement touched a task *is* the fact
the summary carries, so the two `RETURNING` sets are the whole answer.

Before either statement, **both** contacts are taken `FOR UPDATE`, in ascending id order. `FOR UPDATE`
because inserting a task link takes `FOR KEY SHARE` on the contact row to hold its own foreign key and
`FOR UPDATE` is the weakest mode conflicting with it — otherwise a concurrent `link_contact` could
attach to the absorbed contact after the re-point and before the delete, and the cascade would destroy
that link. Ascending id so two merges of the same pair in opposite directions queue instead of
deadlocking.

**The sort is worthless without the placement, and that is why this is step 0.** A lock order only
prevents a deadlock if nothing in the transaction has already claimed one of the pair — and *every*
other re-point in `merge_contacts` writes `contact_id = survivor_id` into a table with a foreign key to
`contacts`, which makes PostgreSQL take `FOR KEY SHARE` on the survivor's row to validate it. Run after
them, two merges into the same survivor would each hold `KEY SHARE` and each then ask for `FOR UPDATE`:
a deadlock, not a queue. The journal re-point is the first write in `merge_journals` for the identical
reason, and states it in `_lock_journals`.

It sits on a third port, `TaskContactRepository`, rather than on `TaskRepository`, so the contacts
domain can move task contact links without also being able to change a task's text, status, anchors or
existence. It is **not owner-scoped, deliberately**: the merge has already proved both contacts are the
acting user's, and the operation stands in for a foreign-key cascade — a row filtered away would come
back as exactly the silent data loss the port exists to prevent.

The link tables' **composite primary keys** are what make link adds idempotent at the repository
level — a retry cannot create a duplicate row. `SqlTaskRepository` cashes that in with
`INSERT … ON CONFLICT (task_id, <linked id>) DO NOTHING RETURNING task_id`, so a repeated add is a
no-op that reports "no change" rather than an integrity error. The link tables carry no `user_id` of
their own, so every link operation first proves the task belongs to the acting user; owner scoping
therefore holds across the link tables as well as `tasks` itself.

Contact links are inserted **in batch**, with the same
`ON CONFLICT (task_id, contact_id) DO NOTHING RETURNING contact_id`, so *N* contacts cost one
ownership guard and one statement instead of *2N*. The ids arrive as a single `integer[]` and are
`unnest`ed rather than expanded into a multi-row `VALUES` list: one bind parameter per contact is
correct until there are 32,767 of them, which is asyncpg's hard limit on query arguments, and the
specification says a task may reference *any number* of contacts. Two parameters whatever *N* is. When a contact is deleted between the service's
existence check and that insert, the foreign key catches it and the caller must still get the
promised 404 — so the service re-reads the ids it was given to find out which one went, rather than
parsing the id out of the violation's `DETAIL` text (PostgreSQL does put it there, but it is
localised prose and driver-dependent, and this domain already has a bug on record from matching the
wrong rendering of an error). **That recovery read is why the insert runs inside a `SAVEPOINT`**:
PostgreSQL puts the transaction into a failed state on a constraint violation, so the lookup would
raise `InFailedSQLTransactionError` before it could answer and a promised 404 would surface as a 500.

`ck_tasks_status CHECK (status IN ('not_done', 'done', 'cancelled'))` mirrors the three-value
`TaskStatus` domain enum (`core_shared.models.tasks.TaskStatus`) exactly; a migration test asserts
every enum member is accepted and nothing else is, so the column and the enum cannot drift apart.
There is deliberately no in-progress, blocked or deferred state — deferring a task is expressed by
retargeting it onto a later journal.

**Primary key is `Integer`, not UUID**, despite the newer journal-tag and activity-template tables
being UUID-keyed. The specification makes tasks full domain-event citizens whose events project
into field history, and `DomainEvent.aggregate_id` is typed `int`
(`core_shared/core_shared/stream_client.py`) while `field_history.entity_id` is `Integer`
(`app/infrastructure/contacts/contact_tables.py`) — a UUID task id could not be an event aggregate
id or a history entity id without migrating a table shared with contacts and journals. Integer also
matches the `journals.id` and `contacts.id` every task foreign key points at.

Following the journal domain's convention, these tables have **no SQLAlchemy `Table` object**: the
migration is the schema's source of truth and repositories use raw SQL. (Note the unrelated
`app/infrastructure/tasks/` package, which holds ARQ background jobs, not domain tasks.)

#### Task lists (ITER21-001)

A task list is a user's named home for tasks — see the
[Task Lists and Navigation specification](../product-specifications/task-lists-and-navigation-product-specification.md#task-lists).
Introduced by migration `0145` (create/drop round-trip). Tasks join lists in migration `0146`; the
journal association arrives in `0149`, and the list kind and template columns in `0155` (see
*List kinds and templates* below).

- `task_lists` — `id` (serial pk), `user_id` (varchar 50), `name` (varchar 200), `icon`
  (varchar 50, nullable), `position` (int), `archived_at` (timestamptz, nullable — NULL means not
  archived), `associated_journal_id` (int, nullable, FK → `journals.id` `ON DELETE RESTRICT` —
  see the foreign-key table above), `created_at` / `updated_at`. Indexed by `(user_id, position)`,
  which serves both the owner scoping and the list order, and by the partial
  `ix_task_lists_associated_journal_id` (`WHERE associated_journal_id IS NOT NULL`), which serves the
  `RESTRICT` check on a journal delete and reading a journal's lists.

**A list names at most one journal; a journal may hold several lists** — one nullable column, no
uniqueness (migration `0149`, whose downgrade refuses while any list is associated). As with
`tasks.task_list_id` there is no composite owner key: the service that associates a list must check
the journal belongs to the list's owner. `SqlTaskListRepository.save` writes the association on both
insert and update, so an update must start from the stored row read under its lock; an archived list
keeps its association.

`ck_task_lists_name_not_blank CHECK (btrim(name) <> '')` and
`ck_task_lists_position_non_negative CHECK (position >= 0)` repeat the `TaskList` entity's rules
(`core_shared.models.tasks.TaskList`) as a last line of defence. The entity is the stricter gate:
it also refuses tab- or newline-only names, which `btrim` does not strip.

**No CHECK on `icon`.** The icon is a key from the fixed `TaskIcon` set
(`core_shared.models.tasks.TaskIcon`), shared with tasks. Unlike `ck_tasks_status`, the set is
not a closed lifecycle — it is expected to grow — and a CHECK would cost a migration on every
icon-bearing table for each new icon. Every write goes through an entity that accepts only a
`TaskIcon`. The consequence is a rule: **icon keys are only ever added, never renamed or
removed**, because a removed key would leave rows the entities cannot read back. `tests/unit/tasks/test_task_icon.py`
pins every published key, so removing or renaming one fails CI. Keys currently
match `lucide-react` icon names, but the key is the contract; the web app maps it to a component.

**Positions are not unique.** Reordering shifts many rows at once, which a plain unique
constraint would refuse mid-update. Lists are ordered by `(position, id)` instead, so the order is
total even if two lists briefly share a position (two concurrent creates both taking the bottom).

`SqlTaskListRepository` computes a new list's position inside its `INSERT` as one past the
owner's highest position over **all** their lists, archived ones included, and its `UPDATE` never
writes `position` (only reordering moves a list). Archived lists list most-recently-archived first
(`archived_at DESC, id DESC`); the `(user_id, position)` index serves the other orders, and the
archived listing's paging (ITER21-002) is where an `archived_at` index would be added if needed.
When tasks gain their list column, its foreign key must **not** cascade on delete: deleting a list
keeps tasks that hold both a creating and a due journal, so the service decides their fate first.

Like `tasks`, the table has no SQLAlchemy `Table` object; the migration is the source of truth.

#### List kinds and templates (ITER21-007)

Migration `0155` gives every list a **kind** and the columns that go with it (spec *Series Template
Lists*). Existing lists became ordinary, and both defaults are kept, so an insert that names none of
these columns still makes an ordinary list.

- `kind` (varchar 20, not null, default `'ordinary'`) — `ordinary`; `template`, a pattern rather than
  work; or `instance`, the copy of a template made for one journal of a series.
- `copied_from_template_id` (int, nullable) — the template a list was made from: an instance list, or
  an ordinary one made by *Use template*.
- `attached_series_id` (uuid, nullable) and `regeneration_mode` (varchar 20, nullable) — the one
  series a template is attached to, and when its copies are made: `each_journal` (when each journal is
  created) or `after_previous` (once the previous one has passed).
- `auto_archived` (boolean, not null, default false) — whether the system has archived an
  instance list. It does so at most once, so the marker stays set when the user unarchives the list.

| Constraint | Expression | Rule |
|---|---|---|
| `ck_task_lists_kind` | `kind IN ('ordinary', 'template', 'instance')` | The three kinds |
| `ck_task_lists_template_not_a_copy` | `kind <> 'template' OR copied_from_template_id IS NULL` | A template is not a copy |
| `ck_task_lists_template_not_associated` | `kind <> 'template' OR associated_journal_id IS NULL` | Only working lists belong to a journal |
| `ck_task_lists_not_copied_from_self` | `copied_from_template_id <> id` | |
| `ck_task_lists_series_only_on_template` | `attached_series_id IS NULL OR kind = 'template'` | Only a template is attached |
| `ck_task_lists_regeneration_mode` | `regeneration_mode IN ('each_journal', 'after_previous')` | The two modes |
| `ck_task_lists_regeneration_matches_series` | `(attached_series_id IS NULL) = (regeneration_mode IS NULL)` | A mode exactly while attached |
| `ck_task_lists_auto_archived_only_on_instance` | `NOT auto_archived OR kind = 'instance'` | Ordinary lists never auto-archive |

- **A template's tasks are kept free of status, dates and recurrence by the services**, which refuse
  every write to them (`TaskList.ensure_tasks_writable()`). A CHECK on `tasks` cannot see the list's kind.
- **An instance list may have no template and no journal.** Either can be deleted while the copy
  lives on.
- **An instance list joins the active listing once it is timely.** `SqlTaskListRepository.list_for_user`
  leaves it out of `ACTIVE` until its journal starts by the end of the dashboard's upcoming window;
  there is no lower bound, so a past journal's list stays until archived. One with no journal, or with
  `auto_archived` set (so the user unarchived it), is always listed.
- **Nothing makes a journal's copy of a template unique.** Two merged journals each keep theirs, and
  an instance list can be associated with another journal, so "at most one copy" is a rule of the
  service that makes copies.
- **Owner scoping**, and that the source of a copy is a template, are in the services and
  repositories: both foreign keys are single-column.
- Partial indexes `ix_task_lists_copied_from_template_id` and `ix_task_lists_attached_series_id`
  (each `WHERE … IS NOT NULL`) serve the foreign keys' delete checks, a template's copies and a
  series' templates.
- The downgrade refuses while any list is not ordinary or records a template.

#### Tasks on a list (ITER21-001)

Migration `0146` lets a task live on a list (spec *Core invariants*). The list columns are listed
with `tasks` above; both journal anchors became nullable, because a list task needs neither. The
relaxation is safe only because the CHECKs below keep **journal-only** tasks exactly as strict as
`NOT NULL` kept them:

| Constraint | Expression | Invariants |
|---|---|---|
| `ck_tasks_journal_only_has_both_anchors` | `task_list_id IS NOT NULL OR (creating_journal_id IS NOT NULL AND due_journal_id IS NOT NULL)` | 1 and 2 — a task with no list holds both journals, which implies it has a list or a due journal |
| `ck_tasks_due_date_only_on_list_without_due_journal` | `due_date IS NULL OR (task_list_id IS NOT NULL AND due_journal_id IS NULL)` | 4 and 5 — a due date only on a list task, never beside a due journal |
| `ck_tasks_position_only_on_list` | `(task_list_id IS NULL) = (position IS NULL)` | a position exactly when on a list |
| `ck_tasks_position_non_negative` | `position >= 0` | as `task_lists` |

Invariants 1 and 5 share a CHECK with a sibling instead of having one of their own: 1 follows from
2, and 5 from 2 and 4, so a CHECK of their own could never be the one that refuses a row, and the constraint tests
(`tests/integration/tasks/test_task_list_columns_constraints.py`) name exactly one constraint per
refused row.

- **The CHECKs are row-level**, so a write that reshapes a task must change every related column in
  one statement — a task leaving its list clears `task_list_id`, `position` and `due_date` together.
- **Positions are not unique**, for the reason `task_lists` gives; a list's tasks order by
  `(position, id)`.
- **`icon` has no CHECK** and shares the add-only `TaskIcon` rule above.
- **Whether a due date is today or later**, like whether a due journal is in the future, needs the
  user's timezone and lives in the domain, not the table.
- **The downgrade refuses** while any task holds a list, due date, flag or icon, rather than
  discarding values `0145` has no column for.
- **The `Task` entity mirrors these CHECKs** (ITER21-001 Phase 10), so a task that constructs is
  a row the table accepts — except an unplaced list task's `position`, which the insert assigns. `SqlTaskRepository` reads every column through `_TASK_COLUMN_NAMES`.
  `save()` writes the due date, flag and icon, but an **update never writes list membership**
  (`task_list_id`, `position`) — joining, leaving, moving and reordering are operations of their
  own, as `task_lists.position` is, so an edit with a stale position cannot undo a reorder. An
  **insert** of a task on a list (ITER21-001 Phase 19) locks the list `FOR NO KEY UPDATE` and
  places the task at the bottom in the same statement, through the `_BOTTOM_OF_LIST` subquery
  `add_to_list` uses, so overlapping creates on one list take consecutive positions. A list task
  created **due in a journal** (Phase 20) has its due journal held `FOR KEY SHARE` by the service
  *before* the list lock, so the journal → list order matches a retarget's and a journal delete's
  (see *Task Domain* in `domain-architecture.md`).

**Membership, order and close time** (ITER21-001 Phase 14). The list membership operations live on
`TaskRepository` beside `save()`:

| Method | What it does |
|---|---|
| `add_to_list` | Puts a task at the **bottom** of a list (a journal-only task joining, a move from another list, or rejoining its own): one past the owner's highest position on it, closed tasks included, so a reopened task keeps its slot. Keeps the journals, due date, status, flag and icon. |
| `move_within_list` | Moves an open task to just after another open task on its list, or to the top (`after_task_id=None`). The pure rule `core_shared.models.tasks.reorder_open_tasks` hands the open tasks' **existing** positions out again in the new order, so no new value appears and closed tasks keep theirs; only changed rows are written. **Not an edit**: no event, no `updated_at` change. |
| `arrange_open_tasks` | Moves a **block** of open tasks, in the order given, to the top of their list, directly after one open task or directly before one (ITER21-001 Phase 25, the MCP reorder). The named tasks leave their places and the other open tasks keep their relative order; the pure rule `core_shared.models.tasks.arrange_open_tasks` shares `reorder_open_tasks`'s slot assignment, so the same guarantees hold. **Not an edit.** |
| `remove_from_list` | Clears `task_list_id`, `position`, `due_date` and the recurrence columns in one statement. A task without both journals is refused by `ck_tasks_journal_only_has_both_anchors`. |
| `find_open_tasks_on_list` | Not-done tasks in `(position, id)` order, unpaged. |
| `find_closed_tasks_on_list` | Done and cancelled tasks, `closed_at DESC, id DESC`, as a `TaskPage` (`limit`/`offset` and a total from a separate `COUNT`, so a page past the end still reports it). |
| `count_open_tasks_by_list` | Open-task counts for a set of lists in one statement; a list with none is absent. |

Every one of them requires **both** the task and the list to be the caller's. The list FK is
single-column, so the table would let a task reference another owner's list: a read of another
owner's list returns nothing even if one of the caller's tasks points at it, and a read of the
caller's list skips another owner's task that points at it. Writes prove the list by locking it,
owner-checked; reads check it with an `EXISTS` on `task_lists`.

- **Lock order.** Every membership write, and any later write spanning a whole list (archive freeze,
  list delete), locks the **`task_lists` row first and then `tasks` rows, each in ascending id**.
  What keeps that from deadlocking is the **mode** of the list lock:
  - Every task write takes its list `FOR SHARE` (`TaskService._hold_list_writable`, ITER21-001
    Phase 18): text, status, flag, icon and retarget **after** locking their task; the contact and
    journal link writes after holding the task `FOR SHARE` (attach and detach take their journal
    `FOR KEY SHARE` before that, in a journal merge's order), which a reorder's `FOR NO KEY UPDATE`
    on the same task queues behind.
  - The reorders (`move_within_list`, `arrange_open_tasks`) take the list `FOR SHARE` too, then
    every open task on it (`FOR NO KEY UPDATE ... ORDER BY id`). Share locks never wait on each
    other, so a reorder and a task write meet only on task rows and no cycle can form. Until Phase
    25 the reorder took the list `FOR NO KEY UPDATE`, which deadlocked against a task write holding
    one of its tasks; `test_task_service_reorder_integration.py` reproduces that interleaving.
  - Creates on a list take it `FOR NO KEY UPDATE`, which conflicts with the share lock, so they
    queue against a reorder; they hold no task lock first.
  - **A move** (`TaskService.move_to_list`, Phase 26) takes a list exclusively, so it locks its
    lists **before** its task, as a reorder does: both lists in ascending id — its own list
    `FOR SHARE`, the target `FOR NO KEY UPDATE` — chosen from a plain read; then a plain re-read of
    the task, refusing with `TASK_LIST_CHANGED` **before** waiting for it if it moved meanwhile (a
    task that reached the target may be held by an edit asking for the target `FOR SHARE`, and
    waiting for it would deadlock; nothing can put it on the target once the move holds it); then
    the task row, checked again; then `add_to_list`. `TestAStaleMoveAndAnEdit` reproduces the
    stale-read deadlock. Taking
    the task first deadlocked: two crossing moves each holding their task, and a reorder of one list
    holding it `FOR SHARE` while waiting on the other move's task, closed a cycle
    (`TestCrossingMovesAndAReorder` reproduces it). A reorder of the source list during a move waits
    on the task and then refuses with `TASK_LIST_CHANGED`; a same-list move is a no-op under the
    share lock.
  - **A removal** (`TaskService.remove_from_list`, Phase 27) takes its list `FOR SHARE`, chosen
    from a plain read, then the task row, re-checked; `SqlTaskRepository.remove_from_list` share-locks
    the list again (free). It places nothing, so it never needs the list exclusively — an exclusive
    lock there would upgrade the service's share lock, and two removals from one list would deadlock
    (`test_two_removals_from_one_list_both_land`). List first because a task-first removal closes a
    cycle with a move onto its list and a journal delete holding the move's task. A second removal
    of the same task that waited on it answers the same no-op a later one would, and so does one
    whose list a delete removed while it waited: it reads the task again, which the delete kept
    journal-only (404 if the delete removed it).
  - **No writer may hold a task lock while it waits for a list exclusively** — a list
    delete takes its list before its tasks and never waits for it exclusively (below).
  - A list delete (Phase 29) first takes a transaction-scoped advisory lock on the list id, so two
    deletes of one list serialise rather than refuse each other. It then takes the list
    `FOR SHARE` — keeping out joins and creates, which
    lock it exclusively — then every task on it `FOR NO KEY UPDATE ... ORDER BY id`
    (`TaskRepository.release_list_tasks`), deletes those without both journals and clears
    `task_list_id`, `position`, `due_date` and the recurrence columns on the rest in one `UPDATE`,
    and only then locks the
    list `FOR UPDATE NOWAIT` to delete its row (the FK is `RESTRICT`, so the tasks must go
    first). Another holder of the list at that point may be queued behind one of the delete's
    tasks, so waiting could deadlock; `NOWAIT` refuses any holder with `TaskListBusyError` (409
    `TASK_LIST_CHANGED`, retryable) and the unit of work rolls back. Task writes that lock their task
    first (link writes hold it `FOR SHARE`) wait for the delete and read the task it left: a kept
    one is journal-only, so the write goes on.

  A task write locks only its own task, so a reorder's named task or neighbour can still close
  while the reorder waits: it then refuses with `TaskListChangedConcurrentlyError` (409,
  `TASK_LIST_CHANGED`). A task *reopened* while a reorder waits was not in the set it reordered and
  keeps its own position. A journal merge's anchor re-point (`task_anchor_repository.py`) updates
  tasks by journal without a list lock, so a merge overlapping a reorder of the same tasks can
  deadlock and PostgreSQL aborts one side. The overlap tests in
  `tests/integration/tasks/test_task_repository_list_queries_integration.py` prove joins and moves
  on one list queue on the list lock.
- **`closed_at`** (migration `0147`) orders a list's Completed group. `updated_at` cannot: every
  text, flag or icon edit moves it. `SqlTaskRepository.save()` — the only writer of a task's status
  — stamps it when a task enters a closed status (done → cancelled included, a fresh close), clears
  it on reopening, and leaves it alone otherwise. `ck_tasks_closed_at_matches_status`
  (`(status = 'not_done') = (closed_at IS NULL)`) ties it to the status, and the partial index
  `ix_tasks_task_list_id_closed_at` (`(task_list_id, closed_at DESC, id DESC) WHERE closed_at IS NOT
  NULL`) serves the page. Existing closed tasks were backfilled from `updated_at`. It is not on the
  `Task` entity. Seed rows that set a closed status by hand must set `closed_at` too.
- **Membership events.** The repository never publishes. Its two membership writes that change a
  task's list each have one service caller that publishes `TaskListMembershipChanged`: `add_to_list`
  under `TaskService.move_to_list`, and `remove_from_list` under `TaskService.remove_from_list`.
  Both have a `WritePath` in `test_task_event_completeness_integration.py`.
  `move_within_list` and `arrange_open_tasks` are excluded permanently — the spec gives reordering no event.

#### Recurring tasks (ITER21-006)

Migration `0150` gives a task an optional **recurrence setting** and, on a copy, the task it came
from (spec *Recurring Tasks*). NULL `recurrence_mode` means the task does not recur. The interval is
kept as a count and a unit, as entered ("2 weeks"): a PostgreSQL `interval` would normalise it, and
month and year steps need the domain's
[month-end rule](domain-architecture.md#recurrence-intervals).

| Constraint | Expression | Rule |
|---|---|---|
| `ck_tasks_recurrence_only_on_list` | `recurrence_mode IS NULL OR task_list_id IS NOT NULL` | Invariant 6, its list half (the ordinary-list half needs list kinds, ITER21-007) |
| `ck_tasks_recurrence_mode` | `recurrence_mode IN ('no_date', 'interval', 'series')` | The three modes |
| `ck_tasks_recurrence_interval_matches_mode` | count and unit each present exactly when the mode is `interval` | Interval after completion |
| `ck_tasks_recurrence_interval_unit` | `recurrence_interval_unit IN ('day', 'week', 'month', 'year')` | |
| `ck_tasks_recurrence_interval_count_positive` | `recurrence_interval_count >= 1` | |
| `ck_tasks_recurrence_series_matches_mode` | series present exactly when the mode is `series` | Next journal in a series |
| `ck_tasks_recurrence_of_not_self` | `recurrence_of_task_id <> id` | |

- **Row-level, like 0146's.** A write that takes a task off its list must clear its recurrence in
  the same statement, or `ck_tasks_recurrence_only_on_list` refuses it. The two that do,
  `remove_from_list` and `release_list_tasks`, share one `SET` fragment (`_LEAVE_LIST`).
- **`recurrence_of_task_id` is neither unique nor list-only.** An original that kept its copy
  can be set recurring again and make a second one; and a copy never has a creating journal, so it
  can never become journal-only.
- **Indexes.** Partial indexes `ix_tasks_recurrence_series_id` and `ix_tasks_recurrence_of_task_id`
  (each `WHERE … IS NOT NULL`) serve the foreign keys' delete checks, a series' recurring tasks and
  a task's copies.
- **Owner scoping** is in the services and repositories: both foreign keys are single-column, as for
  `task_list_id`.
- **A copy is inserted in its original's place**, not at the bottom.
  `SqlTaskRepository.insert_recurring_copy` selects the list and position from the original's own
  row, which is also its owner check. The two rows share a position, which `(position, id)` allows,
  and the original is closed. It takes no exclusive list lock: the completion already holds the list
  `FOR SHARE`, and upgrading would deadlock two completions on one list.
- **A reorder re-reads for one.** Locking the open tasks can wait for a completion and miss its
  copy, so a reorder reads them again and, if they differ, rolls back to a savepoint and locks them
  afresh. Keeping the first locks would break the ascending order and could deadlock two reorders.
- **A list delete can miss a copy.** One that was waiting for the completed task releases the
  tasks it could see, and the `RESTRICT` foreign key then refuses the list (`23001`, or `23503`
  before PostgreSQL 18). `SqlTaskListRepository.delete` answers `TaskListBusyError`, the retryable
  409 it gives for any other holder, and the whole delete rolls back.
- **Lock order: series, journals, tasks, list.** A completion holds the series
  `FOR KEY SHARE`; a write that settles its waiting tasks (an event cancelled or restored, a journal
  merged or joining) takes it `FOR NO KEY UPDATE`, so two of them queue without stopping a completion;
  a series delete or merge takes it `FOR UPDATE`. A journal whose event is changing is taken `FOR UPDATE`, which a completion's
  `FOR KEY SHARE` on its next journal respects. The ordinary edit's `FOR NO KEY UPDATE` does not, so a
  copy could otherwise land in a journal as it was cancelled.
- **A copy is never older than its original's close.** `insert_recurring_copy` stamps `created_at`
  with the later of `now()` and the original's `closed_at`. `now()` is when the transaction began, so
  a sync begun just before a cancellation would otherwise make a copy that did not count as one.
- **A few rare deadlocks are accepted**, where the caller already holds something later in that order:
  a journal joining a series from Google (holding the recurrence key and the journal) against a merge
  of that series; a series merge, or the sync's split fold, which settles while holding its tasks,
  against a delete of one of its journals; and a series merge, which holds the lists its confirmed
  pairs moved while it compares tasks, against an edit of a task on one of those lists. PostgreSQL aborts one side whole; the stream redelivers, or the user retries.
- The downgrade refuses while any task recurs or records its original.

Migration `0152` adds `stopped_series_name` (`varchar(500)`, as `journal_series.name`): the series a
completed task found no next journal in. It is a name, not a reference, because the series can later
be renamed, merged or deleted. `ck_tasks_stopped_series_only_when_done` keeps it to done tasks, so a
write that moves a task off *done* must clear it in the same statement. The downgrade refuses while
any task has one.

Migration `0157` adds `redated_by_hand` (`boolean`, default false): the user has changed when this list
task is due. It keeps a recurring task's copy where they put it when an event in its series is
cancelled or restored. The retained intermediate link cannot stand in for it, because the user can
remove that link and deleting the journal takes it away.

### Photo Integration (Iteration 4)
```sql
-- To be implemented when Immich integration is added
CREATE TABLE photo_metadata (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    immich_id VARCHAR(255) UNIQUE NOT NULL,
    filename VARCHAR(255) NOT NULL,
    taken_at TIMESTAMP WITH TIME ZONE,
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

### External Integration Tables (Later Iterations)

#### Google Sync State (When Google Integration Added)
```sql
-- To be implemented when Google sync features are added
CREATE TABLE google_sync_state (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type VARCHAR(50) NOT NULL,
    local_id UUID NOT NULL,
    google_id VARCHAR(255) NOT NULL,
    etag VARCHAR(255),
    last_synced TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    sync_status VARCHAR(20) DEFAULT 'synced',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(entity_type, local_id)
);
```

#### Contact Interactions (When Interaction Tracking Added)
```sql
-- To be implemented when interaction tracking is added
CREATE TABLE contact_interactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contact_id UUID NOT NULL REFERENCES contacts(id),
    interaction_type VARCHAR(50) NOT NULL,
    description TEXT,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

#### Sync Jobs — Fan-Out Hierarchy (ITER14-003)

The `sync_jobs` table tracks integration sync-job history. To support **non-blocking
fan-outs** (orchestrator jobs that dispatch child batch jobs and return immediately
instead of blocking on `asyncio.gather`), the table carries a parent↔child hierarchy
and an additional status. Model: `core_shared/core_shared/models/sync_job.py`;
repository: `core_shared/core_shared/repositories/sync_job_repository.py`.

**`status` value `in_progress`** — added to the `ck_sync_jobs_status` check
constraint (alongside `queued`, `running`, `completed`, `failed`, `cancelled`). It
marks a parent (orchestrator) job whose children have been **dispatched and are still
running**. It is distinct from `running` (a job actively executing on a worker):
`in_progress` specifically means "fan-out dispatched, awaiting children". A parent is
finalised to `completed`/`failed` by the periodic reconciliation job (ITER14-003
Phase 2).

**Hierarchy columns on `sync_jobs`:**

| Column | Type | Notes |
|---|---|---|
| `parent_job_id` | `VARCHAR(255)` NULL | Self-referencing FK → `sync_jobs.job_id` (`ON DELETE CASCADE`), indexed. Links a child batch job to its orchestrator; `NULL` for top-level jobs. |
| `expected_children` | `INTEGER NOT NULL DEFAULT 0` | Number of child jobs the orchestrator dispatched. |
| `completed_children` | `INTEGER NOT NULL DEFAULT 0` | Children that completed successfully; incremented atomically (`SET completed_children = completed_children + 1`). |
| `failed_children` | `INTEGER NOT NULL DEFAULT 0` | Children that failed; incremented atomically. |

The counters are a **fast path** only — reconciliation aggregates the actual child
rows (`SyncJobRepository.aggregate_children`) as the authoritative completion check,
so a missed counter increment cannot strand a parent. Children are persisted as their
own `sync_jobs` rows (replacing the previous synthetic, non-persisted batch IDs).

Migration: `backend/app/migrations/versions/0088_add_sync_job_fanout_hierarchy.py`
(additive; existing rows backfill counters to `0` and keep `parent_job_id` NULL).

#### Unmatched Participant Emails

`journal_unmatched_participant_emails` holds, per journal, the participant
emails inbound sync could not resolve to a contact of the journal's owner: the
source of contact suggestions. An address only another user's contact holds is
unmatched too. Written only by `JournalOutboxEventProcessor`, which replaces a
journal's rows on every sync.

| Column | Type | Notes |
|---|---|---|
| `journal_id` | `INTEGER` | PK part; FK → `journals.id` (`ON DELETE CASCADE`) |
| `email` | `VARCHAR(320)` | PK part; always lower-case (check constraint); indexed |
| `display_name` | `VARCHAR(255)` NULL | As the integration reported it |
| `relationship_type` | `VARCHAR(50)` | `JournalContactRelationshipType` |
| `status` / `role` | `VARCHAR(50)` NULL | `AttendeeStatus` / `ContactEventRole`, reused when a contact is later linked |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Migration: `backend/app/migrations/versions/0116_create_journal_unmatched_participant_emails.py`.

`contact_suggestion_ignores` is each user's persistent list of emails never to
suggest as contacts. PK `(user_id, email)`; `email` is lower-case (check
constraint); `provenance` records where the ignore came from (`ui` / `mcp`).
Migration: `backend/app/migrations/versions/0117_create_contact_suggestion_ignores.py`.

## MeiliSearch Integration

### Search Engine Architecture
MeiliSearch runs as a separate Docker container and provides fast, typo-tolerant search across all entities. Data is synchronized from PostgreSQL using the transactional outbox pattern.

### Search Indexes Structure
```javascript
// Contacts Index (contacts_index)
{
  "id": 1,
  "user_id": "oauth-subject",
  "first_name": "John",
  "last_name": "Smith",
  "full_name": "John Smith",
  "email": "john.smith@example.com",
  "phone": "+61 400 123 456",
  "tags": ["work", "client"],
  "notes_content": "Important client for project X",
  "entity_type": "contact",
  "created_at": "2024-01-01T10:00:00Z",
  "updated_at": "2024-01-01T10:00:00Z"
}

// Global Search Index (global_search_index)
{
  "id": "contact_1",
  "title": "John Smith",
  "content": "john.smith@example.com +61 400 123 456 Important client",
  "entity_type": "contact",
  "entity_id": 1,
  "tags": ["work", "client"],
  "created_at": "2024-01-01T10:00:00Z"
}
```

### Event-Driven Synchronization
1. **Domain Event**: Contact created/updated/deleted
2. **Outbox Storage**: Event stored in `event_outbox` table within same transaction
3. **Background Processing**: FastAPI background task polls outbox every 10 seconds
4. **MeiliSearch Update**: Index updated based on event type
5. **Mark Processed**: Event marked as processed in outbox

### Search Configuration
```python
# MeiliSearch index settings
CONTACT_INDEX_SETTINGS = {
    "searchableAttributes": [
        "first_name",
        "last_name",
        "full_name",
        "email",
        "phone",
        "notes_content"
    ],
    "filterableAttributes": [
        "user_id",  # every contact query filters on the owner
        "tags",
        "entity_type",
        "created_at"
    ],
    "sortableAttributes": [
        "created_at",
        "updated_at",
        "last_name"
    ]
}
```

## PostgreSQL Features and Patterns

### JSON Column Usage
```sql
-- Flexible metadata storage
UPDATE contacts SET tags = tags || '["work"]'::jsonb WHERE id = ?;

-- Query JSON data
SELECT * FROM contacts WHERE tags @> '["family"]';

-- Extract JSON values
SELECT name, tags->>'work' as work_info FROM contacts;
```

### Full-Text Search (PostgreSQL)
```sql
-- Add search vector column (when needed)
ALTER TABLE contacts ADD COLUMN search_vector tsvector;

-- Update search vector
UPDATE contacts SET search_vector =
    to_tsvector('english', coalesce(name,'') || ' ' || coalesce(email,'') || ' ' || coalesce(notes,''));

-- Create GIN index for fast search
CREATE INDEX idx_contacts_search ON contacts USING gin(search_vector);

-- Search query
SELECT * FROM contacts
WHERE search_vector @@ plainto_tsquery('english', 'john smith');
```

### Advanced Indexing (Added as Needed)
```sql
-- Partial indexes for active records
CREATE INDEX idx_contacts_active ON contacts(created_at) WHERE updated_at > NOW() - INTERVAL '1 year';

-- Composite indexes for common queries
CREATE INDEX idx_contacts_name_email ON contacts(name, email);

-- JSON indexes for tag queries
CREATE INDEX idx_contacts_tags_gin ON contacts USING gin(tags);
```

## Migration Strategy

### Alembic Migration Approach
```python
# Example migration for contacts domain tables
"""Create contacts domain tables

Revision ID: 001_create_contacts_domain
Revises:
Create Date: 2024-01-01 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

def upgrade():
    # Create contacts table
    op.create_table('contacts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('first_name', sa.VARCHAR(length=100), nullable=False),
        sa.Column('last_name', sa.VARCHAR(length=100), nullable=True),
        sa.Column('middle_name', sa.VARCHAR(length=100), nullable=True),
        sa.Column('nick_name', sa.VARCHAR(length=100), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.PrimaryKeyConstraint('id')
    )

    # Create tags table
    op.create_table('tags',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.VARCHAR(length=100), nullable=False),
        sa.Column('parent_id', sa.Integer(), nullable=True),
        sa.Column('color', sa.VARCHAR(length=7), nullable=True),
        sa.Column('description', sa.TEXT(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['parent_id'], ['tags.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
        sa.CheckConstraint("name ~ '^[a-zA-Z0-9_&-]+$'", name='tag_name_format')
    )

    # Create contact_methods table
    op.create_table('contact_methods',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('contact_id', sa.Integer(), nullable=False),
        sa.Column('method_type', sa.VARCHAR(length=20), nullable=False),
        sa.Column('value', sa.TEXT(), nullable=False),
        sa.Column('label', sa.VARCHAR(length=50), nullable=True),
        sa.Column('is_primary', sa.Boolean(), server_default='false', nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.CheckConstraint("method_type IN ('email', 'phone')", name='valid_method_type'),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )

    # Create contact_addresses table
    op.create_table('contact_addresses',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('contact_id', sa.Integer(), nullable=False),
        sa.Column('label', sa.VARCHAR(length=50), nullable=True),
        sa.Column('street_line_1', sa.VARCHAR(length=255), nullable=False),
        sa.Column('street_line_2', sa.VARCHAR(length=255), nullable=True),
        sa.Column('locality', sa.VARCHAR(length=100), nullable=True),
        sa.Column('region', sa.VARCHAR(length=100), nullable=True),
        sa.Column('postal_code', sa.VARCHAR(length=20), nullable=True),
        sa.Column('country_code', sa.VARCHAR(length=2), nullable=False),
        sa.Column('is_primary', sa.Boolean(), server_default='false', nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )

    # Create unique constraint for primary methods
    op.create_index('idx_contact_methods_unique_primary', 'contact_methods',
                   ['contact_id', 'method_type'], unique=True,
                   postgresql_where=sa.text('is_primary = true'))

    # Create unique constraint for primary addresses
    op.create_index('idx_contact_addresses_unique_primary', 'contact_addresses',
                   ['contact_id'], unique=True,
                   postgresql_where=sa.text('is_primary = true'))

    # Create contact_notes table
    op.create_table('contact_notes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('contact_id', sa.Integer(), nullable=False),
        sa.Column('content', sa.TEXT(), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )

    # Create contact_tags junction table
    op.create_table('contact_tags',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('contact_id', sa.Integer(), nullable=False),
        sa.Column('tag_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tag_id'], ['tags.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('contact_id', 'tag_id')
    )

    # Create contact_history table
    op.create_table('contact_history',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('entity_type', sa.VARCHAR(length=50), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('action', sa.VARCHAR(length=20), nullable=False),
        sa.Column('field_name', sa.VARCHAR(length=100), nullable=True),
        sa.Column('old_value', sa.TEXT(), nullable=True),
        sa.Column('new_value', sa.TEXT(), nullable=True),
        sa.Column('changed_by', sa.VARCHAR(length=100), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.CheckConstraint("action IN ('created', 'updated', 'deleted')", name='valid_action'),
        sa.PrimaryKeyConstraint('id')
    )

    # Create all indexes (see database design document for complete list)
    # Contact indexes
    op.create_index('idx_contacts_first_name', 'contacts',
                   [sa.text("to_tsvector('english', first_name)")], postgresql_using='gin')
    op.create_index('idx_contacts_last_name', 'contacts',
                   [sa.text("to_tsvector('english', last_name)")], postgresql_using='gin')

def downgrade():
    op.drop_table('contact_history')
    op.drop_table('contact_tags')
    op.drop_table('contact_notes')
    op.drop_table('contact_addresses')
    op.drop_table('contact_methods')
    op.drop_table('tags')
    op.drop_table('contacts')
```

### Iterative Schema Evolution
- **Iteration 1**: Basic contacts table with essential fields
- **Iteration 2**: Add calendar/events tables when calendar features implemented
- **Iteration 3**: Add journal tables when journal features implemented
- **Iteration 4**: Add photo/Immich integration tables when photo features implemented
- **Future**: Add additional tables as features are developed

## Data Layer Implementation

### Repository Pattern (Python)
Each domain implements repositories following the Repository pattern:

```python
# Abstract repository interfaces
from abc import ABC, abstractmethod
from typing import List, Optional

class ContactRepository(ABC):
    @abstractmethod
    async def find_by_id(self, contact_id: int) -> Optional[Contact]:
        pass

    @abstractmethod
    async def find_by_email(self, email: str) -> Optional[Contact]:
        pass

    @abstractmethod
    async def search(self, query: str) -> List[Contact]:
        pass

    @abstractmethod
    async def save(self, contact: Contact) -> Contact:
        pass

    @abstractmethod
    async def delete(self, contact_id: int) -> None:
        pass

    @abstractmethod
    async def get_contacts_by_tag(self, tag_id: int) -> List[Contact]:
        pass

class TagRepository(ABC):
    @abstractmethod
    async def find_by_id(self, tag_id: int) -> Optional[Tag]:
        pass

    @abstractmethod
    async def find_by_name(self, name: str) -> Optional[Tag]:
        pass

    @abstractmethod
    async def get_all(self) -> List[Tag]:
        pass

    @abstractmethod
    async def get_children(self, parent_id: int) -> List[Tag]:
        pass

    @abstractmethod
    async def save(self, tag: Tag) -> Tag:
        pass

    @abstractmethod
    async def delete(self, tag_id: int) -> None:
        pass

class ContactHistoryRepository(ABC):
    @abstractmethod
    async def get_contact_history(self, contact_id: int) -> List[ContactHistoryEntry]:
        pass

    @abstractmethod
    async def record_change(self, entry: ContactHistoryEntry) -> ContactHistoryEntry:
        pass
```

### SQLAlchemy Core Implementation

- **Connection Injection**: Repositories receive AsyncConnection in constructor
- **Explicit Queries**: Use SQLAlchemy text() with parameterized queries
- **Complex Joins**: Handle contact aggregates with LEFT JOINs for methods, notes, tags
- **Transaction Management**: Handled at service layer, repositories use provided connection
- **Type Safety**: Return domain models, not database rows

_See [Domain Architecture](./domain-architecture.md) for detailed repository patterns and examples._

### Transaction Management & Commit Timing

The request-scoped `AsyncConnection` runs in **commit-as-you-go** mode
(`engine.connect()` in `app/infrastructure/di/database.py`), *not* `engine.begin()`.
This matters because FastAPI/Dishka run `yield`-dependency teardown **after** the
HTTP response has been sent — so committing at teardown lets a client's immediate
follow-up request read pre-commit state (the read-after-write race, issue #945).
Writes are therefore committed **before the response is sent**.

**Rules:**

- **Writes** are an explicit unit of work in the **service layer**, via
  `app/infrastructure/unit_of_work.py`:
  - `@transactional` on a service write method, or `async with unit_of_work(connection):`
    around the write. Commits on success, rolls back on error, and is
    **re-entrant** (nested units join the outer one; only the outermost commits).
    Re-entrancy is tracked with a depth counter on `connection.info`, not
    `in_transaction()`, because a prior read autobegins a transaction.
  - `savepoint(connection)` (a SAVEPOINT) for batch loops that roll back one item
    and continue.
- **Reads** use no transaction helper. Their autobegun transaction is rolled back
  when the connection closes (a harmless no-op).
- **A read whose value decides a write must lock the row it read** — a locking
  read (`SELECT … FOR NO KEY UPDATE`, e.g. `TaskRepository.find_by_id_for_update`)
  inside the unit of work, not the plain finder. Without it two overlapping
  requests both read the old state, both conclude their change is allowed, and
  the later write wins: the rule the check exists to enforce is bypassed by
  timing rather than by request. This is not only about losing a *field* — a
  read-decide-write sequence can lose a *rule* even when the row has exactly one
  mutable column. Prefer `FOR NO KEY UPDATE` over `FOR UPDATE` so foreign-key
  checks from child inserts (`FOR KEY SHARE`) are not made to queue behind it.
  Ordinary reads that only display or return a row take no lock — a lock nobody
  needs is a lock somebody else waits on.
- **Controllers never open transactions** — that is a smell; transaction
  boundaries belong in the service layer.
- **MCP tools** are controller-equivalent and must **not** open transactions:
  a write tool calls a `@transactional` service that owns the commit (the mounted
  MCP sub-app has no commit middleware, so the *service* — never the tool — is
  the commit boundary).
- **No commit backstop:** the connection provider never commits at teardown.
  Every write path — REST handlers (via services) and MCP tools — commits
  explicitly in the service layer before the response. On normal exit the
  connection closes and any still-open transaction (typically read-only, but
  also an uncommitted write if a path forgot its `unit_of_work`) is rolled back;
  on error the provider rolls back. A write that forgets its `unit_of_work` is
  therefore *not* silently committed — it is discarded, which surfaces the bug
  rather than hiding it. (Historically a `CommitOnResponseMiddleware` plus a
  teardown-commit net covered un-migrated endpoints during the #945 migration;
  both were removed once all write paths used explicit units of work.)

The transactional outbox (`event_outbox`) is written on the **same** connection
as the business data, so the same commit publishes events atomically with the
write.

## Performance Considerations

### Query Optimization (PostgreSQL)
- Use parameterized queries for security and performance
- Implement query result caching where appropriate
- Leverage PostgreSQL-specific features (JSONB, full-text search)
- Use EXPLAIN ANALYZE for performance analysis
- Add indexes incrementally based on actual usage patterns

### Connection Management
- Use asyncpg connection pooling for concurrent access
- Proper async connection lifecycle management
- Timeout and retry strategies for external integrations
- Connection health monitoring in application health checks

### Data Growth Strategy
- Start simple with single table approach
- Add partitioning when data volume requires it
- Implement archival strategies as needed
- Monitor query performance and add indexes incrementally

## Related Documents

- [Architecture Overview](../architecture.md) - High-level system architecture and navigation
- [Domain Architecture](./domain-architecture.md) - How domains interact with the database
- [Technology Stack](./technology-stack.md) - ORM and database technology choices
- [Security & Performance](./security-performance.md) - Database security and optimization
