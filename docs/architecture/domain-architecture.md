# Domain Architecture - Lifecontour

This document provides detailed information about the domain-driven architecture, component design, project structure, and implementation patterns.

## Component Details

### 1. Client Interfaces

#### MCP Protocol Interface
- **Purpose**: Provide AI assistants with structured access to personal data
- **Implementation**: Custom MCP server with defined tools and resources
- **Key Features**:
  - Contact search and management tools
  - Journal entry creation and retrieval
  - Calendar event access
  - Photo association and search
  - Relationship analysis and insights

#### Web Interface
- **Technology**: React with Next.js or Vite
- **Purpose**: Human-friendly interface for data management
- **Key Features**:
  - Contact management dashboard
  - Rich text journal editor
  - Calendar views
  - Photo associations with links to Immich
  - Analytics and insights
  - Contact Editor

### 2. API Adapters (Driving Adapters)

#### MCP Server Adapter
- **Framework**: `@modelcontextprotocol/sdk` with Streamable HTTP Transport
- **Architecture Role**: Driving adapter that calls into domain use cases
- **Transport**: HTTP-based for web-compatible AI client integration
- **Responsibilities**:
  - Tool registration and execution via MCP SDK
  - Resource management and caching
  - HTTP-based authentication and session management
  - Request/response formatting per MCP specification
  - Dependency injection into domain services
  - Connection management for multiple AI clients

#### REST API Server Adapter
- **Framework**: FastAPI with Python
- **Standard**: JSON API specification compliance
- **Architecture Role**: Driving adapter that calls into domain use cases
- **Authentication**: Session-based authentication with Starlette SessionMiddleware
- **Responsibilities**:
  - HTTP request handling with automatic OpenAPI documentation
  - JSON API response formatting
  - Session-based authentication middleware
  - Input validation with Pydantic models
  - Rate limiting and CORS configuration
  - Error handling per JSON API spec
  - Service factory functions for dependency injection

### 3. Domain Layer (Hexagonal Core)

#### Domain Structure
Each domain follows the same internal structure:
```
domain/
├── models/           # Domain models
├── events/           # Domain events
|── adpters/          # Interfaces for external dependencies
|   ├── sql/              # Database adapters
|   ├── http/             # External API adapters
|   ├── events/           # Event publishing adapters
|   └── cache/            # Caching adapters (optional)
```

#### Contacts Domain
- **Entities**: Contact, Tag, ContactMethod, ContactNote, ContactAddress
- **Value Objects**: Email, PhoneNumber, Address, TagName, CountryCode
- **Domain Services**: ContactValidationService, TagHierarchyService, ContactHistoryService, AddressValidationService, UpcomingImportantDatesService
  (see *[Upcoming important dates](#upcoming-important-dates)*)
- **Ports**: ContactRepository, TagRepository, ContactHistoryRepository, ContactEventPublisher, ContactImportanceRepository, UpcomingImportantDateRepository
- **Ownership**: contacts, tags and custom date types follow the [Ownership](#ownership) contract,
  including its `ContactRepository` exceptions. The child-row check is
  `ContactValidationService.validate_contact_exists`. `ContactHistoryService` proves the contact
  is the reader's before either history read
- **Custom date types**: an important date may carry only a type its
  contact's owner owns: `add_important_date` / `update_important_date` check it in the write SQL
  and write nothing otherwise, so a foreign type is `CUSTOM_DATE_TYPE_NOT_FOUND` on every surface
  that stores a date (add, edit, whole-contact create and update). Reads that join a date to its
  type's name stay keyed by the date, which that rule keeps within one owner
- **Business Rules**:
  - Contact name validation (first_name required)
  - Email uniqueness validation: the service checks within the owner's contacts; the
    system-wide `ix_contact_methods_email_unique` index still refuses an address another user's
    contact holds, with a `DuplicateEmailError` that names no contact of theirs
  - Tag naming constraints (alphanumeric, -, _, & only)
  - Maximum 25 tags per contact
  - Primary contact method enforcement (one primary per type)
  - Primary address enforcement (one primary per contact)
  - Archived methods and addresses are never primary: archiving the primary
    demotes it in the same write (both changes reach the history), and an
    archived value cannot be made primary. Archived values still match
    (search, attendee resolution, suggestions, email uniqueness) but are never
    synced to an integration
  - Address validation (street_line_1 and country_code required)
  - Country code validation (ISO 3166-1 alpha-2 format)
  - Region normalisation: an AU, US or CA region given as its ISO 3166-2
    code or name, in any case or accents ("new south wales", "Québec"), is
    stored as the code, and a blank region is stored empty. One no subdivision
    matches is rejected on a write; the Google import skips that address and
    flags it for review instead (#1820). Postcodes are not validated. The
    rules live in `core_shared.models.contacts.regions`, shared with the import
  - Contact history tracking for all changes
- **Domain Events**: ContactCreated, ContactUpdated, ContactDeleted, TagAssigned, TagRemoved, ContactMethodAdded, ContactNoteAdded, ContactAddressAdded

#### Calendar Domain
- **Entities**: Event, Reminder
- **Value Objects**: DateTime, Duration, Location
- **Domain Services**: ConflictDetectionService, MeetingPreparationService
- **Ports**: EventRepository, GoogleCalendarService, EventEventPublisher
- **Business Rules**:
  - Event conflict detection
  - Recurring event logic
  - Time zone handling
  - Meeting preparation workflows

#### Journal Domain
See [Journal System Specification](../journal-system-specification.md) for comprehensive domain design including:
- **Entities**: Journal (base), 15 journal types with type-specific data tables
- **Value Objects**: DateRange, Route, TypeDependencies
- **Domain Services**: JournalService, TypeManagementService, MergeService, JournalDateResolver
  (see *[Journal date resolution (user-local)](#journal-date-resolution-user-local)*)
- **Ports**: JournalRepository, RouteRepository, IntegrationWorkerInterface
- **Business Rules**:
  - Type system with automatic dependency resolution
  - Hierarchical organization (max 5 levels)
  - Contact relationship management (4 types). **A journal's people are its owner's contacts:**
    `JournalContactService.add_contact_to_journal` takes the journal's owner and checks the contact
    with the owner-scoped `contact_exists` before writing, so another user's contact is
    `ContactNotFoundError` (404) on REST and MCP, and the composite create/update skip it exactly
    as they skip a missing one. Inbound calendar attendees resolve by email within the journal
    owner's contacts only (`ContactResolver.resolve_by_email`); an address only another user's
    contact holds is recorded as an unmatched participant
  - Integration conflict resolution
  - Route tracking and reuse
  - **Contact and journal tags** follow the [Ownership](#ownership) contract (the tag
    hierarchy's descendant walk is scoped at every level). A `Tag` parsed from a sync payload is a
    name only, owned by the contact it is resolved for. Tag names given on contact or journal
    create/update, and inbound Google group names, resolve among that entity's owner's tags. A
    foreign tag id in a list filter is kept, so it matches nothing

#### Tasks Domain
See [Home Dashboard & Tasks Specification](../product-specifications/home-dashboard-and-tasks-product-specification.md#tasks)
for the behaviour contract. A task is a short plain-text commitment anchored to exactly two journals —
the *creating* journal where it arose and the *due* journal where it matters.
- **Entities**: `Task` (`core_shared/core_shared/models/tasks/entities.py`); `TaskList`
  (`core_shared/core_shared/models/tasks/task_list.py`) — a user's named home for tasks, added by
  [Task Lists and Navigation](../product-specifications/task-lists-and-navigation-product-specification.md#task-lists)
  (ITER21-001). Lists are part of the tasks domain, not a domain of their own: a list refusal is a
  `TaskListValidationError`, a subclass of `TaskValidationError`, so it reaches REST and MCP as a
  400 with the field as data exactly as a task refusal does. The entity validates the owner, a
  non-blank name of at most `MAX_TASK_LIST_NAME_LENGTH` (200), the icon and a non-negative
  position; `position` is `None` until the repository places a new list at the bottom on insert,
  the same way `id` is. A list may name one `associated_journal_id` (a positive id; owner checked
  by the service that sets it), which an archived list keeps. Fields are keyword-only
- **List kinds** (ITER21-007): `TaskList.kind` is ordinary, template or instance, set when the list is
  made and never changed. The entity mirrors the CHECKs of migration `0155` (see
  [Database Design → List kinds and templates](database-design.md#list-kinds-and-templates-iter21-007)):
  only a template has a `series_attachment`, and it has no associated journal and is not itself a
  copy; only an instance can be `auto_archived`. `SeriesAttachment`
  (`core_shared/core_shared/models/tasks/series_attachment.py`) holds the series and its
  `RegenerationMode` as one value, so neither exists without the other. That a copy's source is a
  template, and that the series is the owner's, are service rules
- **Reading templates.** `TaskTemplateReadService` is the only read that returns a template. It answers
  with `TemplateView` (`core_shared/core_shared/models/tasks/template.py`): the list, its task count,
  how many of the owner's lists were copied from it (ordinary and instance, archived included) and
  the series it is attached to. `TemplateWithTasks` adds its tasks as `TemplateTask`, which has no
  status, date, journal or recurrence field. A missing template, another user's, and a list that is
  not a template are all `TaskTemplateNotFoundError` (404)
- **A template holds no work.** `TaskList.is_working_list` is true of every kind but a template, and
  `TaskList.ensure_tasks_writable()` refuses a template with `TaskListIsTemplateError` (409) before it
  applies the archived rule. Every task write asks it: the ones that reach a list through
  `TaskService._hold_list_writable`, and the create, move and agent reorder that lock the list
  themselves. So a template's tasks never gain a status change, a date, a journal or a recurrence. The
  database cannot hold this rule, since a task's row does not know its list's kind. A contact merge
  still re-points a template task's contact links, as it does an archived list's. Working-list reads
  leave templates out: `list_for_user` in SQL, and `get_task_list_view` and `TaskReadService`'s list
  reads as `TaskListNotFoundError`. Reads that find tasks by a date or a journal need no filter,
  because a template task has neither
- **An instance list is listed while timely.** `list_for_user` holds the rule, in SQL, and takes the
  window from its caller: `timely_window` (`services/upcoming_bounds.py`) gives today to seven days
  ahead in the user's timezone, the dashboard's own window. `TaskListService.move_task_list` passes
  the ids that listing returned to `reorder_task_lists`, so a move's index counts exactly the lists
  the user sees and the two cannot disagree. `TaskListListing.include_next_copies` adds each
  template's next copy, for a surface that chooses a list rather than showing or ordering them
- **Domain Enums**: `TaskListKind` (`task_list.py`) and `RegenerationMode` — for each journal when it
  is created, or after the previous one has passed (`series_attachment.py`); `TaskStatus` — not done
  (default), done, cancelled
  (`core_shared/core_shared/models/tasks/task_status.py`); `TaskIcon` — the fixed set of icon keys
  a list or task may carry (`core_shared/core_shared/models/tasks/task_icon.py`). The keys are the
  published contract and are **add-only**: the database holds no CHECK on icon values (see
  [Database Design → Task lists](database-design.md#task-lists-iter21-001)), so a renamed or removed key would leave
  unreadable rows
- **Business Rules**:
  - A **journal-only task** (one with no list) has both journal anchors, which can never be absent
    at any point in its life; the entity validates their presence, and the schema enforces it (see
    [Database Design](database-design.md))
  - **A task may live on a list** (ITER21-001). `Task` carries `task_list_id`, `position`,
    `due_date`, `flagged` and `icon`, and both anchors are optional — but the entity enforces the
    spec's *Core invariants* 1–5, mirroring the CHECKs of migration `0146`: a list or both journals;
    a due date only on a list and never beside a due journal; a position only on a list, never
    negative. `due_date` is a `date`, never a `datetime`; `icon` a `TaskIcon`; `flagged` a `bool`.
    Like `TaskList`, the entity is keyword-only and a new list task's `position` is `None` until the
    repository places it. Whether a due date is today or later needs the user's timezone and is a
    service rule
  - **Narrowing to a journal-only task.** Retargeting still needs both anchors as `int`s, and the
    journal create checks the row it saved has both (`TaskCreated` itself carries nullable journal
    ids since a task can be created on a list). They narrow through `Task.require_anchor(anchor)`,
    which raises `TaskAnchorMissingError` — a `RuntimeError`, deliberately not a `DomainError`, since
    reaching it means a list task got somewhere none can yet go (a broken invariant, surfacing as a
    500), not a request a client could correct. The phase that teaches each surface about list
    tasks replaces its narrowing. The readers already have: the read model's refs and the REST and
    MCP task schemas are nullable, and the journal-only surfaces narrow a read model through
    `TaskReadModel.require_journal(anchor)`, which raises the same error
  - The creating and due journals may be the same journal
  - Validation is split by what each layer can know: the entity checks the owner, the text and the
    anchors a task with no list requires; whether the due journal exists, is owned by the acting user and is
    future-dated **at the moment it is set** needs journal data and the user's timezone, so it is
    enforced in the service layer where REST and MCP both inherit it
  - *Lapsed* is derived, never stored — a not-done task whose due journal has ended or been cancelled
  - **Contact links are a plain reference.** They carry no relationship type, no role and no
    attendance status — unlike journal-contact relationships, which carry all three — and nothing
    parses contacts out of the task text. They are editable in **any** status, so no status is read
    or written when one is added or removed, and both operations are idempotent. A linked contact
    must be the acting user's: `TaskService._resolve_contacts` checks with the owner-scoped
    `find_names_by_ids`, so another user's contact is not found. Unlinking deliberately does *not* require the contact to still exist, because
    `task_contacts` cascades from the contact side and the row is already gone
  - **A journal's role decides which rules reach it.** Only *intermediate* journals are rows in
    `task_intermediate_journals`; the creating and due journals are columns on the task. So the
    intermediate-link surface can neither add an anchor nor remove an anchor *role*, and both
    attempts raise `TaskJournalIsAnchorError` (409) naming which anchor it was — an explicit refusal
    rather than a silent no-op, because "there was no row to remove" would read to a caller as "it
    was not attached". Attaching is otherwise idempotent (the composite primary key's, with no
    read-then-add), requires the journal to exist and be the acting user's (answered with the
    journal domain's own `JournalNotFoundError`, since an intermediate journal is not an anchor),
    and is editable in any status. Detaching does *not* require the journal to still exist, on the
    contact link's cascade reasoning
  - **A journal can hold an anchor role *and* an intermediate link at once, and the detach refusal
    is conditioned on that.** Retargeting keeps the previous due journal as an intermediate link and
    never unlinks, so attaching a journal and then retargeting onto it leaves both. Detach therefore
    deletes first and refuses only when nothing was removed: refusing on the anchor alone would make
    a link the user created permanently unremovable, contradicting the specification's "intermediate
    links can be removed". The anchor column is never touched either way
  - **Intermediate links are explicit only, with exactly one exception.** Nothing infers a link
    from where a user happened to be when they edited a task; the sole automatic link is
    `retarget_due_journal` retaining the previous due journal, which is what keeps a repeatedly
    deferred task's trail visible. A link created either way is an ordinary one the user may remove
  - **The link methods read the task without a lock**, unlike `set_status` and
    `retarget_due_journal`, which decide a rule from the status they read and write that decision
    back. The only state that can move under a link call is a concurrent retarget making the
    journal an anchor, and a journal that is both the due anchor and an intermediate link is a
    shape retargeting produces legitimately, so a lock would narrow a window onto a supported
    outcome — and would deepen the merge lock-order inversion ITER18-002 Phase 6 exists to remove
- **Ports**: `TaskRepository` (`backend/app/core/tasks/models/repositories.py`), implemented by
  `SqlTaskRepository` (`backend/app/core/tasks/adapters/sql/task_repository.py`) and provided at
  request scope by `TaskProvider` (`backend/app/infrastructure/di/tasks.py`);
  `TaskAnchorRepository` in the same module, implemented by `SqlTaskAnchorRepository`
  (`backend/app/core/tasks/adapters/sql/task_anchor_repository.py`) — see
  *[The journal delete guard](#the-journal-delete-guard)* below; and `TaskContactRepository`,
  implemented by `SqlTaskContactRepository`
  (`backend/app/core/tasks/adapters/sql/task_contact_repository.py`) and provided by
  `ContactProvider` — see *[A contact merge carries the task's
  people](#a-contact-merge-carries-the-tasks-people)* below.
  **The two extra ports exist for the same reason and it is not symmetry.** `TaskRepository` is
  owner-scoped by contract, and each of the other two hands a *different domain* the narrow
  capability its own data integrity needs — moving journal links, moving contact links — without
  handing it the ability to change a task's text, status or existence. Neither is owner-scoped,
  because each stands in for what a foreign key would otherwise do.
  The fourth port is not one of those: `TaskListRepository` (same module), implemented by
  `SqlTaskListRepository` (`backend/app/core/tasks/adapters/sql/task_list_repository.py`) and
  provided by `TaskProvider`, persists the tasks domain's own lists under the same owner-scoping
  contract as `TaskRepository` (an unowned list is
  `None` or `TaskListNotFoundError`). It places a new list at the bottom of **all** the owner's
  lists, archived included, so unarchiving returns a list to its old place; saving never changes a
  list's position, which only reordering moves. `list_for_user` takes a `TaskListArchiveFilter`
  (`core_shared.models.tasks`): `ACTIVE` (default) and `ALL` in `(position, id)` order, `ARCHIVED`
  most-recently-archived first. Whether a list may be written while archived is decided by the
  entity — `TaskList.ensure_writable()` raises `TaskListArchivedError` (409) for an archived list —
  and every service write but unarchive calls it right after its locked read.
  The rule reaches the list's **tasks** too: every `TaskService` write (status, text, delete,
  retarget, contact link/unlink, intermediate-journal attach/detach) calls it on the task's list,
  as `ensure_tasks_writable()`,
  through `TaskService._hold_list_writable`, which reads the list with
  `TaskListRepository.find_by_id_for_share` (`FOR SHARE`) and keeps it for the unit of work. The
  share lock conflicts with the `FOR NO KEY UPDATE` an archive takes, but not with another task
  write's, so an archive and a task write serialise while task writes on one list do not. **Lock
  order is the task, then its list.** The reorders (`TaskService.reorder_task`,
  `reorder_list_tasks`, ITER21-001 Phase 25) lock the other way round — the list, then its open
  tasks — and are safe only because their list lock is this same `FOR SHARE`, which never waits on
  a task write's; an exclusive list lock there deadlocked against them. **Deleting a list**
  (`TaskListService.delete_task_list`, ITER21-001 Phase 29) is refused on an archived list like
  every other write, serialises with other deletes of the list (an advisory lock), and locks the
  same way round: the list `FOR SHARE`, then its tasks in id order
  (`TaskRepository.release_list_tasks`, which deletes every task without both journals and keeps
  the rest as journal-only tasks), and the list exclusively only at the end, with `NOWAIT` — a
  holder then may be waiting on one of its tasks, so the delete refuses with `TaskListBusyError`
  rather than risk a deadlock. It publishes `TaskDeleted` per deleted task, `TaskListMembershipChanged`
  `{task_list_id: [id, null]}` per kept one (with any recurrence it lost), `TaskUpdated` per task
  on another list that stopped recurring because its copy was on this one, then `TaskListDeleted`. A task write waits for the delete
  on its task and goes on if the delete kept it, as a journal-only task. A *task* delete refuses after its `DELETE … RETURNING
  task_list_id`, and raising rolls the unit of work back. Merges of journals and contacts still
  re-point an archived list's task links: they are the journal's and the contact's operations.
  **Creating a task on a list** (`TaskService.create_list_task`) is the one exception to that lock
  order: it has no task row yet, and its insert computes the bottom of the list, so it reads the
  list with `find_by_id_for_update` (`FOR NO KEY UPDATE`) **first** and calls `ensure_tasks_writable()`
  itself. Taking share first and update second would be a lock upgrade two concurrent creates
  deadlock on. A create **due in a journal** (ITER21-001 Phase 20) takes one lock before the list:
  the due journal `FOR KEY SHARE` (`JournalRepository.find_and_lock_by_ids_for_user`, owner-scoped),
  the order a retarget (journals → task → list) and a journal delete's detach (journal → tasks)
  take it in, so the three cannot close a cycle. A delete that holds the journal first makes the
  create wait and then answer the due journal not found; a create that holds it first is detached
  by the delete and becomes undated. Refusals come entity rules (a due date *and* a due journal is
  `TaskValidationError` on `due_date`) → list not found → due journal not found
  (`TaskAnchorJournalNotFoundError`, anchor `due`) → contact not found → archived → due date
  before today / due journal not in the future (`is_future_dated`, the journal-only rule). REST's
  `POST /api/task-lists/{list_id}/tasks` and MCP's `create_task` (with `task_list_id`;
  `app/mcp/domains/tasks/placement.py` decides which create its arguments describe and refuses a
  due date beside a due journal, naming `due_date`) both call it.
- **Read model**: `TaskReadModel` and the *lapsed* derivation — see
  *[Task read model and lapsed derivation](#task-read-model-and-lapsed-derivation)* below; the
  date rules a task on a list follows instead — due date, overdue, never lapsing — see
  *[List-task dates and overdue derivation](#list-task-dates-and-overdue-derivation)*; and the
  link-role grouping a journal's task list is built on, see
  *[A journal's tasks, by link role](#a-journals-tasks-by-link-role)*; the per-page count behind the
  journal list's indicator, see
  *[The journal list's tasks-due indicator](#the-journal-lists-tasks-due-indicator)*; and the
  forward-window rule the home dashboard's tasks section is built on, see
  *[The upcoming window](#the-upcoming-window)*.
- **Domain Services**: `TaskService`
  (`backend/app/core/tasks/services/task_service.py`), provided at request scope by `TaskProvider`.
  It is where the specification's *core invariants* are enforced, so REST and MCP both inherit them
  rather than each re-implementing them — see *[Task creation invariants](#task-creation-invariants)*
  below. The date semantics the future-dated invariant is judged against are **not** the tasks
  domain's: they live in `JournalDateResolver` (journal domain — see
  *[Journal date resolution (user-local)](#journal-date-resolution-user-local)*), which `TaskService`
  consumes rather than re-derives. Its mutation surface is `create_task`, `update_task` (the text, the
  status, or both, under **one** locking read and one write so a `PATCH` carrying both can never be
  half-applied), `set_status` (a thin delegation to `update_task`, kept as a named intent for the MCP
  tool) and `delete_task`
- **Repository contract**: **owner scoping is part of the port, not an implementation detail.** Every
  method takes the acting user's id and every statement filters on it, so a task belonging to
  somebody else is indistinguishable from one that never existed: `find_by_id` returns `None` and
  every other method raises `TaskNotFoundError`. The link tables carry no `user_id` of their own, so
  link operations reach the owner through the task they belong to — but the **writes** and the
  **reads** do that differently, and the difference is a lock rather than a filter. A link write
  runs a separate `SELECT … FOR KEY SHARE` on the task first, so a concurrent delete cannot turn the
  promised `TaskNotFoundError` into a raw foreign-key violation. A link **read** has no such window —
  it writes nothing — so it scopes itself inside its own statement with a `LEFT JOIN` from `tasks`:
  no rows means the task is absent or not the caller's, one row with a null id means it is theirs
  with no links. That distinction is the only thing the separate guard bought a read, and paying a
  round trip for it cost every task-returning response an extra statement, because the journal trail
  on a create, `PATCH` or retarget answer is one of these reads. The repository is responsible for
  persistence and task ownership only; every other invariant is the service layer's.
  **Contact links are written in batch.** `add_contacts(task_id, contact_ids, user_id)` takes the
  ownership guard once and inserts every link in one statement, returning the ids for which a row was
  actually created. The singular `add_contact` it replaced made the guard the expensive half — *N*
  contacts cost *2N* statements — and the batch is what `TaskService.create_task` and the
  single-contact link surface both use. `remove_contact` stays singular: nothing removes in bulk.
- **Domain Events**: `TaskCreated`, `TaskUpdated`, `TaskDueJournalRetargeted`, `TaskJournalLinked`,
  `TaskJournalUnlinked`, `TaskJournalLinksRepointed`, `TaskJournalLinksRemoved`,
  `TaskListMembershipChanged` and `TaskDeleted`
  (`backend/app/core/tasks/models/events.py`), published by `TaskService` — and, for the last of
  them, by `TaskJournalMergeService` — through
  `OutboxEventPublisher` **inside the same unit of work as the write**, so an event can never exist
  for a write that rolled back and a rejected write publishes nothing — the activity-history
  specification's *integrity by construction*. Each carries `source` (`Provenance`) and `changed_by`,
  threaded from the caller: `Provenance.UI` from the REST controller, `Provenance.MCP` from the MCP
  tools, defaulting to `SYSTEM` so a caller that says nothing is never mistaken for a user. The
  aggregate id is the **task id**.
  `TaskDeleted` is deliberately a marker — task id, owner and provenance, no text or anchors —
  because `delete_task` reads nothing before deleting and enriching the payload would have bought
  exactly that read; it carries `user_id` because once the row is hard-deleted there is nothing else
  left to scope its history by. The payloads are plain dictionaries rather than models in
  `core_shared/models/outbox_events.py`: that dispatch map is for **inbound integration-sync**
  payloads, and no core domain event appears in it.
  **A task's text, status, flag, icon, due date and contact changes share one event** — `TaskUpdated`,
  carrying `changed_fields` in the `{field: (old, new)}` shape `JournalUpdated` and `ContactUpdated`
  use — rather than one type per field, because a single `PATCH` may move several of them and that
  is one write in one unit of work (the flag as `flagged: (bool, bool)`, the icon as
  `icon: (key | None, key | None)`, a list task's due date as `due_date: (iso_day | None, iso_day | None)`, the field names being the history labels the web app words); `HistoryService._rows_from_changed_fields` fans the dict out into
  one `field_history` row per field, so a reader still gets a distinct line each.
  **Contact membership is a field of the task, so it uses that same vocabulary.** Linking a contact
  publishes `changed_fields = {"contact:{id}": (None, id)}` and unlinking publishes the pair the
  other way round; a create announces the people it linked as `contact_ids` on `TaskCreated`, and
  the flag and icon it set as `flagged` and `icon` (no default on either, so a create cannot omit
  them). `TaskCreated` also carries `recurrence` and `recurrence_of_task_id`, required for the same
  reason. The
  direction is positional and nothing else carries it, because `_rows_from_changed_fields` reads
  `change[0]` as the old value and never looks at the key. The key names the **contact**, following
  the collection prefixes `journal_write_service` uses for nested rows (`plan:doc`,
  `abseil:pitch`), because history rows are written `ON CONFLICT (event_id, entity_type, entity_id,
  field_name) DO NOTHING` and a shared `contacts` field would let one person be discarded as a
  redelivery of another. `contact_field_name()` in the events module owns that format so the
  service and the projection cannot disagree about it.
  **Contact links get no event type of their own, and journal links do** — an asymmetry that is
  deliberate rather than an oversight. A journal link has structure to carry: `TaskJournalLinked`
  has an `origin`, because two different writes cause the same fact, and it is half of the ordered
  pair a retarget publishes. A contact link has neither. The specification calls it *"a plain
  reference"* carrying no relationship type, role or attendance status, and it has exactly one
  cause — somebody asking for it — since a create announces its own contacts and a contact delete
  cascades without anyone acting on the task. There is nothing a dedicated type would carry that a
  `changed_fields` entry does not.
  **List membership is one event, `TaskListMembershipChanged`**, for joining a list, moving between
  lists and leaving one: its `changed_fields` carries `task_list_id` as `(old, new)` (`None` on the
  absent side), plus `recurrence` as `(old, None)` when leaving cleared one, and it is projected by
  `TaskUpdated`'s handler. The aggregate is the task, though the
  type name begins `TaskList`. `TaskService.move_to_list` publishes it, and
  `TaskService.remove_from_list` (Phase 27) publishes it with `None` as the new list; a move to the
  task's own list, or a removal of a task on no list, is a no-op and publishes nothing. Position is never carried. **Lock order for a move**: both lists
  in ascending id — the task's own list `FOR SHARE`, the target `FOR NO KEY UPDATE` (the bottom is
  computed under it) — chosen from a plain read of the task; then a plain re-read, refusing with
  `TASK_LIST_CHANGED` before waiting for the task if it already moved (nothing can put it on the
  held target, so a task still on its list is held only by writers waiting for a list the move
  holds shared); then the task row (`FOR NO KEY UPDATE`), checked again. Lists
  before the task, as a reorder takes them: a move holding its task while waiting for its target
  could close a cycle with a crossing move and a reorder of either list. Because a task can change lists, the link writes (`link_contact`, `unlink_contact`,
  `attach_intermediate_journal`, `detach_intermediate_journal`) read their task `FOR SHARE` before
  trusting `task_list_id`, so they wait for an in-flight move; attach and detach lock their journal
  `FOR KEY SHARE` first, in a journal merge's journal-then-task order. **Lock order for a
  removal**: its list `FOR SHARE`, chosen from a plain read, then the task row, re-checked
  (`TASK_LIST_CHANGED` if it left the list meanwhile); the anchors are judged on that locked row,
  and only a task holding both may leave (`TASK_LIST_REMOVAL_NEEDS_JOURNALS`, 409). A removal places
  nothing, so it never takes its list exclusively, and since it never holds a task while waiting for
  a list it cannot close a cycle with a move and a journal delete (`TestARemovalAMoveAndAJournalDelete`
  deadlocks under a task-first order) — unless the journal deleted is one the removed task's list is
  associated with (as for a move, a reorder or a list delete), when the delete's list update comes after its task locks (see *The journal delete guard* below,
  ITER21-005 Phase 2a). Lapse is derived, so the surfaces answer with the read model.
  **A write that retains a due journal publishes two events, and is the only kind that publishes
  more than one.** A journal-only task's retarget — by `retarget_due_journal` or by `update_task`
  naming its new due journal — publishes `TaskDueJournalRetargeted`, carrying the due-journal pair
  and the reopen (only when it actually moved the status, since it always lands the task *not
  done*), plus a `TaskUpdated` only for a text, flag or icon change in the same call. A **list
  task's** due-journal change — set, changed, cleared, or replaced by a due date, by either
  method — is a plain edit: one `TaskUpdated` carrying the `due_journal_id` pair and, when one date
  replaced the other, the `due_date` pair; its status is never touched. Either way the **automatic
  intermediate link** retained — the journal left — is a `TaskJournalLinked` of its own, the same
  type a manual attach publishes, with `origin=RETARGET` for every automatic retain. The order is **the link first, then the anchor move**,
  which holds by construction because each event is published directly behind the write it
  announces rather than beside the other's publish call.
  **Both link events are published only when a row actually moved.** `add_intermediate_journal` is
  idempotent and a retarget only ever adds a link — never removes one — so a task returning to a
  journal it has already left finds it still attached and announces nothing; likewise a repeat
  attach, a detach of a link that is not there, and every refusal. (Links are removable, by
  `detach_intermediate_journal`, by a merge collapsing redundant ones, and by a journal delete;
  the first publishes `TaskJournalUnlinked`, the second is part of the merge's own
  `TaskJournalLinksRepointed`, and the delete announces a list task's lost link in
  `TaskJournalLinksRemoved` — only a journal-only task's cascading link still publishes nothing.)
  **`TaskJournalLinked` carries an `origin`** (`manual` or `retarget`) because two writes produce
  the same fact. That is deliberately *not* the same question as provenance: `source` records who
  acted, and a retarget is something the **user** did, so a link derived from one performed in the
  browser is `ui` — the same actor as the retarget event beside it — rather than `system`, which is
  reserved for writes no person triggered. `TaskJournalUnlinked` carries no `origin`: a user asking for the
  link to go is its only cause, since the merge that also removes links announces itself as
  `TaskJournalLinksRepointed` instead, and a key with a single possible value would advertise a case
  that does not exist.
  **A journal merge publishes `TaskJournalLinksRepointed`, one per task it moved.** A merge is never
  blocked by a task, so before the absorbed journal is deleted every link a task holds on it moves
  onto the survivor — both anchors included. That makes a merge the **one legitimate exception** to
  *"the creating journal is set once and never changes"*, which is exactly the kind of exception a
  history exists to record. The payload is `changed_fields`, so the projection reuses
  `_project_task_updated`: the anchors carry `(absorbed, survivor)` pairs under
  `creating_journal_id` / `due_journal_id`, and each intermediate link is a `journal:{id}` row in
  the direction it moved — the same key a manual attach and detach land under, so a journal a merge
  took away and one a person detached read as the same kind of line. The facts are **net effect**
  rather than statement-by-statement: a link that moved is a departure plus an arrival, while one
  collapsed as a duplicate, or moved and then dropped as redundant with an anchor, is the departure
  alone, because neither *gained* the task a link on the survivor. The two leave the task in
  different states — a collapse keeps the survivor's link the task already had, a drop leaves none —
  and produce one summary because history records the change, which is the same for both, rather
  than the state, which differs only by where each task started.
  **It is deliberately not `TaskDueJournalRetargeted`**: a merge forces no status, can move the
  creating anchor, and can delete links, so reusing that type would tell a user they deferred a task
  they never touched. Rows written *before* a merge that name the absorbed journal are left exactly
  as they are — rewriting them to name the survivor would be editing the record of what happened.
  **The journal domain does not construct task events.** `JournalMergeService` holds
  `TaskJournalMergeService` (`backend/app/core/tasks/services/task_journal_merge_service.py`) rather
  than `TaskAnchorRepository`: the repository reports what it moved per task, and the tasks domain
  turns that into events. `TaskAnchorRepository.repoint_journal_links` therefore returns
  `list[TaskJournalRepointing]` instead of `None`, since two of its four statements are deletes and
  the anchor roles are overwritten by the re-point itself, so no caller can reconstruct the answer
  afterwards. **Every fact in a summary comes from a statement's `RETURNING`, never from the read
  that chose the tasks**: the merge's locks hold the two *journals*, so a task can be deleted or its
  link detached in between, and a task the statements passed over is not reported at all. Trusting
  that snapshot would write a change into the history of a task that no longer exists — or fail the
  merge on a task, which the specification says can never happen. Provenance is threaded through `merge_journals` from all three merge surfaces — the
  REST merge endpoint (`ui`), the `merge_journals` MCP tool (`mcp`) and the review-queue auto-merge
  endpoint (`ui`, because *auto* describes how the pairs were chosen, not who chose to merge them).
  The re-point is **step 0** of the merge for a locking reason, which also means these events precede
  the merge's own `JournalUpdated` and `JournalDeleted` in the outbox.
  **Every write path publishes at least one event, and only a retarget publishes two.** That rule is
  pinned by `tests/integration/tasks/test_task_event_completeness_integration.py`, which runs each
  path against a real outbox and compares the facts it published. The inventory is anchored to the
  **repository ports** rather than to `TaskService`'s method list, so a write performed on a task
  from another domain cannot escape it — and that is not hypothetical: the merge re-point sat in
  that file as a **named exclusion** for several phases, asserted positively rather than left
  implicit, until the phase that gave it an event. The exclusion list is now empty, and a test
  asserts that it stays empty.
  **The history projection reads every task event.** `HistoryProjectionConsumer` subscribes to all
  six types, and `HistoryService` maps each to `field_history`
  rows under `entity_type='task'`, keyed on the **task id** — an integer, so task history shares the
  table's `entity_id` column with no migration, unlike routes and gear whose UUID ids are why those
  are filed under their journal. A create writes a `__created__` marker carrying the task's text and
  a delete writes a `__deleted__` marker, the journal convention rather than the contact one, because
  a task is a top-level aggregate rather than a family of sub-entity rows. A `TaskUpdated` needs no
  special handling at all: the shared `changed_fields` fan-out gives one row per field, which is a
  reword, a status move and a person each reading as their own line.
  **The create also fans out `contact_ids` itself**, one marker row per person under the same
  `contact:{id}` key a later link publishes. That list is not an `(old, new)` pair, so the generic
  helper cannot do it — and without it a task created with somebody would show none of them while a
  later unlink showed a removal with no matching addition. Row `created_at` comes from
  `event.occurred_at`, so history records when the change happened rather than when the consumer got
  to it, and writes are idempotent on `(event_id, entity_type, entity_id, field_name)`, so stream
  redelivery is safe.
  **The retarget shares `TaskUpdated`'s handler rather than having one of its own.** Its payload is
  the same `changed_fields` shape, chosen for exactly that reason: the pair projects as a
  `due_journal_id` row naming both journals, plus a `status` row on the deferrals that reopened the
  task. A second handler would be two places for "how a task field change becomes a row" to disagree.
  **The two link events project a `journal:{id}` row**, `(None, id)` for a link and the reverse for
  an unlink — the same shape `contact:{id}` keys and `JournalTagAssigned` produce, and the key names
  the journal for the same dedup reason contact keys name the contact. `journal_field_name()` in the
  events module owns that format. **`origin` is deliberately not projected**: `field_history` has no
  column for it, so it could only live in the field name, and a link and the unlink that later
  removes it must share a name to read as a pair — an unlink has no origin to spell. What history
  carries instead is the *role*: `due_journal_id` is the anchor, `journal:{id}` is an intermediate
  link.
  **Nothing a task write announces goes unread.** The subscription list and `HistoryService._HANDLERS`
  are asserted against each other in both directions and against the event classes in the events
  module, so a type published without a handler — or a handler without a subscription — fails the
  suite rather than silently losing a line from somebody's history. The one task write that publishes
  nothing at all is the named merge exclusion above.
  **No other consumer group subscribes to a task event**: `InboundEventConsumer`'s
  patterns are all prefixes of other domains, and `SummaryConsumer` is contact-scoped. For
  `SearchIndexerConsumer` this is **permanent** — the specification's *Tasks and search* requires that
  tasks never be indexed and that the indexer ignore their events rather than fail on them, and it
  holds twice over: no task type is in its pattern list, and `SearchIndexer.process_event` branches on
  `Contact`/`Journal` and skips everything else. `StreamConsumer` acknowledges an unmatched event
  immediately, so a task event is discarded rather than left pending, and nothing dead-letters. Both
  halves are pinned by tests, because a guarantee that holds by construction is one a pattern-list
  change can quietly remove.
  **Task lists publish their own events, from their own module.** `TaskListService`
  (`backend/app/core/tasks/services/task_list_service.py`) creates a list and publishes
  `TaskListCreated` (`backend/app/core/tasks/models/task_list_events.py`) in the same unit of work,
  with `source`/`changed_by` threaded the way task writes thread them; `TaskListReadService` reads
  and publishes nothing. A list is its **own aggregate** — the event's aggregate id is the list id —
  so its events are kept out of `events.py`, whose classes the task event inventory requires to be
  projected as *task* history. The payload is the list as persisted (`task_list_id`, `user_id`,
  `name`, `icon`) plus provenance; position is left out because reordering announces nothing.
  Renaming, changing the icon, archiving and unarchiving all publish `TaskListUpdated`, whose
  `changed_fields` is `{field: (old, new)}`: archive state travels as `archived_at`, an ISO instant
  or `null` (`(null, ts)` archives, `(ts, null)` unarchives). The journal association travels as
  `associated_journal_id`, an integer journal id or `null`; a journal delete publishes
  `(deleted, null)` for each list it leaves unassociated (ITER21-005 Phase 2a) and a journal merge
  `(absorbed, survivor)` for each list it moves (Phase 2c). The user associates, changes and removes
  it through the field update (Phase 3): `(null, id)`, `(id, other)`, `(id, null)`.
  **Associating takes the journal before the list**: `TaskListService.update_task_list` holds the
  journal it joins `FOR KEY SHARE` (`JournalRepository.find_and_lock_by_ids_for_user`, owner-scoped,
  so somebody else's journal is never locked) and only then the list `FOR NO KEY UPDATE` — the
  order a journal delete or merge takes, which holds the journal `FOR UPDATE` before any list, so
  the two queue at the journal (`test_task_list_association_lock_order_integration.py`). The
  journal being left is not locked: a delete or merge of it waits on the list row, then re-checks
  `associated_journal_id` and skips the list. The refusals keep their own order — a list that is not
  the user's (`TaskListNotFoundError`), an archived one (`TaskListArchivedError`), then an absent or
  foreign journal (`TaskListJournalNotFoundError`, one message for both). Any of the owner's
  journals may be associated, past, future or cancelled. Archive and unarchive are idempotent —
  a list already in the asked-for state is answered unchanged and nothing is published.
  **A list's history is projected from these events** (ITER21-001 Phase 7): the
  `history-projection` group subscribes to `TASK_LIST_EVENT_TYPES` and `HistoryService` files the
  rows under `entity_type='task_list'`, keyed on the list id — never `task`, since a list id can
  equal a task id. The vocabulary is `__created__` (carrying the name; the icon is not itemised),
  then one row per `changed_fields` key: `name` (renamed), `icon` (set, changed, or cleared as
  `[old, null]`), `archived_at` (`[null, ts]` archived, `[ts, null]` unarchived) and
  `associated_journal_id` (the journal id, `null` when unassociated). Rows carry
  their owner in `field_history.user_id`, as task rows do, because lists are hard-deleted too.
  The startup `TaskHistoryBackfill` re-projects the list types as well, so lists created before
  the subscription landed recover their history from the retained outbox. Wording these rows for
  people is the web app's job (ITER21-002 Phase 17); no other consumer reads a list event yet,
  pinned by `tests/unit/infrastructure/events/test_task_list_event_subscriptions.py`.
  **A task's history is readable, and the deleted case is what shapes the read.** `TaskHistoryService`
  mirrors `JournalHistoryService` — a paginated read through the registered `"task"` aggregation
  strategy, served by `GET /api/tasks/{id}/history` and the `get_task_history` MCP tool — with one
  addition. Every other history read authorises by loading the aggregate and comparing `user_id`,
  which a **hard-deleted** task has nothing to satisfy: the `__deleted__` marker would be written to
  a surface nobody could be authorised to read. Ownership therefore rides on the rows
  (`field_history.user_id`, stamped from the event payload) and **the rows answer first**, with the
  live `tasks` row only as a fallback for the window before the projection catches up — which is why
  a task created moments ago answers an empty history rather than a 404. The check lives in the
  service rather than in its two callers, so the endpoint and the tool cannot disagree about whose
  history it is. The `"task"` predicate does not join to `tasks` for the same reason the fallback is
  second: that join would empty a deleted task's feed. Events the projection group acknowledged
  before its patterns matched them are recovered by `TaskHistoryBackfill` at application start,
  through the same `HistoryService` the consumer uses rather than a second mapping in SQL.

#### Photos Domain
- **Entities**: Photo, ImmichPerson, PersonMatch
- **Value Objects**: ConfidenceScore, MatchMethod
- **Domain Services**: PersonMatchingService, PhotoAssociationService
- **Ports**: PhotoRepository, ImmichService, PersonMatchRepository
- **Business Rules**:
  - Person matching algorithms
  - Confidence scoring logic
  - Photo & album association rules

#### Sync Domain (Cross-Domain Operations)
- **Purpose**: Handle operations that span multiple domains
- **Components**: TransactionCoordinator, EventBus, CrossDomainUseCases
- **Responsibilities**:
  - Coordinate multi-domain transactions
  - Publish and handle domain events
  - Manage eventual consistency
  - Handle complex workflows (e.g., Google sync that affects both contacts and calendar)

### 4. Adapter Layer (Driven Adapters)

#### Adapter Structure
Each domain has its own adapters that implement external infrastructure needs:
```
domain/adapters/
├── sql/              # Database adapters
├── http/             # External API adapters
├── events/           # Event publishing adapters
└── cache/            # Caching adapters (optional)
```

#### Contacts Domain Adapters
- **SqlContactRepository**: Implements ContactRepository port
  - SQLAlchemy Core with explicit SQL queries for type safety
  - Handles complex joins for contact methods, notes, and tags
  - Connection pooling and transaction management
  - Query optimization with proper indexing
  - OpenTelemetry instrumentation for database spans
- **SqlTagRepository**: Implements TagRepository port
  - Hierarchical tag management with parent-child relationships
  - Tag uniqueness enforcement and validation
  - Efficient queries for tag trees and contact associations
- **SqlContactHistoryRepository**: Implements ContactHistoryRepository port
  - Change tracking for all contact-related entities
  - Audit trail with field-level change detection
  - Integration with domain events for automatic history recording

- **OutboxEventPublisher**: Implements ContactEventPublisher port
  - Transactional outbox pattern for reliable event publishing
  - Event serialization to PostgreSQL outbox table
  - Integration with contact history for audit trails
- **SearchIndexer**: Handles MeiliSearch indexing
  - Event-driven indexing via outbox pattern
  - Background processing every 10 seconds
  - Search index management and optimization
  - Target <50ms search response times

#### Calendar Domain Adapters
- **SqlEventRepository**: Implements EventRepository port
  - Drizzle ORM with optimized queries for time-based data
  - Recurring event handling with proper indexing
  - Time zone management and conversion
  - OpenTelemetry spans for complex queries

- **EventEventPublisher**: Implements EventEventPublisher port
  - Calendar event publishing with structured metadata
  - Cross-domain integration events

#### Journal Domain Adapters
- **SqlJournalRepository**: Implements JournalRepository port
  - Journal entry persistence
  - Full-text search capabilities
  - Tag management
- **JournalEventPublisher**: Implements JournalEventPublisher port
  - Journal event publishing
  - Mood tracking events

#### Photos Domain Adapters
- **SqlPhotoRepository**: Implements PhotoRepository port
  - Association management
- **SqlPersonMatchRepository**: Implements PersonMatchRepository port
  - Person match storage against immich's api
  - Confidence score tracking


#### Cross-Domain Adapters (Sync Domain)
- **TransactionCoordinator**: Manages distributed transactions
  - PostgreSQL transaction coordination
  - Rollback strategies
  - Consistency guarantees
- **EventBus**: Handles domain event distribution
  - In-memory event bus (simple implementation)
  - Event ordering and delivery guarantees
  - Error handling and retry logic

## Implementation Patterns

### Domain Layer Guidelines (Ports & Adapters)

- **Domain Entities**: Pure Python classes with business logic, no framework dependencies
- **Domain Components**: Business logic that doesn't belong to a single entity
- **Adapters**: Classes supply the domains infrastructure needs such as sql repositories
- **Value Objects**: Immutable objects representing domain concepts
- **Domain Events**: Pure Python classes representing business events
- **Domain Enums**: Python enums for fixed domain values with type safety
### Ownership

Every owned aggregate ([schema](database-design.md#ownership)) follows one contract, whatever the
domain:

- **Aggregate methods are scoped in the port.** A repository method that reads, lists, counts,
  updates or deletes the aggregate takes the acting user's id and filters on it in SQL — never
  fetch-then-compare.
- **Another user's entity is a missing one:** `None`, absent from a list, not counted, or the
  domain's *NotFound* error. Surfaces answer 404
  ([API Design](api-design.md#another-users-entity-is-a-404)).
- **Child rows are reached through the parent.** Methods keyed by a parent id (a contact's
  methods, addresses, notes, important dates and tag assignments; a journal's tags; a task's
  links; link-store reads by internal id) stay unscoped. The service proves the parent is the
  user's first.
- **Links stay within one owner.** A relationship's two contacts, a merge's survivor and source, a
  task's contacts, a journal's people, and a tag or date type assigned to a contact: the second
  entity is checked under the same owner, and a foreign one is not found with nothing written.
- **Services take `user_id` keyword-only.** REST passes the session user, MCP the authenticated
  user, a consumer the event's `user_id`. A create is the exception, because the new entity
  carries its owner.
- **Events carry the owner.** A payload that identifies an owned aggregate carries `user_id`. A
  consumer that needs it and gets none fails the event permanently rather than guessing, and
  workers push only to the owner's accounts
  ([Integration Architecture](integration-architecture.md#contact-sync-events-name-the-owner)).

`ContactRepository` methods without a `user_id` parameter, and what makes each safe:

| Method | Why |
|---|---|
| `save` | The update is scoped by the entity's own `user_id`, which callers load under the acting user; naming another owner raises `ContactNotFoundError`. |
| `lock`, `lock_and_get_updated_at` | Keyed by id and run before the service's check (lock ordering). A foreign id briefly takes the row lock, then answers 404 with nothing written. |
| `touch` | A write keyed by id, so it runs only after the service's scoped read has proved the contact is the user's. |
| `get_external_references` | A child read keyed by contact id; `ContactService` proves ownership first. |
| `find_owner_id` | For consumers with no acting user (the summary consumer): it resolves the owner, then reads as that owner. |

### Application Layer Guidelines

- **Use Cases**: Orchestrate domain operations, no business logic
- **Application Services**: Coordinate between domain and infrastructure
- **Command/Query Objects**: Simple data structures for input/output
- **Dependency Injection**: Inject ports (interfaces), not concrete implementations
- **Transaction Management**: Handle database transactions at this layer

### Infrastructure Layer Guidelines (Adapters)

- **Repository Adapters**: Implement domain-defined repository ports
- **API Adapters**: Implement external service ports (Google, Immich)
- **Database Adapters**: Use SQLAlchemy Core, implement repository interfaces
- **Framework Integration**: Pydantic models for FastAPI, not domain
- **Dependency Direction**: Infrastructure depends on domain ports, never reverse
- **Error Translation**: Convert infrastructure errors to domain exceptions

### Domain Enum Patterns

#### Enum Definition Guidelines

- **String Values**: Use string values for database compatibility
- **Descriptive Names**: Use clear, descriptive enum member names
- **String Conversion**: Implement `__str__()` method to return enum value
- **Domain Location**: Define enums in the same module as related entities

#### Example Enum Implementation

```python
from enum import Enum

class MethodType(Enum):
    """Enumeration for contact method types."""

    EMAIL = "email"
    PHONE = "phone"

    def __str__(self) -> str:
        """Return the string value of the enum."""
        return self.value
```

#### Repository Conversion Patterns

- **Writing to Database**: Convert enum to string using `.value` property
- **Reading from Database**: Convert string to enum using `EnumType(string_value)`
- **Error Handling**: Handle invalid enum values gracefully

#### Entity Validation Patterns

```python
def __post_init__(self) -> None:
    """Validate entity with enum."""
    if not isinstance(self.method_type, MethodType):
        raise ValueError(f"Invalid method type: {self.method_type}")

    # Type-safe business logic
    if self.method_type == MethodType.EMAIL:
        Email(self.value)  # Validate email format
    elif self.method_type == MethodType.PHONE:
        PhoneNumber(self.value)  # Validate phone format
```

### Validation Strategy (Layered)

- **Domain Layer**: Business rule validation in entities/domain services
- **Application Layer**: Use case validation and authorization
- **Infrastructure Layer**: Pydantic models for API input/output validation
- **Database Layer**: Database constraints as final safety net

### Integration Architecture

This system uses an **Isolated Worker Architecture** to manage integrations with external services. This pattern isolates each integration's dependencies and process space, preventing them from impacting the core application.

All integration logic, patterns, and implementation details are defined in the dedicated **[Integration Architecture document](./integration-architecture.md)**. This core domain remains decoupled from the specifics of any external service.

### Application Service Guidelines

- Keep application services focused on orchestration
- Validate input using Pydantic models
- Implement business rule validation
- Use database transactions for consistency
- Add comprehensive logging for operations
- Handle errors gracefully with meaningful messages
- Keep services stateless and testable

### Read-modify-write: change what you name, under the lock

A write that builds on a read of the row it writes - every update of an
aggregate - reads **under the aggregate's row lock**, inside the write's unit
of work. Reading first and writing later, even within one request, leaves a
window in which somebody else's committed change is overwritten with the value
the first read saw: a lost update, with no error anywhere.

The services make the safe shape the only one available:

| Need | Use |
|---|---|
| Replace the whole resource with what the caller sent (REST `PUT`) | `update_contact` / `update_journal` |
| Change some fields (MCP updates, REST `PATCH`) | `patch_contact(ContactPatch)` / `patch_journal(JournalPatch)` |
| Derive the new state from the stored one (integration sync) | `modify_contact(mutate)` / `modify_journal(mutate)` |

All three are one write path: `modify_*` locks the aggregate (through the
guard, below), reads it, hands a copy to `mutate`, and saves what `mutate`
returns. A patch is just a mutation that applies the fields it names
(`app/shared/patch.py`): `UNSET` leaves a field alone and `None` clears it, so a
field the caller did not name can never be written with a value from an older
read. A contact mutation may return `None` to write nothing — the decision to
skip is then made against the locked read too.

**Never build a whole entity from a read of your own and hand it to an
`update_*` method** to change part of it — name the change in a patch instead.
Two bugs of exactly that shape motivated this: MCP `update_contact` reverted
concurrent edits and cleared the photo and favourite flag it had no parameter
for (#1557), and the inline field edit cleared a contact's company and job
title.

**Every aggregate write starts with the guard** —
`guard_aggregate_write` (`app/shared/preconditions.py`), via
`ContactService._guard_write` or `guard_journal_write` — which takes the row
lock whether or not the caller sent a precondition, refuses a missing row, and
then checks the precondition if there is one. Child-row writes take it too,
before touching the child, so every writer takes the parent lock first and
none can deadlock against another. The lock mode is the aggregate's: contacts
`FOR UPDATE`, journals `FOR NO KEY UPDATE` so a journal edit never waits on a
task link's `FOR KEY SHARE`. A transaction must never take the guard and then
`FOR UPDATE` on the same row. See
[API Design → Conditional Writes](api-design.md#conditional-writes-etag--if-match).

### Error Handling Guidelines

- Create custom exception classes for domain errors
- Use meaningful error messages for debugging
- Include context information in error messages
- Log errors with appropriate severity levels
- Handle exceptions at appropriate boundaries
- Return user-friendly error responses from APIs
- Use standard HTTP status codes for API errors

### Logging Guidelines

- Use Python standard library logging
- Include structured logging with context
- Log at appropriate levels (DEBUG, INFO, WARNING, ERROR)
- Include correlation IDs for request tracing
- Log business operations for audit trails
- Avoid logging sensitive information
- Use consistent log message formats

### Journal Review Stores (two distinct concepts)

The journal domain has **two separate review stores** that must not be conflated:

- **Merge review queue** (`journal_review_items` + `ReviewItemService`): pairwise *merge candidates* —
  suggestions that two journals may be duplicates, awaiting user resolve/dismiss/auto-merge.
- **Outdoor-activity review dismissals** (`outdoor_activity_dismissals` +
  `OutdoorActivityDismissalService`): whole-entry, journal-scoped dismissals for the Incomplete
  Outdoor Activities Review (ITER16-002). A dismissal excludes an outdoor activity journal from the
  incomplete list regardless of which rules it matches; it is reversible and records `provenance`
  (UI/MCP) per the activity-history convention. The dismissal service owns its commit via
  `@transactional`, following the standard service-layer transaction pattern. This store is
  deliberately **not** the merge queue — dismissing an incomplete-review entry has nothing to do with
  merge candidates.

### Journal date resolution (user-local)

**How a date range is stored.** `journals.event_date_range_start/end` hold the UTC **instant of local
midnight**, and the end is the last day *inclusive* — so 5 September in Sydney is `2026-09-04T14:00Z`, and
a single-day event has `start == end`. The zone that instant is anchored in is
`journal_calendar_info.timezone`, and a row that records none is read as **UTC** — that is what
`event_date_in_timezone` (`core_shared/models/journals/calendar_info.py`) and `google_event_times` (the
Google worker's `event_transformer.py`) do, and what the agenda query's
`AT TIME ZONE COALESCE(tz.name, 'UTC')` does. Neither function can see user settings; the user's
configured zone is substituted by a **caller**, and only in one place — the Google outbound push, for an
all-day row with no zone (`_process_journal_upsert_event` in `worker.py`). Taking `.date()` of the instant
in UTC where a zone *is* recorded is a day early for any zone ahead of UTC, which is what LOCAL-137
reported.

Everything that writes a range follows this: `JournalCreateForm` and `InlineEditDateRange` both send
`zonedMidnight(day, timezone).toISOString()` (`frontend/src/lib/date-utils.ts`), and since #1385 the
inbound Google sync stores an imported all-day event at local midnight in the user's zone and records that
zone. Migration **0109** moved the all-day rows imported *before* that — which sat at UTC midnight with no
zone, and pushed back to Google a day early for a user west of UTC — onto the same convention.

**Which zone a write anchors on** is `journalTimezone` (`frontend/src/lib/api/settings.ts`), and it is
the journal's **own recorded zone** whenever it has one:

> `journal_calendar_info.timezone` → the user's **configured** zone → the browser's.

The event's zone comes first because it is the zone every reader on the other side interprets the bounds
through — the four listed above. Bounds anchored in a zone the row does not record are read as the wrong
calendar day by all of them, and re-declaring the row's zone to match the anchor would be worse for an
imported timed event: its `start_time`/`end_time` are local to that zone, so changing it moves the event
in absolute time and pushes that move back to Google. A journal that records nothing falls to the user's
configured zone, and a newly created event records *that* zone (`EventTypeEditor` seeds it from
`useUserTimezone`), so anything created here has the two agreeing by construction.

The browser's zone is the last resort only, because it changes when the user travels. And the editor
reads *and* writes through whichever zone won: `zonedCalendarDay` resolves a stored instant to the day it
falls on there, the picker opens and displays that day, and `zonedMidnight` anchors the save back on the
same zone. The two are inverses, so a range nobody touched is written back as the instant it arrived as —
the property that failed when the anchor was the browser's, moving a New York event a day for a user
reading it from Sydney (#1401).

**A zone that is not the user's own is shown, not implied.** A Sydney user looking at a New York event
sees *its* 15 January, which is not theirs, so `InlineEditDateRange` names the zone beside the date — in
view mode, while editing, and in the control's accessible name. When the two coincide there is nothing to
disclose and nothing is drawn.

That precedence is also why `GET /api/user-settings` answers `timezone: null` rather than the `UTC`
default when a user has never configured one: the frontend needs to tell "chose UTC" from "told us
nothing", and only the second may fall back to the browser. The column holds the same distinction:
`user_settings.timezone` is nullable (NULL = not chosen) since `0138`, because a row can exist only to
hold the user's `default_country` (#1820), and `PATCH /api/user-settings` writes only the fields it is
sent. `UserSettingsRepository.get_timezone(user_id)`
still applies the default everywhere the backend resolves a zone for itself, and it is the **only**
timezone lookup: there is no "the" timezone. Background consumers with no request user resolve the owner
of what they process and read that user's zone — the inbound consumer's title-similarity assessor from
the event's owner (`journal_data.user_id` / `payload.user_id`; an event naming none gets no detector), the
summary consumer from `ContactRepository.find_owner_id` (a contact with no owner is skipped).

What this deliberately does **not** move: the journal **list** still groups and labels in the browser's
zone — the `groupJournalsByDay` divergence described below, whose follow-up is ITER18-004 Phase 3.

Clock times are a separate matter: `journal_calendar_info.start_time/end_time` are local to whatever zone
the row records, so they must never be re-anchored in a zone the row does not state. With no zone, the
stored instants are the truth.

A journal's **date** is the local date of its `event_date_range.start` in the acting user's **configured**
timezone, and it is the date the tasks model judges its future-dated invariant against. It is *intended*
to be the date the journal list groups it under; that equality does not hold unconditionally today, and
the gap is described below. A multi-day journal is dated by the day it *starts*: a trip that began
yesterday and runs until tomorrow is **past**, however much of it is still ahead. "Today" is likewise the
user's local date, resolved through `UserSettingsRepository.get_timezone` + `resolve_timezone`,
**never** UTC-today.

The same holds for **any** feature that computes "today", day boundaries or rolling date windows —
dashboards, summaries, date-window queries: anchor them in the user's configured zone, which
`resolve_timezone` (`backend/app/core/settings/timezone_utils.py`) turns into a `ZoneInfo`, falling back
to UTC when it is unset or invalid. `OutdoorDashboardService` takes the zone from
`JournalDateResolver.timezone_for`; `DailySummaryInputAssembler.assemble` is passed the zone name and
calls `resolve_timezone` itself. A UTC "today" lags an Australian user's local day by up to 11 hours.

`backend/app/core/journal/services/journal_date_resolver.py` holds this in two layers:

- **Pure functions** taking a `ZoneInfo` — `local_date`, `journal_date`, `today_in`, `is_future_dated`
  (strictly after today: a journal starting later the same local day is not future-dated) and
  `local_day_window` (a local day as an instant range, for windowed journal queries).
- **`JournalDateResolver`**, a read-only async wrapper that supplies the timezone from
  `UserSettingsRepository`. A caller resolving many journals should take `timezone_for` **once** and use
  the pure functions, rather than paying a settings read per journal.

Series merge pairs journals by this date: a source and a destination member that start on the same local
day in the user's configured zone are a merge candidate (`plan_series_merge`,
`backend/app/core/journal/models/series_merge.py`, which takes the zone once from `timezone_for`). See
*Merging series* in the [Journal System Specification](../journal-system-specification.md#merging-series).

**The journal list does not currently use this timezone.** `groupJournalsByDay`
(`frontend/src/lib/journal-grouping.ts`) buckets journals with `format(parseISO(start), 'yyyy-MM-dd')`,
which renders in the **browser's** timezone. The two agree whenever the browser matches the configured
timezone, and disagree when the user is travelling or has configured a different one — so a journal can be
listed under one day while a server-side rule judges it by another. The configured timezone is the correct
anchor for server-side rules (it is the one the specifications are written in, and the server cannot see
the browser's); aligning the list is a frontend change, recorded as a follow-up in ITER18-001 Phase 3.

`now` is injectable throughout so day boundaries are testable either side of local midnight. Services
that expose an `anchor: date | None` parameter (the outdoor dashboard, and the home dashboard to come)
keep that signature and obtain the anchor from `JournalDateResolver.today`.

Day boundaries are built from the **date** with `datetime.combine(day, time.min/max, tz)`, not by zeroing
the components of some instant that falls inside the day. `ZoneInfo` resolves each end's offset from its
own local wall time either way — so a day whose clocks change is the 23 or 25 hours it really is — but
building from the date keeps the result independent of which instant you started from, `fold` included.

It lives in the journal domain, not settings or tasks: `app/core/settings` must stay a leaf that any
domain can import, and the home dashboard's agenda reads journals rather than tasks.
`OutdoorDashboardService` has been migrated onto it — `local_window` for its boundaries and
`JournalDateResolver.timezone_for` for the zone — by the phase that gave the agenda the same windowing,
which also fixed the repeated-hour case its private copy had. **Standing duplication to collapse:**
`compute_search_window` (`app/core/integrations/immich/album_creation_service.py`) predates this module
and should be migrated onto it too.

### Important-date occurrence resolution (recurrence)

A contact's important date is stored as loose components — `year`, `month`, `day`, any of which may be
absent — rather than as a date. `core_shared/models/contacts/important_date_occurrence.py` turns one of
those rows into the **occurrence** falling inside a window of days: `resolve_occurrence(important_date,
first_day=…, last_day=…)` returns an `ImportantDateOccurrence` or `None`. It is pure and I/O-free, so the
home dashboard's upcoming-dates section and the daily summary's inputs resolve recurrence the same way
rather than twice.

**Precision decides whether a date recurs, and it is the only thing that does:**

| `DatePrecision` | Occurrence | Derived `years` |
|---|---|---|
| `YEAR` | none — no month or day to place it | — |
| `DAY_MONTH` | the month and day, in some year | `None` |
| `FULL` | the month and day, in some year | years since the stored year |

**No `date_type` is excluded** (ITER18-004 open decision 4). `year` precision yields nothing whatever the
type, so a type filter would be a second rule overlapping the first; `custom` types are user-named, and a
`first_met` recorded to the day is a real anniversary. `years` travels as a bare count because the wording
belongs to the surface — "turns 35" for a birthday against "34 years" for an anniversary.

Four rules carry the arithmetic:

- **Both window ends are inclusive**, so a date occurring *today* is in the window — the point of a
  section that exists to give notice. Every year the window touches is a candidate, which is what lets a
  window running from December into January find a January date; a window longer than a year resolves to
  the **earliest** occurrence in it.
- **29 February is observed on 28 February** in a year that does not have one, flagged as
  `observed_for_leap_day`. Dropping it would hide the date in three years out of four; 1 March would move
  it into a month the user did not record. The flag keeps the substitution inspectable.
- **A stored year *after* the occurrence yields `years = None`**, not a negative age — the recurrence is
  real and is still returned, only the derived count is not. `0` is a real count, being what the year a
  date was first recorded makes.
- **Nothing raises over data, and there is more malformed data possible than one might expect.** A row
  whose month and day are not a real date is storable today (the day is range-checked 1–31 with no month
  cross-check), and so is one whose **year is not a calendar year at all** — unlike the month and the
  day, the year is range-checked *nowhere*: not in `ImportantDate.__post_init__`, not in
  `ImportantDateAttributes`, and not in a column constraint. `year=0` therefore reaches the resolver, and
  is treated as no year to count from rather than reported as "turns 2026". A surface resolving a page of
  contacts must degrade on such rows rather than fail on them or repeat nonsense from them. A **reversed
  window** does raise `ValueError`, because that is a caller bug rather than a question with an empty
  answer.

**The window is dates, not instants, and that is what keeps the module pure.** It reads no clock and takes
no `ZoneInfo`: a day window is only meaningful once anchored in the acting user's configured timezone, and
that anchoring belongs to the caller — the same split *Journal date resolution* makes above. Ordering is
also not here: the dashboard ranks these by date ascending then **contact importance** descending, and
importance is a separate read the model cannot see.

### Task creation invariants

The [tasks specification](../product-specifications/home-dashboard-and-tasks-product-specification.md#core-invariants)
calls its core invariants *absolute* and requires them at **every** entry point, MCP included. They are
therefore enforced in `TaskService` (`backend/app/core/tasks/services/task_service.py`), not in a
controller: REST and MCP are thin callers, so neither can drift from the other or forget a rule.

Validation is split by what each layer can know, and each rule sits at the lowest layer that can decide it:

| Rule | Enforced by | Because |
|---|---|---|
| Non-empty text; both anchor ids present and positive | `Task.__post_init__` | Needs nothing but the entity |
| The task belongs to the acting user | `TaskRepository` (owner-scoped port) | A property of every statement, not of one method |
| Both anchors **exist** and are the user's | `TaskService` | Needs journal data |
| The due journal is **future-dated** | `TaskService`, via `JournalDateResolver` | Needs journal data *and* the user's timezone |
| Referenced contacts exist | `TaskService` | Needs the contact domain |

Three things about the service half are load-bearing:

- **Ownership is enforced by the query, not by a comparison.** Both anchors are resolved in one
  `JournalRepository.find_by_ids_for_user` call, so another user's journal is simply absent from the
  result. Existence and ownership therefore fail as the *same* error, and it says nothing about
  ownership — the same stance the task repository's port documents, and it means a rejected create
  cannot be used to probe for another user's journals. One call also covers both anchors, so the
  creating == due case costs no extra round trip.
- **The future-dated check is a write-time rule.** It runs when a due journal is set — on creation, and
  on retargeting later — and never again. Nothing re-validates it on read, which is precisely what makes
  a **lapsed** task (one whose due journal has since passed) reachable rather than unloadable.
- **The timezone is read once per call** and handed to the module's pure predicate, rather than calling
  the resolver's per-journal wrapper — the shape batch callers need, and the reason the resolver splits
  that way.

**A linked contact must be the acting user's.** `TaskService._resolve_contacts` is the single place
the rule lands: it resolves the contacts with the owner-scoped `find_names_by_ids`, so a create or a
link naming another user's contact raises `ContactNotFoundError`, exactly as a missing one does. This
resolves the divergence recorded in [iteration 18](../tasks/iteration-18-home-dashboard-and-tasks.md).
The batched insert (`TaskCreationRecorder.link_contacts` → `TaskRepository.add_contacts`) is only reached after that
check; its foreign-key re-read covers a contact deleted in between, not ownership
([iteration 20](../tasks/iteration-20-entity-ownership.md) Phase 11).

### Task read model and lapsed derivation

Every surface that *reads* a task hands out the same shape: the task, its journals **by role**, its
contacts, and whether it has lapsed and why. The
[specification](../product-specifications/home-dashboard-and-tasks-product-specification.md#where-tasks-appear)
asks each of those surfaces for "the task text, its status, its linked contacts, and — for lapsed
tasks — a clear lapsed marker", so the shape is defined once rather than per controller.

**Lapsed is derived on every read and never stored.** A task is lapsed when it is still *not done*
and either its due journal has **ended** — its *last* day is behind today in the acting user's
timezone — or that journal is a **cancelled** event. It waits for the last day, not the first, for
the reason a list task's overdue does: a multi-day trip's commitments are live until the trip is
over, and while it is under way they are due today. One rule for when any task's date has passed. A stored flag would need something to notice midnight passing in every user's
zone and would be wrong until it next ran, for a property that costs one date comparison. This is
also why the future-dated invariant is only a *write-time* rule: nothing re-validates it on read,
which is exactly what keeps a lapsed task loadable.

The pieces:

- **`LapseReason`** (`core_shared/models/tasks/lapse.py`) — `DATE_PASSED` or
  `DUE_JOURNAL_CANCELLED`, with `derive_lapse_reason(status, due_journal_last_day,
  due_journal_cancelled, today)` beside it — the parameter named for the day it is, so no caller
  passes the journal's first day out of habit. Pure, and it takes **dates rather than journals or a
  timezone**, so a caller deriving this for many tasks resolves the timezone once. The *reason* is
  returned rather than a boolean because "the day went by" and "the meeting was cancelled" ask the
  user for different things; the wording is the UI's, and ITER18-002 Phase 4 pins the cancellation
  path end to end.
- **The gate in front of the rule is `derive_task_date_state`** (`list_dates.py`, below).
  **Only a journal-only task lapses**: a task on a list never does (list spec invariant 7) — when
  its date passes it becomes *overdue* and stays on its list. Every journal-only task gets
  `derive_lapse_reason`'s answer unchanged. Lapse and overdue are one answer, so lateness is never
  defined twice.
- **`TaskReadModel`, `TaskJournalRef`, `TaskListRef`, `TaskContactRef`**
  (`core_shared/models/tasks/read_model.py`), built by the pure `build_task_read_model(...)`. A
  journal ref carries a resolved **`date`** and **`last_day`**, not instants, so no surface can
  re-derive them in the browser's zone and disagree with the rule that judged the task; `last_day`
  is what lapse and overdue wait out and is not put on the wire. The model carries `lapse_reason`
  and `overdue` from `derive_task_date_state` — the due ref becomes `DueJournalDays` through
  `TaskJournalRef.days()` — and `task_list` (`TaskListRef`: id, name, icon, archived), which must be
  the task's own list or the builder raises. `TaskReadModel.lapsed` is defined as "there is a
  reason" rather than computed a second way. **Both anchor refs are optional**, since a list task may have no journal or only one;
  `TaskReadModel.require_journal(anchor)` narrows to a ref where a journal-only task is known to be
  held (no read surface relies on it any more); the dashboard row, today's briefing and a past day's summary name a list task
  by its list and a due journal only when it has one. `TaskReadModel.due()` answers when any task is
  due — its due date, or its due journal's days, a cancelled journal reading as undated. A journal's task groups order
  by the due journal's date, else a list task's due date, with undated tasks last, then by id.
- **`TaskReadService`** (`backend/app/core/tasks/services/task_read_service.py`), request-scoped
  from `TaskProvider`. An anchor the task does not have reads as a `None` ref; a *present* anchor
  whose journal is missing is still `JournalNotFoundError` (both foreign keys are
  `ON DELETE RESTRICT`, so that is broken data). The lists the tasks sit on are one more batched,
  owner-scoped read (`TaskListRepository.find_by_ids`), **skipped when no task is on a list**, so a
  journal-only page keeps its statement count; a task naming a list its owner cannot read is
  `TaskListNotFoundError`, as a missing anchor is. The upcoming window (`find_upcoming_tasks`)
  fetches **both kinds** of task — a list task by its due date, or by a due journal overlapping the
  window reaching back `OVERDUE_DASHBOARD_DAYS` (an overdue list task stays that long), a
  journal-only task by its due journal overlapping the window alone — against an
  `UpcomingTaskBounds` built by `upcoming_task_bounds`, so `GET /api/tasks/upcoming` and
  `list_upcoming_tasks` list them, and so do the dashboard's tasks card and today's briefing, which
  takes the same answer whole — the prompt names a list task's list, its due journal when it has
  one, and "now overdue" on an overdue one. A list surfaced by its journal is **one line**
  (`briefing_entries`), as it is one row on the card: the list, the journal, the count of its undated
  open tasks and the first five of them, worded as having no date of their own. The prompt's cap
  counts lines, so a long packing list cannot push out dated tasks. The past-day read (`find_tasks_due_on_day`) fetches
  **both kinds** too: tasks due in the day's journals, and list tasks whose due date is the day.
  The journal list's due-task count does include list tasks. It is **read-only** — no `@transactional`, no lock, no domain event — because
  a read that opened a unit of work would hold a transaction for the length of a page render.

Four rules the derivation applies, each a deliberate reading of the specification:

| Case | Answer | Why |
|---|---|---|
| Cancelled **and** past | `DUE_JOURNAL_CANCELLED` | The more specific and more actionable of the two |
| Cancelled but still **future**-dated | `DUE_JOURNAL_CANCELLED` | The cancellation rule carries no date condition |
| Due **today** | not lapsed | Mirrors `is_future_dated`'s strictly-after, so the read-time and write-time rules agree about the same journal |
| Due journal **under way** (started, not ended) | not lapsed | Lapse waits for the last day; the write-time rule still asks about the first, so a task cannot newly be made due in a journal already under way |
| Task **done** or **cancelled** | not lapsed | A commitment that was met or called off cannot then be let slide |

Only the **due** journal decides it. The creating journal is almost always in the past — that is what
"the journal the commitment arose in" means — so consulting it would lapse nearly every task the day
after it was written.

**Cancellation is read in batch.** A journal is cancelled when its `journal_calendar_info.event_state`
is `EventState.CANCELLED`; `invited` and `tentative` are not cancellations, and a journal with no
calendar-info row at all is simply not an event. `CalendarInfoRepository.find_cancelled_journal_ids`
answers that for a whole set in one statement, because the per-journal `find_by_journal_id` would be
an N+1 the moment a journal's task list is rendered. It performs no ownership check: callers reach it
with ids an owner-scoped query has already filtered.

**Where a cancelled journal comes from.** Three production paths write `EventState.CANCELLED`. The
user's path shares nothing with the other two; the two sync routes differ in how they *decide*, then
converge on the same write:

- **A person.** The event editor's *Event Status* select offers "Cancelled", saved through
  `PUT /api/journals/{id}/types/EVENT/data` — `event_state` is an ordinary editable field of the
  EVENT type data, so cancelling is a type-data edit rather than an operation of its own. This is the
  path the specification's "cancel rather than delete" steer points at, and it is reversible: setting
  the status back to *confirmed* un-lapses the tasks, because the lapse is derived on every read.
- **Calendar sync, one instance** — `journal_event.cancelled`.
- **Calendar sync, a whole series** — the `journal_event.series_cancelled` fan-out.

Both sync routes mark the instance cancelled with
`JournalOutboxEventProcessor._mark_journal_cancelled`, then apply the keep-next rule to its
recurrence (see the specification's *Cancelled recurrences*): later occurrences of a cancelled run
are deleted unless the [delete guard](#the-journal-delete-guard) refuses — which for a task's due
journal is the ordinary path rather than an edge of it: a due journal is future-dated by invariant,
so it is always anchored, and it stays marked cancelled.

That makes the write and the read **one contract**, and both ends bind `EventState.CANCELLED.value`
rather than typing the string. A literal that drifted on the write side would leave every task whose
due journal was cancelled quietly un-lapsed, with no query failing — which is why the two are
compared against each other in a unit test rather than each against the enum.

**Cancelling a journal changes nothing about a task.** Not its status, not its text, and none of its
links — the anchors and the intermediate and contact rows are untouched, because the cancellation
writes only to `journal_calendar_info` and the external link. The task stays on every journal it was
on and simply reads as lapsed — or, for a task on a list, which never lapses, as undated
(`list_task_due` returns `None` for a cancelled due journal; un-cancelling restores the date) — which is
the specification's stance: cancellation is the escape hatch
the delete guard steers users toward, so it must never be refused for a journal that anchors a task
whatever that task's status. Pinned end to end in
`tests/integration/tasks/test_journal_cancellation_lapse_integration.py`, which drives both real
cancellation routes rather than writing the calendar-info row itself.

**One read per collection**, for the same reason: the read model's assembler is a *pure function over
pieces already fetched*, so a list surface can load *N* tasks' journals in one query and call it once
per task. The single-task path costs a fixed **seven** statements regardless of how many journals or
contacts a task has — the task, its mentions, its contact links, the timezone, the journals for all
three roles together, the cancellation lookup, and the contact names. One per thing that has to be
known, and nothing repeated.

A missing **anchor** journal raises `JournalNotFoundError` rather than being papered over: the due
journal is what the rule reads, so losing it would make the verdict a guess. A missing **mention** is
skipped, because a task the user cannot open is worse than one showing one fewer journal. Both
anchors are `ON DELETE RESTRICT`, so neither branch is reachable in practice.

### List-task dates and overdue derivation

A task **on a list** follows date rules of its own
([spec](../product-specifications/task-lists-and-navigation-product-specification.md#dates-overdue-and-lapse),
*Core invariants* 4, 5 and 7). They live in one pure module,
`core_shared/models/tasks/list_dates.py`, beside the lapse rule and on the same terms: **derived on
every read, never stored**, and taking **dates already resolved in the user's timezone** rather than
journals or a zone, so a caller judging many tasks resolves the timezone once.

| A list task with… | Its date | Overdue when | Lapses |
|---|---|---|---|
| a **due date** | the due date | the due date is before today | never |
| a **due journal** | the journal's **first** day | the journal's **last** day is before today | never |
| a **cancelled** due journal | none — undated while cancelled | never | never |
| **no date** | none | never | never |

The pieces:

- **`DueJournalDays(first_day, last_day, cancelled)`** — a due journal's days, resolved by the caller
  through `journal_date` and `journal_last_day`
  (`app/core/journal/services/journal_date_resolver.py`) and the batched cancellation lookup.
- **`list_task_due(due_date, due_journal)` → `ListTaskDue(day, overdue_after)` or `None`.** Two days,
  because they differ for a multi-day journal: the task's **date** (the week it belongs in) is the day
  the journal starts — the journal's date — while it is only **overdue** once the
  journal is over, so a trip's packing list is not overdue on day two. `None` means undated, which a
  cancelled due journal is; un-cancelling restores the date because nothing was stored.
- **`is_list_task_overdue(status, due, today)`** — not done, and `overdue_after` strictly before
  today. A task due today is outstanding, the same boundary as lapse; a done or cancelled task is
  never overdue, and re-dating clears the marker because it is re-derived.
- **`is_due_date_allowed` / `ensure_due_date_allowed`** — a due date, when **set**, must be today or
  later; today is allowed, unlike a due journal, which must be strictly future (a journal earlier
  today has begun). `ensure_` raises `TaskDueDateInPastError` (REST `TASK_DUE_DATE_IN_PAST`, 400). It
  is a write-time rule only: a due date that has since passed is overdue, not invalid. The services
  that set a due date call it.
- **`derive_task_date_state(task, due_journal, today)` → `TaskDateState(lapse_reason, overdue)`** —
  the single answer for *any* task, so no reader branches on "is it on a list?". On a list:
  `lapse_reason` is always `None` (invariant 7) and `overdue` follows the rule above. Journal-only:
  `derive_lapse_reason` against the due journal's **last** day — the same day overdue waits for —
  and never overdue. A journal-only task added to a list stops
  lapsing from that moment.

**A journal's last day is the local date of its `event_date_range.end`.** The end is stored
inclusive — an all-day journal ends at local midnight *of* its last day, from the journal form and
from the Google sync, which steps Google's exclusive end back a day — the same reading
`day_span_of` gives the daily summary. A single-day journal's last day is its date. A timed event
ending exactly at local midnight ends on the following day: without an all-day flag it cannot be
told apart from an all-day journal's end, and reading those as a day earlier would break every
all-day journal.

Day boundaries are pinned in `tests/unit/tasks/test_list_task_dates_day_boundaries.py`, which drives
the rules from UTC instants through `today_in`, `journal_date` and `journal_last_day` in Sydney, New
York and across a daylight-saving change; the rules alone are in `test_list_task_dates.py`.

### Recurrence intervals

A recurring task in *interval after completion* mode stores its interval as entered — a
`RecurrenceInterval(count, unit)` of days, weeks, months or years
([spec](../product-specifications/task-lists-and-navigation-product-specification.md#recurring-tasks))
— and the value object does its own arithmetic in `core_shared/models/tasks/task_recurrence.py`. Like
the list-task date rules it is pure and takes calendar days already resolved in the user's timezone;
both methods refuse a `datetime` through `require_calendar_day` (`calendar_day.py`), the guard the
list-task date rules share.

- **`interval.after(day)`** — the day a copy completed on `day` is due. Days and weeks are fixed
  steps. **The month-end rule:** a month step keeps the day of the month, or lands on the last day of a
  month too short for it (31 Jan + 1 month = 28 or 29 Feb, 31 Mar + 1 month = 30 Apr), and a year is
  twelve months, so 29 Feb + 1 year = 28 Feb. There is no end-of-month anchor: each copy steps from
  its own completion day, so nothing drifts.
- **`RecurrenceInterval.suggested_between(created_on, due_on)`** — the interval pre-filled when
  recurrence is switched on for a dated task: the gap in the **largest unit that lands exactly** on
  the due day, trying years, then months, then weeks, then days (1 Nov → 15 Nov = 2 weeks; 1 Feb →
  1 Mar = 1 month, not 4 weeks; 31 Jan → 28 Feb = 1 month; 28 Feb → 31 Mar = 31 days). Exact, never
  rounded, so the suggestion always re-dates the task to the day the user chose. `None` when the task
  is not due after its creation day.

The interval count has no upper bound in the value object; the surface that sets it bounds it so
`after(today)` stays inside `date.max`.

### Completing a recurring task

Completion is the usual trigger; a [cancelled event](#when-a-recurring-tasks-event-is-cancelled) is the
other. `TaskService.update_task` is the one method that can mark a task done, so the list page, the dashboard, the journal page, REST and MCP `set_task_status` all recur
alike. When a task **enters** *done*, the same unit of work:

1. saves it and publishes its `TaskUpdated`; it keeps its recurrence setting;
2. asks `next_recurring_copy(completed, completed_on)` (`core_shared/models/tasks/recurring_copy.py`)
   for the copy: text, flag, icon and setting kept; creating journal, old date and id left behind;
   undated in *no date* mode, `interval.after(completed_on)` in *interval* mode, where
   `completed_on` is today in the user's timezone; due in the series' next journal in *series*
   mode, below;
3. stores it with `TaskRepository.insert_recurring_copy`, in its original's list and position (see
   [Database Design](database-design.md#recurring-tasks-iter21-006));
4. links the original's contacts, in ascending id — the order a contact merge locks them in — and
   publishes the copy's `TaskCreated` with the caller's provenance.

Resending *done*, alone or beside another edit, makes no second copy. **Cancelling ends the
recurrence**: the setting is cleared and named in the same `TaskUpdated` as
`recurrence: (value, None)`.

Events carry a setting as one string (`recurrence_event_value`): `no_date`, `interval:2:week` or
`series:{uuid}`, because history keeps each side of a change as text. The copy's `TaskCreated` is
the lasting record of the chain: `recurrence_of_task_id` on the row is nulled when the original is
deleted.

**Series mode** moves exactly one journal along. `JournalSeriesRepository.find_next_journal_id`
orders the series' journals by start, then id, and answers the first non-cancelled one after the
task's own due journal, whenever the task is completed. So a task ticked off late can leave a copy
due today or already overdue; the copy is exempt from the rule that a due journal must be
future-dated. A cancelled due journal still marks the task's place. A task with no due journal in the
series has no place to count from and takes the first journal after today.

`RecurringTaskCopier` owns the lookup, its locks and the copy, so that a completion is not the only
write that can carry a routine on. Like every create it finishes through `TaskCreationRecorder`, which
links the contacts and publishes `TaskCreated`.

With no next journal there is no copy, and nothing is made later when one appears. The completed task
keeps its recurrence and records the series' name as it was then, `stopped_series_name`, in the same
`TaskUpdated` as the status. `Task.with_status` clears it when the task leaves *done*, so completing
the task again looks afresh. REST and MCP report it on every task.

**Lock order:** the series, then every journal the write involves in ascending id, all `FOR KEY
SHARE`; then the task; then its list. Merges and deletes hold journals before tasks, so a journal
locked after the task could deadlock. The setting is therefore read once without a lock and decided
again from the locked task. If its series or journal changed in between, or the next journal went
while its lock waited, the lookup repeats and that one new lock is taken out of order. PostgreSQL
ends the rare deadlock this allows, and the completion rolls back whole.

The daily summary needs no rule of its own: the copy's `TaskCreated` marks today stale when it is
due within the briefing's week, as any create does, or on a list its journal surfaces. Any other
undated copy, or one due later, is on no briefing.

### Undoing a completion

Reopening a completed recurring task, *done* to *not done*, never touches the copy that completion
made, edited or not. The routine carries on from the copy, so `TaskService.update_task` clears the
original's recurrence, named in the same `TaskUpdated` as the status. The copy is not written and
has no event. The original keeps its position, which the copy shares; `(position, id)` lists the
original first.

`TaskRepository.has_copy_from_completion` decides it: a copy whose `created_at` equals the
original's `closed_at`, both one transaction's `now()`. So a copy from an earlier completion does
not count. It is asked once the original's row is locked and before the save clears `closed_at`.

With no such copy — deleted, or never made because the series had no next journal — the original
keeps recurring. A cancelled copy still counts: cancelling it ended the routine, and reopening the
original does not restart it.

### Leaving a list

Only a task on a list can recur, so a task taken off its list (`TaskService.remove_from_list`) or
kept when its list is deleted (`TaskListService.delete_task_list`) loses its recurrence, whatever
its status. The repository clears it in the statement that clears the list, and the task's
`TaskListMembershipChanged` names it. A move between lists keeps it.

The answer says so, except a REST list delete, which is a 204: `meta.recurrence_cleared` on a REST
removal, `recurrence_cleared` and `recurrence_cleared_task_ids` on the two MCP tools.

A completed task's next copy is a task of its own. A removal leaves it on the list, still recurring.
A list delete deletes it if it is still on that list, because a copy never has a creating journal;
one already moved to another list keeps recurring.

### When a recurring task's series changes

| The series | Tasks recurring in it |
|---|---|
| runs out | Untouched. Completing the last one makes no copy (above). |
| is deleted | Keep their journal, date and status, and stop recurring. |
| is merged into another | Recur in the survivor, keeping their date, status and journal (a confirmed pair's merge moves them to its surviving journal). An open task the survivor already has is deleted instead. |

`JournalSeriesService.delete_series` locks the series `FOR UPDATE`, asks
`TaskSeriesRecurrenceService.stop_recurring` to clear the tasks' recurrence, then deletes the row.
The series comes first because a completion holds it too, so neither can slip a copy past the other.
Closed tasks and tasks on archived lists are changed as well: the foreign key refuses the delete
while any row still names the series, which is also why `TaskRecurrenceRepository` is not
owner-scoped. Each task publishes one `TaskUpdated` with `recurrence: (value, None)` and the
caller's provenance. `stopped_series_name` is left alone, because it says what was true.

A merge ends in `SeriesAbsorber.absorb`, shared by `JournalSeriesMergeService` and the calendar sync's
[split fold](../journal-system-specification.md#split-recurrences-under-a-new-id): with both series held, it aliases
the absorbed series' recurrences, moves its journals, calls
`TaskSeriesRecurrenceService.follow_survivor` and deletes the row. The tasks follow the journals, so
the survivor already holds the next journal when a waiting completion looks for it. Each task
publishes `recurrence: (old series, survivor)`. `follow_survivor` then
[settles](#when-a-recurring-tasks-event-is-cancelled) the survivor, because the journals it gained may
hold the next live event of a task that was waiting.

**Identical tasks become one.** Last, `follow_survivor` deletes each open task it moved that matches
one of the survivor's own on list, text, dates, journals, flag, icon and contacts
(`remove_duplicate_routines`), with a `TaskDeleted` each. It runs after the confirmed journal pairs
have merged, so two tasks due the same day by then share a due journal, and after settling, which can
itself bring two together. Where a day's journals were left unmerged the due journals differ, and both
tasks stay, as both journals do. A cancelled event on one side adds two cases:

- A task the merge reopened as a one-off matches too, and its untouched copy goes with it: the
  survivor's own task carries that routine on.
- A waiting task stops recurring when it matches a waiting one, or when its copy is deleted here.
  Otherwise the next settle would make the copy again. So does a completed task whose copy is deleted
  here: reopened, it would recur beside the survivor's own.

The sync's processor is built by hand and gets its absorber from `series_absorber_on`.

A split fold runs before the adopted journal is live again, so settling inside it would send a copy
past that journal. `SplitAdopter.begin` therefore passes `settle_waiting=False`, and the processor calls
`settle_fold` once the journal is saved, or when it skips the update. It settles the series folded into
by its id, not through the adopted journal, which may have left that series or belong to others too.

A `TaskUpdated` whose only change is `recurrence` marks no daily summary stale: no summary shows it,
and deleting a long-running series would otherwise regenerate one for every past task.

### When a recurring task's event is cancelled

The task is cancelled with its event and **keeps its recurrence**, where cancelling by hand clears it.
That is what marks it as *waiting* (`Task.is_waiting`); there is no column for it. Its *copy* is the
task naming it in `recurrence_of_task_id` and created no earlier than it closed, so a copy left by an
older completion never counts.

`TaskEventCancellationService.settle` is one rule over the series' present state, not a handler per
event, so the outcome does not depend on the order a calendar reports cancellations in:

1. **Cancel** the open tasks due in the journals that have only now become cancelled. Only those, so a
   task the user reopened on a cancelled event survives a redelivery. A copy that a waiting original
   places is skipped; step 2 moves it.
2. **Settle** every waiting original in the series, in id order. If its event is live it reopens, and
   `RecurringTaskCopier.take_back_routine` decides whether it still recurs: yes with no copy, or with
   a copy that is waiting too and then gives the routine up; no once the copy has moved on. If its
   event is still cancelled, its one copy belongs in the first live journal after it, and is made,
   moved or reopened there, or cancelled beside it when there is none.

A copy is left alone once it is done, cancelled by hand or re-dated. `TaskService` sets
`redated_by_hand` whenever the user changes when a list task is due, and settling never does; a merge
hands it to the task it keeps when it deletes an identical one that has it. Settling adds
no intermediate link to the journal a copy leaves either, since the user never put it there. Such a
copy waits for its own event, as does one whose original's journal has left the series or been deleted.
Tasks on archived lists are skipped, except that a waiting copy there still gives the routine up when
its original takes it back. Both would recur once the list was restored otherwise.

`TaskService` keeps one routine when the user acts on these tasks. Reopening or completing a waiting
task asks `take_back_routine` too. Re-dating one ends its recurrence, and so does deleting its copy
(`RecurringTaskCopier.forget_copy`), even from an archived
list, or the whole list the copy is on (`release_list_tasks`): the next change to the series would
otherwise make the copy again.

**Lock order** is a completion's. The caller takes `hold_series` first, which queues it behind any
other write settling those series (`JournalSeriesRepository.lock_for_settling`): two at once would
each miss the journal the other was cancelling or adding. Then it takes each journal it cancels
`FOR UPDATE` (`JournalRepository.lock_for_event_change`), which a completion's `FOR KEY SHARE`
respects, so no copy lands in a journal as it is cancelled. `settle` locks the next live journals, then the tasks in id order, then their lists, and
looks the next journal up again once the tasks are held.

**Callers.** `watch` notes which events are live before a write and its `settle` compares them after
it, so a write that leaves the state alone touches no task. `JournalWriteService` puts one around every
write that can reach the EVENT row: an event edit, adding or removing the type, and a replace-all of
types. A replace-all that keeps EVENT rebuilds the event without its state, which un-cancels it.
`JournalOutboxEventProcessor` does the same for calendar sync, through `task_event_cancellation_on`:
around a cancellation, around a whole series' (every journal marked, then settled once) and around an
update of a cancelled event. It also settles when `add_member` reports a journal new to the series,
which is how a waiting task finds a live event added later. `JournalSeriesService` does the same when
the user adds a journal to a series.

`JournalMergeService` watches both journals before it moves anything and calls `settle_merge` once the
survivor has its final state, whether or not either was cancelled: a copy can land before the task it
came from. A task that the merge brings to the journal its copy is in stays cancelled and gives the
routine to the copy.

A join settles while holding the recurrence key and the new journal, so it can deadlock with a merge
of the same series. PostgreSQL aborts one side whole; the stream redelivers, or the user retries.

### A list's tasks

`TaskReadService.read_models_on_list` and `read_closed_models_on_list` answer the list page: the
open tasks in manual order (`find_open_tasks_on_list`, whole, or sliced by an optional
`limit`/`offset` **before** assembly so only a page's tasks have their links read) and one page of
the closed ones, most recently closed first (`find_closed_tasks_on_list`). Both return a
`TaskReadModelPage` (models plus the total across pages) and **resolve the list first**
(`TaskListRepository.find_by_id`): the repository reads an unowned list as an empty one, so this
is what makes another user's list `TaskListNotFoundError`. The resolved list seeds `_assemble`'s
list refs (`known_lists`), so the read costs no second list statement, and the statement count is
the same at any task count (pinned in `test_task_read_model_integration.py`).

### A journal's lists

`TaskReadService.read_lists_for_journal` answers a journal page's Lists card. It returns one
`AssociatedListTasks` per list associated with the journal: the list as a `TaskListView` (its
journal ref is the viewed journal's, already resolved, so it costs nothing), every open task in
manual order, and how many of its tasks are closed. Archived lists are included, after the active ones
(`TaskListRepository.find_associated_with_journal`, ordered `(archived_at IS NOT NULL), position,
id` and served by the partial index on `associated_journal_id`).

**The read is batched across lists.** One statement reads the lists, one reads every list's open
tasks (`find_open_tasks_on_lists`), one counts every list's closed tasks
(`count_closed_tasks_by_list`), and one `_assemble` runs over all the tasks. Mentions and contacts
are therefore read once for the whole journal, not once per list, and the lists already read seed
the tasks' list refs (`known_lists`). The statement count is the same at one list of two tasks as
at three lists of six (pinned in `test_task_read_model_integration.py`). With no list, the task,
count and link reads are skipped.

**Ownership** works as for a journal's tasks, below: the viewed journal joins `_assemble`'s
owner-scoped journal fetch, so an unknown journal and another user's are the same
`JournalNotFoundError`, and a journal of the caller's with no list is an empty answer.

### A journal's tasks, by link role

`TaskReadService.read_models_for_journal` answers the surface a journal's detail view needs: every
task linked to a journal, grouped as the
[specification](../product-specifications/home-dashboard-and-tasks-product-specification.md#where-tasks-appear)
asks — due here, created here, mentioned here.

**A role is derived, never stored.** There is no role column and no fourth link table:
`group_tasks_by_link_role` (`core_shared/models/tasks/link_role.py`) reads `due` from the task's due
anchor, `created` from its creating anchor and `mentioned` from its intermediate refs — all three
already on the read model. Storing the role would be a second copy of the anchors that could disagree
with them, and filtering by role in SQL would be a second definition of "mentioned here". So the
filter is applied to the grouping, not to the query.

**A task can hold two roles at once.** Invariant 6 lets one journal be both anchors, and retargeting
onto a journal the task already mentioned leaves the intermediate row beside the new due anchor. Both
groups list it, and `JournalTaskGroups.tasks` de-duplicates for the transport that needs each
resource once.

**The batched reads are what keep this off an N+1.** `find_tasks_for_journal` unions the three link
shapes with an `EXISTS` rather than a join, so a two-role task is one row;
`list_intermediate_journal_ids_for_tasks` and `list_contact_ids_for_tasks` read *N* tasks' links in
one statement each, over a single `integer[]` rather than a placeholder per id. They scope themselves
through a join back to `tasks` — the link tables carry no `user_id` — and, unlike their singular
forms, **return rather than raise** for a task that is absent or not the caller's: those are given
ids an owner-scoped query produced, so a missing key means "no links" and raising would let one
deleted task fail a whole page. A task with no links is absent from the mapping rather than present
with an empty list. The whole listing costs the same statements the single read does, **whatever the
task count** — seven where any task references a contact, six where none does, and four for a journal
with no tasks at all, since the contact-name lookup and the two batched link reads each skip a query
they have nothing to ask. Invariance in the task count is the claim that matters and the one the tests
pin, at two and six. The single read is now literally the batch with one task in it.

**Ownership costs no extra statement.** The viewed journal joins the same owner-scoped journal fetch
the read models already need. An unknown journal and another user's are the same absence and the same
`JournalNotFoundError`; a journal of the caller's with nothing linked to it is a 200 with three empty
groups.

**Ordering is total, and that is the point.** Groups are ordered by due-journal date then task id;
a task's mentions and contacts by link `created_at` then the linked id. Phase 10 recorded that
`created_at` defaults to `transaction_timestamp()`, so links written in one request tie — an order
stopping there would let the same read answer differently between runs. In the *due* group every task
shares the journal's date, so the id is not a last-resort tie-break but the whole of that group's
order.

**Every linked task is listed, in every status** — done, cancelled and lapsed included. A journal is
where a lapsed task is meant to be found again, so the lapse is a marker on the row rather than a
filter; the dashboard's tasks section is the surface that excludes them.

### The journal list's tasks-due indicator

`TaskReadService.due_task_counts` answers one question for a whole page of journals: how many live
commitments is each of them waiting on. It is what `GET /api/journals` renders as
`tasks_due_count`, and the
[specification](../product-specifications/home-dashboard-and-tasks-product-specification.md#where-tasks-appear)
asks for it as a "lightweight indicator that a journal has tasks due in it, consistent with the
other list-level indicators".

**A count, not a boolean.** `COUNT(*) … GROUP BY` returns the number for the same price as the
existence check, and it is the number the user is weighing when they scan a list — one commitment
against five. It also makes the surface assertable in a way a flag is not: a task holding two roles
in one journal must be counted **once**, which a boolean could never show.

**The lapse rule collapses here, and that is what makes it cheap.** Everywhere else the verdict needs
a task's due journal fetched alongside it; on the listing the due journal **is** the row journal,
already loaded. So "would a not-done task due here be lapsed?" is a question about the journal, asked
once per row through `derive_lapse_reason` rather than re-derived. Nothing about lapsing is written
in SQL — the same stance `find_upcoming_tasks` takes, and for the stronger reason here that the
journal list is the busiest read in the product and a second definition of *lapsed* on it would drift
first.

**Three statements when something is due, one when nothing is, and neither grows with the page.**

| Step | Statement | Skipped when |
|---|---|---|
| `TaskRepository.count_not_done_tasks_by_due_journal` | ids as one `integer[]`, `GROUP BY due_journal_id` | the page is empty |
| `JournalDateResolver.timezone_for` | the user's configured zone, read once | nothing is due |
| `CalendarInfoRepository.find_cancelled_journal_ids` | narrowed to the ids that *have* counts | nothing is due |

The short-circuit is the important one: most journals hold no tasks, so the ordinary page pays
exactly the single query the acceptance criterion asks for, and the cancellation lookup is never
asked about rows that could not change the answer.

**Only the due anchor counts.** A journal a task was created in, or merely mentions, is not waiting
on it — so neither `creating_journal_id` nor `task_intermediate_journals` is consulted, and a task
holding two roles in one journal needs no de-duplication to be counted once.

**The count is owner-scoped and the joins elsewhere in that repository are not.** Nothing in the
schema compares a task's owner with its anchor journals' owner, so without the predicate one user's
commitments could count towards another's indicator. The methods that stand in for foreign-key checks
(`TaskAnchorRepository`) must see every row; a user-facing listing must see only one user's.

**Journals with nothing due are absent from the mapping**, not present with a zero — the convention
the batched link reads already follow — and the controller reads through `.get(journal_id, 0)`. The
journals controller injects `TaskReadService`, never `TaskService`: it needs to know how many
commitments a journal is waiting on, and must not be handed the ability to change one to find out.

**No MCP surface.** Delivery rule 5 is about capabilities, and this adds none an agent lacks —
`list_journal_tasks` already returns a journal's tasks grouped by role, which is strictly more than a
count. The sibling list-level indicator `has_pending_reviews` is REST-only for the same reason.
(MCP's list analogue `browse_journals_by_date_window` once anchored its window on `datetime.now(UTC)`,
so a timezone-derived lapse verdict on that payload would have disagreed with itself about what day
it was; since #1507 it anchors "today" and draws its day boundaries in the configured zone with
`JournalDateResolver` and `local_window`, and reports that zone as `timezone`.)

### Upcoming important dates

`UpcomingImportantDatesService.upcoming_dates` answers "whose birthdays and anniversaries are coming
up": the [specification's](../product-specifications/home-dashboard-and-tasks-product-specification.md)
upcoming-dates section, over **the same seven days** the tasks section covers. Three callers share it —
the home dashboard's section, the MCP tool `list_upcoming_important_dates`, and the daily summary's
current-day inputs — which is why it lives in the contacts domain rather than in the dashboard's.

**The recurrence is a rule, not a column, so it does not go into SQL.** A stored important date is a
month and a day, sometimes with a year, so "does it fall in the next seven days" cannot be a `BETWEEN`.
What the database is asked instead is the narrow question it can answer cheaply: **which stored
`(month, day)` pairs could land in this window** — at most 91, and eight for the week the dashboard
shows. `resolve_occurrence` (`core_shared/models/contacts/important_date_occurrence.py`) then decides
which of those actually do, in which year, and what count of years they make. Putting any of that in
the statement would be a second definition of a rule that has 56 unit tests, in a place none of them
could reach.

**The candidate set is not simply the window's days, and the exception is the leap day.** A row stored
as 29 February is *observed* on **28 February** in a year that has no 29th, so its occurrence date and
its stored pair are different. A filter built from the literal pairs the window spells would never
fetch the row — and a leap-day birthday would be absent from the section in three years out of four,
**silently**, because a row that is never fetched cannot be reported as dropped. `window_month_days`
adds `(2, 29)` exactly when the window covers a 28 February that is not itself a leap day. Nothing
broader is needed: a real 29 February is already one of the window's own days, and every other
unplaceable pair (30 February, 31 April) yields no occurrence at all.

**The pairs reach the statement as two parallel integer arrays**, joined through a multi-argument
`unnest`. Not a literal `IN (VALUES …)` list, which would build a different statement for every window
length; and not two independent `= ANY` filters on month and day, which would match 3 August for a
window covering 14 September — the pair must be matched as a pair.

**Two statements, and one for a quiet week.** The candidate query is one; Phase 10's batched
`ContactImportanceRepository.for_contacts` is the other, and it short-circuits without a round trip on
an empty batch. The signals batch is keyed off the **candidates** rather than the survivors, which
keeps the recurrence rule to a single pass — the two sets are provably the same set, since a row only
becomes a candidate by matching a day the window covers.

**Ordering is date ascending then contact importance descending, in one pass.**
`ContactImportance.ranking_key` negates its signals for exactly this, so
`(occurs_on, *ranking_key, contact_id, date_id)` sorts ascending throughout rather than needing a
second sort or a `reverse` that would flip the date too. Importance breaks ties *within* a day and
never reorders the days. The trailing pair is load-bearing rather than defensive: a week routinely
holds two dates on one day, two contacts with identical signals are ordinary, and without it the same
request could answer in a different order between runs — which a user sees as the list shuffling
itself.

**Importance is inferred, and it stays off the wire.** The signals are the favourite flag, the recent
journal count and the recent activity count, in that precedence — `CONTACT_IMPORTANCE_ORDER`, which the
MeiliSearch contact ranking rules also derive from, so a contact who ranks highly in search ranks
highly here and the section still ranks with search down. The specification requires importance to
remain unconfigured; no surface publishes the numbers, and a test pins the exact field set of a row so
one cannot start to.

**Whose today is the caller's when the caller knows.** The service takes `today` and resolves its own
only when nobody supplies one, so the dashboard — which resolves a single anchor for all four
sections — causes no second settings read and cannot land this section on a different day from the
agenda beside it. This is the structural form of ITER18-001 Phase 14's bug, which read the clock twice
and could build a window against one day while judging its rows against the next.

**The summary's assembler is the third caller, and it supplies both.** `DailySummaryInputAssembler`
gathers this for the **current day only** — the guard the agenda and the week's tasks already have,
so a past-day summary costs no extra round trip — and hands down `today` *and* `now`. The two pin
different things and a caller needs both: `today` fixes the day and, because it is supplied, the
service resolves none of its own, so the request makes no second `user_settings` statement to disagree
with the first; `now` is what the importance signals measure their thirty-day recency back from, which
`today` says nothing about. Supplying one and not the other leaves half the answer sampling its own
clock — the defect this read's own review found twice. There is no timezone to pass, unlike the tasks
listing: `today` **is** the resolved answer, so nothing is left for a zone to decide.
`None` and an empty answer stay distinct all the way into the prompt: not gathered versus gathered and
quiet, and only the second is a fact about the user's week.

**Scoped by user, like every dashboard port.** `UpcomingImportantDateRepository.candidates_for` and
`ContactImportanceRepository.for_contacts` both take the user's id and filter `contacts.user_id` in
SQL, so only the user's own contacts' dates are candidates and another user's contact has no
importance signals (it is absent, as an unknown id is). The search indexer, which acts for no user,
reads a contact's signals as that contact's owner.

**Uncapped, like the tasks window.** The whole window travels with its total and the card applies the
cap (three), so a show-more costs no second request. `days_ahead` is bounded at 90 by the shared
window, in the domain as well as on each surface.

### The upcoming window

`TaskReadService.read_models_for_upcoming_window` answers the other half of "where tasks appear": the
[specification's](../product-specifications/home-dashboard-and-tasks-product-specification.md#tasks)
dashboard section — not-done tasks whose due journal falls between **today and seven days ahead,
inclusive**, soonest first. It is the only task listing that reaches across journals, and it is the
query ITER18-004's tasks section consumes, which is why its shape is settled here rather than there.

**It now has four callers, and none of them re-queries.** `GET /api/tasks/upcoming`, MCP
`list_upcoming_tasks`, `DailySummaryInputAssembler` and the home dashboard's tasks section all reach
this one method. The dashboard is the one that gives the signature its shape: it resolves a zone and an
instant once for the whole page, so it passes **both** down rather than letting the listing sample
either, and the listing derives today from that pair. Hence `timezone` and `now` as parameters and no
`today` — a caller that pinned one half and left the other to a fresh clock read is the two-clocks
defect this iteration hit four times. What the dashboard adds on top is only a projection
(`app/core/dashboard/services/tasks_section.py`): the subset of a read model a row draws, plus a
`days_away` counted from the window's first day. No filtering, no ordering, no cap.

**The window is arithmetic, and it is pure.** `upcoming_window` and `select_upcoming_tasks`
(`core_shared/models/tasks/upcoming.py`) take a date the caller resolved and the models the caller
assembled, and hold the whole rule: where the window starts and ends, which tasks it drops, and what
order the survivors come back in.

**One window type, two domains, two error vocabularies.** `UpcomingWindow`, `upcoming_window` and the
bound live in `core_shared/models/date_window.py`, not in the tasks domain that first needed them.
ITER18-004's upcoming-dates section covers "the next seven days, **matching the tasks window**", so
these are not two similar spans but one span two sections must agree on — a second definition would be
two rules that happen to agree today. What each domain keeps is the **translation**: the shared module
raises a neutral `DateWindowError`, `tasks/upcoming.py` converts it to `TaskValidationError` and the
contacts side to `ContactValidationError`, because a re-export could not do that — `except
TaskValidationError` does not catch a `DateWindowError`, and a contacts endpoint answering with a task
error would be nonsense. Every existing import goes through the `core_shared.models.tasks` package
`__init__`, so the promotion moved no call site and the tasks window's tests passed unedited, which is
what makes it a refactor rather than a claim. `select_upcoming_tasks` returns an `UpcomingTasks` carrying the
window beside the tasks — the same shape `group_tasks_by_link_role` returns its `journal_id` in, and
for the same reason: a surface renders "the next seven days" as well as the rows, and an **empty**
answer has no rows to derive the window from.

**Today is in the window, and the future-dated invariant excludes it.** The two rules disagree about
today deliberately, and conflating them is the likely mistake: `is_future_dated` asks whether a
journal may *become* a deadline, and this asks whether a deadline is coming up. A task written
yesterday for today is exactly what the dashboard is for.

**Whose today is decided once, in the service, and never in SQL.** The timezone is resolved through
`JournalDateResolver.timezone_for` and shared by the window *and* the assembler — `_assemble` takes it
as a parameter rather than looking it up, so one request cannot straddle a settings change or pay for
two reads. `local_window` then turns the inclusive date span into local midnight on the first day
through the final microsecond of the last, and the query matches a due journal that **overlaps**
those instants (`event_date_range_start <= end AND event_date_range_end >= start`, the daily
summary's day predicate), so a journal under way is in it. Pushing the conversion into SQL would put a second definition of
"a journal's date" in the database, one no unit test could reach.

**A day's last instant is derived from the next day's midnight, and that is not a stylistic choice.**
In a zone whose clocks go back *at* midnight — Santiago, Beirut, Asunción — the local wall time
`23:59:59.999999` names two different instants, and `ZoneInfo` resolves the ambiguity to the earlier
one. A window built from it closes an hour before the day does, and since SQL compares instants while
the pure rule compares dates, the two disagree: a real journal inside the window is dropped by the
query and nothing reports it. The following midnight has no such ambiguity, because the first instant
of a day is unique however the clocks moved. Found by review after the phase had argued that
disagreement was impossible.

**One selection rule for both kinds of task.** The statement filters *status*, so done and cancelled
tasks never arrive. The pure rule then admits a task that is not lapsed, not on an archived list and
dated — by its due journal, or a list task's due date — reading `lapsed` and `overdue` from the model
rather than recomputing them. An **overdue** list task stays for `OVERDUE_DASHBOARD_DAYS` (seven)
after the day it became late (`ListTaskDue.overdue_after`: the due date, or the due journal's last
day) and is placed on its own date; any other task is placed by `upcoming_task_day` on its date or,
when that has gone by while its due journal is still under way, on **today**, and is kept if that day
is in the window. Overdue first, oldest first, then everything else by placed day; task id breaks
ties across both kinds. The overlap query can over-fetch a journal that ended on an edge, and the
lapse verdict answers it. The **cancelled due journal** remains the fixture that makes the lapse
check non-vacuous at every test level. The query admits list tasks too, bounded below by the overdue
look back so it fetches no list task the selection could not keep. The excluded task is not lost — it stays
on every journal it is linked to, marked and retargetable, which is the pair the specification promises.

**An undated task is surfaced by its list's journal** (ITER21-005 Phase 7). `derive_surfacing_journal`
(`core_shared/models/tasks/surfacing.py`) names the journal a list is associated with when it can put the
list's task on the dashboard: the task is open and undated (a cancelled due journal counts as undated),
the list is not archived, and the journal is neither cancelled nor over. `build_task_read_model` stores
the answer as `TaskReadModel.surfacing_journal`, beside `lapse_reason` and `overdue`. The selection then
places the task on that journal's first day, or on today while it is under way, and keeps it if that day
is in the window. The window is the selection's alone, so `surfacing_journal` means "surfaced by" only on
a model `select_upcoming_tasks` returned. Only the upcoming read supplies a list's journal
(`list_journal`), so only its answer — the dashboard, `list_upcoming_tasks` and today's briefing —
carries undated tasks.

**The batched reads are the journal listing's, reused whole.** `find_upcoming_tasks` is one statement —
an inner join to `journals` on the due anchor, which is `NOT NULL` and `ON DELETE RESTRICT` so it can
neither drop nor duplicate a task — and everything after it is `_assemble`. The listing therefore costs
the same seven statements a journal's does, invariant in the task count, with a floor of **two** for an
empty window, where every batch below has no ids to ask about.

**Ordering is total, and the pure rule owns it.** By placed day, then task id; a day's surfaced tasks
follow its dated ones instead, list by list in each list's manual order. The day is the task's own date
(its due date, or its due journal's first day) or, for a surfaced task, its list's journal's first day; a
task under way is placed on today. The dashboard row's `days_away` is counted to the same placed day, so a
task under way reads `0`, Today. The query orders by task id, only to be deterministic. The rule's order is
the one that reaches a client.

**Bounded, not paginated.** `days_ahead` is capped at 90 in the domain rule as well as on both
surfaces, so the cap cannot be sidestepped by reaching the service another way, and the whole window is
returned uncapped within it — ITER18-004 settles that the dashboard's five-item cap is the UI's, so its
*show more* costs no second request. There is deliberately no unbounded task listing anywhere in this
product, and this is the endpoint that would most easily become one.

**Its second caller is the daily summary, and that settled where the DI edge goes.**
`DailySummaryInputAssembler` gathers the current day's forward-looking input by calling this listing rather
than querying tasks itself, so the summary and the dashboard's tasks section cannot disagree about what the
user has coming up. The read itself stays where it is — these are task rows, and the summary is a caller,
not an owner, which is the mirror of the argument that moved the *agenda* read into the journal domain. What
moved instead is the provider edge: `JournalProvider` consumes `TaskReadService` from `TaskProvider`.

That reverses a stance recorded in two DI docstrings, and the condition attached to it is why. Those
factories build tasks-domain objects by hand so that a container registering one provider need not register
the other, on the stated grounds that *"it needs nothing but the connection, so there is no graph cost"* —
and both still need nothing but the connection, so both stay. `TaskReadService` needs five collaborators
from three domains, so hand-building it would mean reaching around the container for two other domains'
adapters and would produce a second instance beside the one `TaskProvider` already provides. **A provider
reaching around the container for another domain's adapter is usually a boundary complaining; needing to do
it twice for one object is the boundary saying the edge belongs in the graph.** Providers may require each
other in both directions — Dishka validates a graph of *types*, and that graph stays acyclic because
everything the tasks domain reaches for is a journal port and none of it reaches back.

**A caller of this listing must hand it both halves of "which day is it" — the instant and the zone.**
`read_models_for_upcoming_window` defaults `now` to the wall clock and `timezone` to a `user_settings`
read, which is right for a surface that asks nothing else and wrong for a caller that has already asked.
The summary's assembler has asked both: it decides whether the day it is summarising is today before it
calls at all. Leaving either to default gives that request two readings — of the clock, which can straddle
local midnight, and of the settings row, which is a **second statement** under READ COMMITTED and so can
see a timezone change the first did not. The second is the one that took a review to spot, because the
first cut argued the two reads could not disagree on the grounds that they hit the same row in the same
request: true of the row, false of the reads. One reading per request, passed down, is the rule — the same
one the service applies internally when `_assemble` takes `today` and `timezone` as parameters rather than
looking them up. The three sibling reads still resolve their own, because every caller of those resolves
no timezone of its own and so has nothing to disagree with.

### The past-day resolution read

`TaskReadService.read_models_due_on_day` answers the question the daily summary asks about a day
that has already happened: *what was due on it, and what became of each of it?* — the tasks due in the
day's journals, of either kind, and list tasks whose due date was the day. It is the fourth task listing
and, unlike the three above it, applies **no status exclusion**. Its selection,
`select_tasks_due_on_past_day` (core_shared `past_day.py`), drops only a task on an **archived** list and a
list task whose due journal is **cancelled** (undated while it stays so); a journal-only task in a
cancelled journal stays, its lapse being the news.

**The absent status filter is the method.** `find_upcoming_tasks` and `count_not_done_tasks_by_due_journal`
both filter `status = NOT_DONE`, because a finished commitment is neither upcoming nor live. Here a
finished commitment is the answer — *done* and *cancelled* are two of the three resolutions a past day can
report — so `TaskRepository.find_tasks_due_on_day` is a **sibling** query rather than a widening of
either. Widening one would falsify a contract its own callers depend on, and the single most likely way to
write this query wrong is to copy its neighbour's `WHERE` clause whole; a mutation check pins that.

**The status is current and is never reconstructed.** Nothing replays `field_history` to rebuild what was
true at the end of the day being summarised. The consequence is deliberate: a past-day summary regenerated
after a lapsed task was finally completed describes it as **done**. That is the honest answer to "what
became of this" and, more decisively, it is what the user already sees on the journal — a summary
insisting the commitment was still outstanding would be the surface contradicting the product. It is
stated in the port, the read service, the input field and the prompt, and the prompt tells the *model* so
too, because a model reading "done" beside a past date and not told otherwise will narrate the user
finishing it on the day.

**The day arrives as journal ids and a date, not as a journal window** — the one place this listing's shape differs from
the upcoming window's, and the reason is which journals a day *has*. `DailySummaryInputAssembler` selects
them by **overlap** (`event_date_range_end >= day_start AND event_date_range_start <= day_end`), so a
three-day trip that began on Sunday is one of Tuesday's journals and the summary describes it as such. A
window over `journals.event_date_range_start`, which is what `find_upcoming_tasks` takes, would answer for
a quietly different set than the prompt goes on to name. The date is for list tasks due on it, so a day
with no journals is still read (`due_journal_id = ANY(:ids) OR due_date = :day`), and the assembler's guard
stays purely about *which day it is*. A past day with fewer than two journals is not summarised, so that
read is discarded there — one small per-user statement, accepted.

**Only the due anchor qualifies**, as on the journal listing's counter. A journal a task was created in or
merely mentions did not have it due, and the creating anchor is nearly always in the past — a read
consulting it would attribute half a user's commitments to whatever day they were first written down. A
task retargeted off the day is absent for the same reason, and retargeting is exactly what leaves the old
due journal behind as an *intermediate* link, which is the shape that would catch a read consulting the
wrong table.

**Everything else is `_assemble`, reused whole**: the batched journal, cancellation and contact reads, the
lapse derivation and the one-read-per-collection guarantee. The lapse is not an exclusion here but part of
the answer — *how* an unfinished commitment lapsed is what the summary reports, and the two causes are
worded apart because "the day went by" and "the meeting was called off" ask the user for different things.
Ordering is the query's — due-journal start, then task id, the day's own sequence, with the tasks due by
date last (`NULLS LAST`), since a date has no time of day — and is not re-sorted
in the service, because a second ordering could disagree with the first.

**Its guard and the upcoming window's are exclusive**, which is what keeps a task out of two sections of
one prompt: `summary_date < today` reaches this listing, `summary_date == today` reaches that one, and a
future day reaches neither. Both halves of "which day is it" are injectable here from the start rather
than added by review, for the reason the paragraph above gives.

### Daily summary invalidation (what makes a day stale)

A day's summary is cached, so something has to say when it stops describing the day. That is
`SummaryInvalidationConsumer` (group `summary-invalidation`) and
`DailySummaryInvalidationService`, and the rule they apply is **lazy**: an event marks the row
`PENDING` and never generates. The next read of that day pays for one regeneration, so four changes
in a row cost one, and a user acting on the dashboard never has the prose change underneath them.

**An invalidation that overtakes a read is absorbed by that read.** A generation whose inputs changed
while it ran is refused at persist (`invalidated_at` moved) and the row is left `PENDING`.
`DailySummaryService.get_or_generate` then generates again from current inputs, up to three attempts,
before it answers — so the dashboard's one read per load ends with a summary rather than a card stuck
on "Generating..." until the next load (#1483). Invalidations themselves still never generate.

**A journal is stale on every day it overlaps, not on its start date.** The day's journals are
selected by overlap (above), so a Friday-to-Sunday trip is part of three summaries and a change to it
makes three stale — expressed as a *span*, and applied as one range `UPDATE` that touches only rows
that already exist. The days are local, resolved through `journal_date`/`local_date` in the user's
configured timezone, never UTC's date.

**What makes a day stale, and what deliberately does not:**

| Change | Days | Why |
|---|---|---|
| `JournalCreated` / `JournalUpdated` | The journal's span, **plus the span it left** when its dates moved; and **today** when either span reaches today's briefing (from the week's last day back to `OVERDUE_DASHBOARD_DAYS` after it ended) and a not-done task is due in it, when either span surfaces an unarchived list associated with it, or — whatever its own days — when an open task due in it sits on a list another journal surfaces | The day a journal moved off keeps counters that still include it. Today's briefing names the journal each task is due in and each list is for, so a rename, cancellation or move changes it; cancelling a distant due journal leaves its task undated, and so on its list's line. An inbound Google change that publishes nothing asks the same question (`invalidate_days_of_journal`) |
| `JournalDeleted` | The span carried **on the event** | The row is gone by the time a consumer runs, so nothing else can answer |
| `JournalTypeAdded` / `JournalTypeRemoved` | The journal's span | `event_count` is derived from types, and removing EVENT takes the journal off the agenda |
| `ContactSummaryRefreshRequested` **with a `journal_id`** | That journal's span | Attaching or detaching a contact publishes only this, and the summary's contact names and count come from exactly those rows |
| Journal **tag** events | None | `AgendaEntry` carries no tags and the prompt renders none — checked, and pinned by a negative test, because the dashboard's agenda *card* does show them (**W15**) |
| `TaskCreated` / `TaskUpdated` / `TaskDueJournalRetargeted` / `TaskJournalLinksRepointed` / `TaskListMembershipChanged` | The **due** journal's span up to today if it is under way; its span if it is behind the user; else **today** if it starts inside the week ahead. A **list** task read for the event also marks **today** while it is on the briefing: a due date from `OVERDUE_DASHBOARD_DAYS` overdue to the week's last day, or a due journal that ended no more than that long ago — and a due date behind the user marks **its own day**. **Both sides** of a change: a due-date edit's `(old, new)` pair marks the days of the date it left as well as the one it gained, and a task that was on a list before a membership change counts as a list task, so leaving a list while overdue (and so lapsing) marks today. A task on a list its journal **surfaces** (`TodaysBriefingReach`: the journal starts by the week's last day and has not ended) marks **today** too, whatever its own date, as does one leaving such a list or a list since deleted. A due journal the event names that has since been deleted, as a merge deletes the one it absorbs, marks **today**: nothing left can say the task was not on the briefing through it | The current day's prompt lists the Tasks card's tasks; a past day's lists what was due in *its* journals and list tasks due on its date. A retarget names two journals and so marks both days, and a re-dated or de-listed task leaves the briefings that named it |
| `TaskDeleted` | **Today** | The payload is deliberately minimal and the row is gone, so no day can be resolved. A past day that named the task keeps doing so — a recorded limitation |
| `TaskJournalLinksRemoved` with a `due_journal_id` pair | **Today** | A journal delete took a list task's due anchor, so the task leaves today's briefing; the row that would place it is gone. The journal's own days come from `JournalDeleted` |
| `TaskListUpdated` changing `name` or `archived_at` (`TASK_LIST_DATED_TASK_FIELDS`) | The days of every **dated** task on the list, read by `TaskRepository.find_dated_tasks_on_list` (any status, owner-scoped), with its due journals in one batch: **today** while an open task is on the briefing, and each task's **past** due day or due journal span whatever its status | A task line names its list, and an archived list's tasks are on no summary. A done or cancelled task is never on today's briefing (`not_done=False` drops that half). An `icon` change is never rendered, so it marks nothing |
| `TaskListUpdated` changing `associated_journal_id`, or `name` / `archived_at` on an associated list | **Today**: always when an association is removed or swapped, or the list is archived; when the journal surfaces its lists for one added, unarchived or renamed | The association puts the list's undated tasks on today's briefing. What takes the line away is not tested against the journal's days, because the event is read after the fact and the journal may have moved since. Not the journal's own days: no past-day summary names an undated task. Reordering a list publishes nothing and marks nothing |
| `TaskJournalLinked` / `TaskJournalUnlinked` | None | A task's intermediate journals are on the read model and never rendered |
| `ImportantDateAdded` | **Today**, for each user whose week the date falls in | `update_contact` re-adds every date on every contact save, so without the window test a phone-number edit would cost an AI call for a birthday six months away |
| `ImportantDateDeleted`, or `ContactUpdated` carrying an `important_dates` count pair | **Today**, unconditionally | No row is left to test the window against. The count pair is the *only* announcement that a date was removed |

The first four rows are the four defects ITER18-004 Phase 4f recorded against the handler that used
to do this inside `SearchIndexerConsumer`; the fifth is the one it predicted and which, checked,
is not a defect.

**Whose today?** The contact's owner's. Every contact and important-date event names the owner in
`event_data.user_id`, and only the owner's summary can mention their contact, so that one user's
today is resolved in their timezone and marked. An event naming no owner marks nothing and logs a
warning: whose day it is cannot be guessed, and marking every user's would be a guess.

### The journal delete guard

A journal-only task — one on no task list — can never exist without both of its journal anchors, so the
[specification](../product-specifications/home-dashboard-and-tasks-product-specification.md#deletion)
**blocks** deleting a journal that is such a task's creating or due journal — whatever that task's
status, because a done task's link to the journal it was created in is part of the record. Deleting a
journal a task merely *mentions* stays permitted; the intermediate link row cascades away with the
journal.

**A task on a list never blocks** ([Task Lists → Journal
changes](../product-specifications/task-lists-and-navigation-product-specification.md#journal-changes)).
It loses its link to the journal instead, and one due there becomes undated. So the guard's query reads
only journal-only tasks (`t.task_list_id IS NULL`, which is also what keeps its inner joins correct:
`ck_tasks_journal_only_has_both_anchors` guarantees such a task both anchors), and the list tasks are
handled by the delete's other half:

- **`TaskJournalDeletionService`** (tasks domain, injected into `JournalService` by `JournalProvider`,
  the delete's counterpart of `TaskJournalMergeService`) calls
  `TaskAnchorRepository.detach_list_tasks_from_journal`, which locks the list tasks linked to the
  journal in any role, deletes their intermediate links to it and nulls their anchors on it, reporting a
  `TaskJournalDetachment` per task. The service publishes one **`TaskJournalLinksRemoved`** per task —
  `changed_fields` in the merge's vocabulary, every pair `(deleted, None)` — which the history
  projection writes through `_project_task_updated`. Journal-only tasks' mentions keep the silent
  cascade.
- **A list associated with the journal survives, unassociated** (ITER21-005 Phase 2a). The same
  service's `unassociate_lists` calls `TaskListRepository.unassociate_journal`, which clears
  `associated_journal_id` on every one of the journal owner's lists naming it — archived ones too,
  a system write that bypasses the read-only rule — and publishes one **`TaskListUpdated`**
  `{associated_journal_id: (deleted, null)}` per list, with the deleter's provenance. The preview's
  `JournalDeletePreview.lists_losing_association` counts them (not yet serialised by REST or MCP).
  `task_lists.associated_journal_id` is `ON DELETE RESTRICT`, so a path that forgot fails.
- **Lock order: journal → list tasks → lists.** The detach locks the journal `FOR UPDATE` and then its
  linked list tasks; the lists are updated last, locked first in `id` order — the order list
  creation and reordering take (`_LOCK_OWNER_LISTS`) — so the delete cannot cross one of those. A
  task write takes its task and then its list `FOR SHARE`, so it never holds a task the delete wants
  while waiting for a list the delete holds (`TestATaskWriteQueuesBehindTheDelete`, which deadlocks
  under a lists-first order). A move, a
  removal, a reorder of the list's tasks (`reorder_task`, `reorder_list_tasks`) and a list delete take
  the list before its tasks, so one of those on a list associated with the journal, over a task linked
  to it, can still meet the delete in a deadlock, which PostgreSQL resolves by aborting one side
  (`40P01`; the delete's retry is for `IntegrityError` only, so the caller sees an error). No single
  order avoids both kinds of writer: the task writes are the frequent kind, and the overlap needs one
  user acting on a list while deleting its journal. Accepted, as `_lock_journals` accepts its creation
  window; a merge has the same window.
- **Order:** guard → savepoint(detach → events → unassociate → events → `DELETE`). A refused delete detaches nothing; a failed
  `DELETE` rolls the detach and its outbox rows back with it, and the `IntegrityError` retry re-runs the
  guard and then the detach, so a list task that linked to the journal mid-delete is detached rather
  than causing a 500. The anchors stay `ON DELETE RESTRICT` as that backstop — `SET NULL` would trip the
  journal-only CHECK and publish nothing.
- **The preview** (`JournalService.preview_delete` → REST `GET /api/journals/{id}/delete-preview`, MCP
  `preview_journal_delete`) counts the same rows with the same predicate
  (`count_list_tasks_linked_to_journal`), so the confirmation states exactly what the delete does. MCP
  `delete_journal` reports the number it removed as `list_tasks_unlinked`; REST stays `204`.

The database already refuses these deletes on its own (both anchors are `ON DELETE RESTRICT`). The guard
exists because a constraint name is not something a user or an agent can act on:
`JournalService.delete_journal` calls `TaskAnchorRepository.find_tasks_anchored_to_journal` and raises
`JournalHasAnchoredTasksError` (409, matching the journal domain's `RouteInUseError`) naming each
blocking task and the journal it can be actioned from.

Four decisions are worth knowing before changing it:

- **The rule is pure and lives in the journal domain**
  (`core_shared/core_shared/models/journals/task_anchor.py`). Which roles block, and which anchor
  supplies the *action journal* — the due journal, or the creating journal when the due journal is the
  one being deleted — are decided there, not in SQL, so both are unit-testable. Keeping `BlockingTask`
  in the journal package also keeps `core_shared.models.tasks` free of any journal import, so the task
  read models still to come cannot create a cycle between two eagerly re-exporting packages.
- **The query is not owner-scoped**, uniquely among task reads. It stands in for a foreign-key check, so
  a row it filtered away would return as the raw `IntegrityError` the guard replaces. The delete path is
  itself unscoped, so nothing new is exposed.
- **`task_anchor_repo` is a required keyword-only argument** to `JournalService`, not another optional
  collaborator: an absent guard would let a delete leave the model in a state the specification says is
  impossible. Keyword-only so existing positional construction sites still compile while the type checker
  names every one that must supply it.
- **`SqlTaskAnchorRepository` is provided by `JournalProvider`**, not `TaskProvider`, even though the
  port and adapter belong to the tasks domain. Dishka validates the whole graph at construction, so
  taking the dependency the other way would force every container registering one provider to register
  the other. The adapter needs only the connection, so `JournalProvider` stays self-sufficient.

**The refusal reaches both surfaces as data, from one builder.** The specification requires the same
failure over REST and MCP, "so an agent can resolve them without going through the UI" — which means
ids rather than a sentence to parse. `JournalHasAnchoredTasksError` therefore overrides
`DomainError.error_meta()` (see [API Design → Structured Error
Detail](api-design.md#structured-error-detail-errorsmeta)), serialising each blocker through
`blocking_task_payload` in `task_anchor.py`:

| Surface | Where it lands |
|---|---|
| `DELETE /api/journals/{id}` | 409, JSON:API `errors[0].meta` — `journal_id` plus `blocking_tasks` |
| MCP `delete_journal` | tool payload with `code: "JOURNAL_HAS_ANCHORED_TASKS"` and the same two keys |

Each blocker carries `task_id`, `text`, `status`, `blocking_roles` (`creating` and/or `due`) and the
`action_journal_id` **and** `action_journal_title` — id *and* title, so a client renders the link and
follows it without a second request. The prose message stays in `detail`/`message` alongside it: the
payload is for the client, the sentence is for the person.

Two placements are load-bearing and each has a test that fails without it. The serialiser is
**one function** rather than one per surface, because two surfaces disagreeing about the same failure
is the failure mode worth designing out; and the MCP decorator's `except JournalHasAnchoredTasksError`
sits **above** its `JournalDomainError` catch-all, which would otherwise flatten the refusal back to
its message.

The guard is check-then-act, so `delete_journal` also wraps the delete **in a SAVEPOINT**: an
`IntegrityError` re-runs the guard and raises the same explanatory error for a task inserted in the
window, and re-raises untouched when the re-check comes back empty, so an unrelated constraint is never
reported as a task conflict. The savepoint is load-bearing rather than defensive — a failed statement
poisons its transaction, so without it PostgreSQL would refuse the re-read and the caller would get an
aborted transaction instead of an explanation.

`CancelledRecurrenceTidier` catches the error when a cancelled calendar recurrence would delete an
upcoming occurrence — exactly the profile of a task's due journal — and leaves it marked cancelled
instead. Cancellation is the escape hatch the guard steers users toward, and a user's commitment outranks
a sync tidy-up. **The same holds for a list task**, which the guard no longer refuses for: the tidier's
`_is_protected` keeps any continuation `preview_delete` reports a list-task link on, so a calendar sync
never undates a task the user put there (user decision, ITER21-001 Phase 16). **And for a list
associated with the journal** (ITER21-005 Phase 2b): a continuation whose preview reports
`lists_losing_association > 0` is kept too, since the delete would leave the list unassociated where a
cancelled journal's lists wait for it to be un-cancelled. It locks the journal row
(`SqlJournalEventLinkRepository.lock_journal`) before counting and holds it through the delete, so a link
or an association committed after the count waits on its foreign key instead of being undone by a delete
that found none.

Journal **merge** is deliberately not guarded: it deletes the absorbed journal through
`JournalRepository.delete` directly, and blocking it would break the calendar-sync workflows the journals
specification depends on. Re-pointing task links through a merge is ITER18-002 Phase 3; it needs no
list-task case, because the re-point's `CASE` leaves a NULL anchor NULL and its referencing query
already includes mention-only tasks (pinned for list tasks in
`test_journal_merge_task_links_integration.py`). **Lists associated with the absorbed journal follow the
survivor** (ITER21-005 Phase 2c): step 0's second call, `TaskJournalMergeService.repoint_list_associations`,
runs right after the task re-point — under the journal locks it took, and after its task locks, the
order a delete takes — and calls `TaskListRepository.reassociate_journal`, moving every one of the
owner's lists, archived ones too, and publishing one `TaskListUpdated`
`{associated_journal_id: (absorbed, survivor)}` per list with the merger's provenance, ahead of the
merge's own journal events. The hand-built paths (MCP merge tool, inbound duplicate merge) share
`journal_merge_service_on`.

### A contact merge carries the task's people

A contact merge had the *opposite* failure to the journal delete guard's, and it is the more
instructive one because nothing failed. `task_contacts.contact_id` is `ON DELETE CASCADE` — right for
deleting a contact, silently wrong for merging one — and `ContactMergeService.merge_contacts` ends by
deleting the absorbed contact. So a merge destroyed every task link that person held: a task that
referenced them ended up referencing nobody, with no error anywhere. It survived thirty-one phases
across two iterations (ITER18-006 Phase 1 closes it).

**The general lesson, which outlives this fix: a merge is a list of tables, and every new table
referencing the merged entity is a line somebody has to remember to add.** `task_contacts` arrived two
iterations after the rest of that list. Nothing in the schema, the tests or the type checker notices
the omission, because a cascade is not an error.

The shape mirrors the journal merge's re-point exactly, one layer at a time:

- `ContactMergeService` calls `TaskContactMergeService.repoint_contact_links(...)` — step **0**, its
  first write, and inside the merge's existing unit of work, so a failed merge leaves the links as
  they were. The contacts domain does not construct task events, for the reason the journal domain
  does not.
- `TaskContactRepository.repoint_contact_links` (`SqlTaskContactRepository`) runs **two** statements,
  and the order is the design: delete the absorbed contact's link where the task already holds the
  survivor's, so the re-point cannot violate `PRIMARY KEY (task_id, contact_id)` — `ON CONFLICT`
  cannot rescue an `UPDATE` — then re-point what is left. Both carry `RETURNING`, joined back to
  `tasks` for the owner id the event needs and the merge never read.
- Both contacts are taken `FOR UPDATE` in **ascending id order** first. Inserting a task link takes
  `FOR KEY SHARE` on the contact row to hold its own foreign key, and `FOR UPDATE` is the weakest mode
  conflicting with it: without the lock a concurrent `link_contact` could attach to the absorbed
  contact after the re-point and before the delete, and the cascade would take that link — the same
  defect through a narrower window. Ascending id rather than source-then-survivor so two merges of the
  same pair in opposite directions queue instead of deadlocking.
  **The sort is worthless without the step-0 placement**, which is the half worth remembering: every
  other re-point in the merge writes the survivor's id into a table referencing `contacts`, taking
  `FOR KEY SHARE` on the survivor's row to validate the foreign key. Run after them, two merges into
  one survivor would both hold `KEY SHARE` and both ask for `FOR UPDATE` — a deadlock rather than a
  queue. This is why the journal re-point is also the first write in `merge_journals`.
- The port returns `list[TaskContactRepointing]` in task-id order, and `TaskContactMergeService`
  publishes one **`TaskUpdated`** per summary. The pair of facts is asymmetric: every reported task
  lost the absorbed contact's link, so that departure is implicit, and what varies is whether it
  *gained* the survivor's — it did not when it already had one and the duplicate was collapsed.

**It reuses `TaskUpdated` where the journal merge got its own type**, and the difference is what each
merge changes. A journal merge moves *anchors*, which no other write does, and can delete links; a
contact merge only changes which people a task references, which is exactly what a link and an unlink
already change — so its rows land under the same `contact:{id}` keys, and a merge's removal reads as
the same kind of line as a person's. The cost is real and stated in the event's docstring: the payload
does not say *which* merge moved the task, where `TaskJournalLinksRepointed` names both journals.

`SqlTaskContactRepository` is provided by **`ContactProvider`**, not `TaskProvider`, for the reason
`SqlTaskAnchorRepository` is provided by `JournalProvider`: Dishka validates the whole graph at
construction, and taking the dependency the other way would force every container registering one
provider to register the other.

**The records those links had already written move too** (ITER18-006 Phase 2), and they need a
second statement because they are addressed by a different column.
`FieldHistoryRepository.repoint_entity_history` finds a contact's own rows by `entity_id`; a
person's record of a task is an `entity_type='task'` row that names them only in its field name, so
`repoint_contact_task_history` matches `contact:{absorbed}` and rewrites it to `contact:{survivor}`.
It is called from the merge beside the other history re-point, and lives on the history port rather
than a tasks one because that domain already owns the read half — the contact aggregation predicate
selects a person's task records by that same field name.

**Leaving them would have been the destructive choice.** `field_history` has no foreign key to
`contacts`, so a merge does not delete these rows, it strands them: nothing raises, and no query can
reach them again once the id in their field name is gone. That is the failure mode this whole
sub-iteration is about — the link half was a cascade nobody saw, and the history half is a row
nobody can read — and it is why the merge specification's *non-destructive history* is satisfied by
rewriting rather than by leaving well alone.

**One row is deliberately left where the projection puts it.** The `TaskUpdated` above names the
absorbed contact leaving, and is projected *after* the merge commits, so no statement inside the
merge can reach it. It stays: a task's own history reads every field name filed against it, so that
row is the task's record of who it used to reference, and moving it onto the survivor would render
as a removal beside the arrival from the same merge. The rewrite therefore runs inside the merge
transaction and the later row is out of its scope by design, not by omission.

### Incomplete Outdoor Activities Review (read projection)

The incomplete review is a **pure read projection** over existing tables — no new journal state, no
"incomplete" column. It is composed of three parts:

- **Facts repository** (`IncompleteOutdoorActivityRepository` port +
  `SqlIncompleteOutdoorActivityRepository` adapter): one user-scoped query anchored on
  `journal_outdoor_activity_data`, LEFT JOINing each outdoor subtype table (1:1 on `journal_id`, so no
  fan-out) plus PARTICIPANT and abseil-pitch counts, returning per-journal `OutdoorActivityFacts`.
- **Pure rule evaluator** (`evaluate_incompleteness` in
  `core_shared/core_shared/models/journals/incomplete_outdoor_activity.py`): applies the three product
  rules — *no attributes set* (a present subtype row whose own fillable fields are all unset; fields
  are derived from the subtype dataclasses via `fillable_fields`, so fieldless subtypes are exempt by
  construction and a subtype gaining a column self-maintains), *missing template*
  (`abseiling_data.template_id IS NULL`), and *no participants* (non-bushwalking-only journals with
  zero PARTICIPANT contacts). Rules live in Python, not SQL, so they are unit-testable without a
  database.
- **Read service** (`IncompleteOutdoorActivityService`): fetches facts, filters out journals in the
  dismissal store above (`list_dismissed_journal_ids`), evaluates the rules, and returns entries
  newest-first. Read-only — no `@transactional`, controllers/MCP consume it directly (exposure ships
  in the ITER16-002 REST/MCP phase).

A guard test (`backend/tests/unit/journal/test_incomplete_projection_registry.py`) keeps the
registry, the facts dataclass, and the generated SQL SELECT list aligned with the subtype models.

## Key Architectural Principles

1. **Domain Isolation**: Each domain is self-contained with its own entities, services, and adapters
2. **Dependency Inversion**: Domains define ports (interfaces), adapters implement them
3. **Single Responsibility**: Each adapter has a single, well-defined responsibility
4. **Cross-Domain Operations**: Handled explicitly in the sync domain
5. **API Separation**: REST and MCP adapters are separate from domain logic

## Related Documents

- [Architecture Overview](../architecture.md) - High-level system architecture and navigation
- [Database Design](./database-design.md) - Detailed database schema and data layer
- [API Design](./api-design.md) - REST and MCP API implementation patterns
- [Frontend Design](./frontend-design.md) - Component patterns and UI guidelines
- [Testing Strategy](./testing-strategy.md) - Comprehensive testing patterns
- [Technology Stack](./technology-stack.md) - Technology choices and implementation details
- [Deployment Guide](./deployment-guide.md) - Infrastructure and deployment configuration
