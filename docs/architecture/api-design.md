# API Design - Lifecontour

This document provides comprehensive API design patterns for both REST and MCP interfaces.

## FastAPI REST API Guidelines (Infrastructure Layer)

### Controller Structure (Adapters)

- **Controllers are Adapters**: Convert HTTP requests to application commands
- **Dependency Injection**: Inject application use cases, not domain entities
- **Pydantic Models**: Use for HTTP input/output validation only
- **Error Translation**: Convert domain exceptions to HTTP responses
- **No Business Logic**: Controllers only handle HTTP concerns
- **JSON API Compliance**: Follow specification for response format

### Proper Layering

- **HTTP Layer**: FastAPI controllers, Pydantic models, HTTP status codes
- **Application Layer**: Use case classes injected into controllers
- **Domain Layer**: Pure Python, no HTTP/FastAPI dependencies
- **Infrastructure Layer**: Database adapters, external API clients

## Input Validation Guidelines

### Pydantic Model Patterns

- Use `BaseModel` for all request/response models
- Add `@validator` decorators for custom validation
- Use `Optional` for nullable fields
- Include clear error messages in validators
- Use `EmailStr` for email validation
- Set sensible defaults for optional fields

## CORS and Proxy Guidelines

### FastAPI CORS Setup

- Use `CORSMiddleware` for cross-origin requests
- Configure allowed origins from environment variables
- Enable credentials for authenticated requests
- Set appropriate headers for nginx proxy compatibility
- Allow common development origins (localhost)

## MCP (Model Context Protocol) Guidelines

### FastMCP 4 Implementation

- **Framework**: Use FastMCP 4 (PrefectHQ/fastmcp, built on the MCP Python SDK v2) instead of the SDK directly
- **Documentation**: Reference https://gofastmcp.com/llms.txt for AI-optimized patterns
- **Integration**: Follow https://gofastmcp.com/deployment/asgi.md for FastAPI integration
- **Protocol eras**: The endpoint serves the sessionless `2026-07-28` protocol and the older session handshake side by side (see [MCP Setup → Protocol Versions](../mcp-setup.md#protocol-versions)). Tools must not depend on session state or server-initiated requests (sampling, elicitation, roots) — the sessionless era has neither
- **SDK field names**: MCP protocol models use snake_case Python fields (`input_schema`, `read_only_hint`); the camelCase names are only their wire aliases. The test suite turns fastmcp's camelCase compatibility bridge off, so a camelCase attribute read fails

### Tool Structure

- Use `@mcp.tool` decorator on async functions
- Define clear function names and docstrings
- Use Pydantic `Field` with `Annotated` for parameter descriptions
- Don't rely on `StrictBool` or other `Strict*` types: fastmcp validates arguments with `strict=False`, which overrides them, so `"true"` arrives as `True`. For a boolean that confirms an action, use `JsonBool` from `app/mcp/shared/arguments.py`, which refuses anything but a JSON `true`/`false`
- Return **one Pydantic response model** — see [Response Format](#response-format)
- Refuse by raising `MCPErrors.*`, never by returning an error payload — see [Errors](#errors)
- Provide AI-friendly responses with context and summaries
- Declare behaviour annotations — see below; a tool without them fails CI

### Tool Annotations (required)

Every tool must tell a client how it behaves, via the four MCP hints
`readOnlyHint`, `destructiveHint`, `idempotentHint` and `openWorldHint`. They
are what a client uses to decide whether a call needs confirmation, whether a
retry is safe, and whether it reaches outside this system. All four are
optional to FastMCP and default to *unset*, which a client has to read as
"assume the worst" — so declaring them is not optional here.

Rather than repeat four booleans per tool, cite one of the presets in
`app/mcp/shared/annotations.py`:

| Preset | readOnly | destructive | idempotent | openWorld | Use for |
|---|---|---|---|---|---|
| `READ_ONLY` | ✅ | ❌ | ✅ | ❌ | reads of our own data |
| `READ_ONLY_EXTERNAL` | ✅ | ❌ | ✅ | ✅ | reads answered by a third party |
| `ADDITIVE_WRITE` | ❌ | ❌ | ❌ | ❌ | creates and toggles — a second call adds again |
| `IDEMPOTENT_WRITE` | ❌ | ❌ | ✅ | ❌ | updates and links — a second call changes nothing |
| `DESTRUCTIVE_WRITE` | ❌ | ✅ | ✅ | ❌ | deletes, merges, unlinks |
| `EXTERNAL_ADDITIVE_WRITE` | ❌ | ❌ | ❌ | ✅ | writes that land in a third-party system |

Pick by what the tool *does*, not what it is called: `toggle_contact_favourite`
is an `ADDITIVE_WRITE`, despite the innocuous name, because a second call undoes
the first. If nothing fits, build a fresh set with `mcp_tool_annotations()`,
whose four arguments are all required.

**AI generation counts as reading.** A tool that produces an AI summary —
`get_daily_summary` today — calls a model and caches what comes back, but is
annotated `READ_ONLY_EXTERNAL`, not as a write. The hints describe the world the
*caller* reasons about, and the cache is not part of it: asking for a summary
gets a summary, and asking again gets the same one. Annotating it as a write
would make a client confirm before what the user experiences as a read. It stays
open-world, because a model is still involved.

Apply the preset with whichever registration pattern the domain uses:

```python
# Module-level tool registered via mcp.add_tool() — journals, series, tasks
@tool(annotations=IDEMPOTENT_WRITE)
@mcp_unified_error_handler("update_task", "task")
async def update_task(...) -> TaskMCP: ...

# Closure registered inside register_*_tools() — contacts, integrations
@mcp.tool(annotations=DESTRUCTIVE_WRITE)
@mcp_unified_error_handler("delete_contact_tag", "tag")
async def delete_contact_tag(...) -> ContactActionResponse: ...
```

`tests/unit/mcp/test_tool_annotations.py` enforces this against the assembled
server, so it covers both patterns. Adding a tool that removes data also means
adding it to that test's `DESTRUCTIVE_TOOLS` list — deliberately manual, so a
destructive tool cannot be introduced without someone saying so.

### Domain-Based Organization

- Organize tools by domain: `app/mcp/domains/{domain}/tools.py`
- Split a domain that outgrows one module into a `tools/` package with one module per area, each with its own `register_{area}_tools(mcp)` that `register_{domain}_tools` calls. The journal domain works this way: `app/mcp/domains/journals/tools/` has `journals.py`, `journal_entries.py`, `search.py`, `activities.py`, `calendars.py` and so on, with helpers more than one area needs in `_shared.py`
- Keep tools as adapters: argument parsing and validation, a call to a service or repository in `app/core`, and the response. SQL and domain rules belong in `app/core`, where the REST controllers can reach them too, not in the tool module
- When REST and MCP report the same thing, read it once in `app/core` and let each surface only render it. A journal's payload works this way: `JournalEnrichmentService` reads its types, type data, contacts (with names), tags, series and calendars, and `types_for` gives many journals' types in one query; `JournalExternalLinkService` reads its external links. REST renders the enrichment with `JournalConverter.to_enriched_resource` (`app/api/journals/converters.py`) and MCP with `JournalConverter.to_enriched_response` (`app/mcp/domains/journals/converters.py`), so the two cannot disagree about what a journal holds
- The search index trails the database, so a search tool may use it to decide what matches but reads what an agent acts on from the database: `search_contacts` and `global_search` read contacts' relationships through `ContactRelationshipService.get_named_relationships`
- Separate schemas: `app/mcp/domains/{domain}/schemas.py`
- Register domain tools in main server: `register_{domain}_tools(mcp)`
- Allow future domain expansion (journal, calendar, photos)

### Response Format

A tool's return annotation is its contract. fastmcp derives the tool's
`outputSchema` from it and sends the returned model as `structuredContent`,
with the same JSON as a text block for clients that ignore structured
content. The schema is the only description of the result a client gets:
fastmcp strips `Returns:` sections from tool descriptions, so put what an
agent needs to read the answer in the model's docstring and its fields'
`Field(description=...)`, not in the tool's docstring.

- Return exactly **one** response model from the domain's `schemas.py` — never
  `str`, a list, a dict, an `Optional` or a union. fastmcp wraps those in a
  `{"result": ...}` envelope that tells a client nothing about the fields. A
  list goes in a field of a list-response model, and "maybe nothing" is a
  nullable field (`get_daily_summary` answers `{"data": <summary> | null}`)
- Use domain enums for closed sets (`TaskStatus`, `IntegrationStatus`), so the
  schema lists the values
- Define the model at module level and import it at runtime, not under
  `TYPE_CHECKING`: fastmcp must be able to resolve the annotation
- Include contextual summaries for AI understanding
- Provide clear error messages with helpful context
- Use consistent field naming across all tools
- Add metadata like IDs, tags, and relationship information

`tests/unit/mcp/test_tool_output_schemas.py` enforces this against the
assembled server: a tool that publishes no `outputSchema`, or a wrapped one,
fails it.

### Errors

A tool refuses by **raising** — `raise MCPErrors.not_found("Tag", tag_id)` —
and `mcp_unified_error_handler` (`app/mcp/shared/decorators.py`) does the same
for the domain errors a service raises. Both are an `MCPToolError`, a fastmcp
`ToolError`, which reaches the client as an `isError: true` result. Returning
an error payload instead would answer a refusal as a success, in a shape its
`outputSchema` does not describe.

The error's text is a JSON payload — `error`, `message`, and whatever context
the refusal carries for an agent to act on: `field` on a validation error,
`code` (`PRECONDITION_FAILED`, `JOURNAL_HAS_ANCHORED_TASKS`, …) where REST
sends the same code, `current_version` on a stale `expected_version`. Use the
factories in `app/mcp/shared/response_builders.py` (`error`, `validation`,
`not_found`, `internal`) so every tool's refusals share that shape.

In integration tests, `call_mcp_tool` fails on a refusal and
`call_mcp_tool_error` (`tests/integration/mcp/http_helpers.py`) asserts one
and returns its payload.

### Authentication Integration

- Share OAuth session authentication with REST API
- Use `SessionAuthMiddleware` for MCP endpoint protection
- Validate session data: `id`, `email`, `name`, `provider`
- Provide user context to tools via request state

### Server Configuration

- Mount MCP server as sub-application in FastAPI
- Use configurable mount path (default: `/mcp-server`)
- Enable/disable via `MCP_ENABLED` environment variable
- Include in application health checks
- Use Streamable HTTP transport for web compatibility

## Conditional Writes (`ETag` / `If-Match`)

The critical update paths support optimistic concurrency, so a second writer
cannot silently overwrite a first writer's edit. It is **opt-in**: a client that
states no precondition writes exactly as it always has.

### The version token

An entity-tag is a truncated SHA-256 of `"<type>:<id>:<updated_at>"`, computed
by `resource_etag()` in `core_shared/core_shared/etag.py`. There is no version
column — every write already bumps `updated_at`. The type and id are folded in
because `now()` is the *transaction* timestamp: rows written together share an
`updated_at` to the microsecond, and a tag over the timestamp alone would
collide across them.

### REST

| Route | Behaviour |
|---|---|
| `GET /api/journals/{id}`, `GET /api/contacts/{id}` | Return an `ETag` response header |
| `PUT`/`PATCH /api/journals/{id}`, `PUT /api/contacts/{id}` | Honour `If-Match`, and stamp the new `ETag` on the 200 |
| Writes to a contact's rows: `PATCH /api/contacts/{id}/fields/{field}`; `POST .../methods`, `DELETE .../methods/{method_id}`, `PATCH .../methods/{method_id}/fields/{field}`; the same three for `addresses`; `PATCH .../notes/{note_id}/fields/{field}`; `POST .../important-dates`, `PUT`/`DELETE .../important-dates/{date_id}`; `POST .../tags`, `DELETE .../tags/{tag_id}`; `POST .../favourite` | Honour `If-Match` against the **contact's** tag, and stamp the contact's new `ETag` on the response — including a `204` |
| Writes to a journal's rows: `POST /api/journals/{id}/types`, `DELETE .../types/{type}`, `PUT .../types/{type}/data`; `POST .../relationships/contacts`, `PATCH`/`DELETE .../relationships/contacts/{contact_id}/{type}`; `POST .../relationships/tags`, `DELETE .../relationships/tags/{tag_id}` | Honour `If-Match` against the **journal's** tag, and stamp the journal's new `ETag` on the response |

A write to one of an aggregate's rows is guarded by the aggregate's tag, not
one of its own: the tag covers the whole aggregate (below), so a client holding the
contact's tag can guard a write to any row the contact renders. The cost is
that two concurrent edits to *different* rows of one contact conflict, which a
client resolves exactly as any other 412 — re-read and re-apply.

**Which version a write answers with.** A route whose body is the re-read
contact stamps the tag from that same read, so the tag never names a version
newer than the body; the contact row is read before its child rows, so under
READ COMMITTED the body can only be the newer of the two, and the worst that
does is refuse the client's next conditional write. A route with no such body
— a field edit, a `204` — stamps the version its own write committed, captured
inside its unit of work (`Versioned`, `backend/app/shared/versioned.py`). It is
never re-read after the commit: that read could already include somebody
else's change, and a client handed its tag would overwrite the change without
having seen it.

`test_subresource_preconditions.py` checks the table against the app's routes:
a new write under `/api/contacts/{contact_id}` fails until it is guarded or
exempted with its reason; `test_journal_subresource_preconditions.py` does the
same for every write naming a journal. The exemptions are writes to resources
outside the aggregate's version (contact relationships and summary; journal
routes, series membership and outdoor-activity dismissals), whole-aggregate
deletes, and merges, which lock both aggregates under their own protocol.

`If-Match` semantics: absent means write unconditionally; `*` means the resource
need only exist; a list matches if any tag does. Weak tags (`W/"..."`) compare
equal to strong ones, because every tag this system mints is strong and a weak
one can only be a strong tag that a compressing proxy weakened in transit. An
**empty** `If-Match` matches nothing and is refused — the caller asked for a
guarded write, and answering 200 to a guarantee that was never checked is worse.

A failed precondition is `412 Precondition Failed` with code
`PRECONDITION_FAILED` and a `meta.current_etag` to retry with, published in the
OpenAPI schema as `PreconditionFailedErrorResponse`. Nothing is written.

`ETag` is **not** a CORS-safelisted response header, so the CORS middleware
exposes it explicitly (`expose_headers=["ETag"]` in `backend/app/main.py`).
Without that, browser JavaScript at an allowed origin could not read the tag and
so could not send it back in `If-Match`. The `If-Match` *request* header needs
no entry of its own — `allow_headers=["*"]` already covers it. The deployed
frontend reaches the API through the same-origin Next.js `/api` proxy and is
unaffected either way; this is for the origins that call the API directly.

`If-None-Match` / `304 Not Modified` on reads is deliberately **not** supported:
this is conflict detection, not caching.

### Web client

The web UI sends `If-Match` on every contact and journal write the backend
guards (`frontend/src/lib/api/conditional-request.ts`, `aggregate-write.ts`).
The exempt writes above — whole-aggregate deletes and merges among them — go
without one, as they do from every client.

- **Where the tag lives.** The contact and journal detail queries cache a
  `Versioned { resource, etag }` envelope, so the body and the tag a refetch
  brings are replaced together; `select` hands components the bare resource.
  Every write stores the tag its response carries — a `204` and a field
  `PATCH` included — and optimistic updates never touch it.
- **One aggregate, one queue.** The tag is the aggregate's, so two quick edits
  to one contact sent in parallel would refuse each other. Every write to an
  aggregate shares a TanStack Query mutation `scope` (`contact:<id>`,
  `journal:<id>`), which runs them one at a time; each reads the tag inside its
  `mutationFn`, so it sends the one the previous write returned.
- **No tag, no precondition.** A write made where the aggregate's detail has
  not been read — a list or search card, or a journal re-parenting a child it
  has not opened — goes out unconditionally, exactly as before. Fetching a tag
  just to send it would guard nothing: that read is already the latest version.
- **A 412** is handled once, by a global `MutationCache.onError`
  (`frontend/src/lib/write-conflicts.ts`): it re-reads the aggregate, names the
  parts of it that changed, and opens a dialog offering **Keep mine** (re-apply
  the same mutation against the fresh tag) or **Use theirs**. The dialog names
  the record rather than the field, since the conflicting change may have been
  to a different row. A write queued behind the refused one runs after the
  re-read, with the fresh tag.

**`428 Precondition Required` is not used.** `If-Match` stays optional for every
client, the UI included: the UI deliberately writes unconditionally where it
holds no tag (above), MCP carries the version as `expected_version` rather
than a header, and other REST clients rely on unconditional writes working as
they always have. Requiring the header would refuse those writes and protect
nothing the UI does not already guard.

### MCP

Tools have no headers, so the same token travels as data: reads report
`version`, and `update_journal_entry` / `update_contact` accept
`expected_version`. Both tools hand the service only the fields they were
given, as a patch applied to the row read under its lock, so even without
`expected_version` they cannot overwrite a field they did not name — the
precondition is for a client that wants to be refused when *anything* changed
since its read. A conflict comes back as an error payload with
`code: PRECONDITION_FAILED` and `current_version` — named to match
`expected_version` rather than REST's `ETag` — so a model can re-read, re-apply
and retry rather than treating it as a server fault.

### Where the check lives

In the **service layer**, never the controller, so both surfaces share one
implementation (`guard_aggregate_write`, `backend/app/shared/preconditions.py`).
Controllers pass the caller's precondition through untouched.

**Every write to an aggregate starts with the guard, with or without a
precondition.** It takes the aggregate's row lock, refuses a row that is gone
(404, before any 412 — a refusal never invents a version), and only then
compares the tag. The lock is not just for the comparison: an unconditional
read-modify-write races too, and taking the parent's lock first is what keeps
every writer in the same lock order. The contact's locking read is
owner-scoped, so a 412 never reveals the version of somebody else's contact.

The comparison reads the row with `SELECT updated_at ... FOR UPDATE` inside the
write's unit of work. An unlocked read would leave a lost-update window under
READ COMMITTED — two callers can both see the version they expected before
either writes — so the lock is what turns the check into a guarantee. It also
runs **before anything is written**, including the find-or-create of tag rows,
so a refusal leaves nothing behind.

### The tag covers the whole aggregate

A read of a journal returns more than the `journals` row: its types,
type-specific data, tags and contact relationships all appear in the
representation the tag is minted from. A write to any of those child tables
therefore **touches the parent row** (`touch_journal`,
`backend/app/core/journal/adapters/sql/journal_touch.py`), so the tag moves with
anything a client would see.

Without that, a conditional write would be accepted despite a concurrent change
it was meant to catch — and the MCP composite update *replaces* types, tags and
relationships under the caller's precondition, so the change would be clobbered
rather than merely missed.

`now()` is the transaction timestamp, so touching a journal the same transaction
already wrote costs nothing and lands on the same value. **When adding a new
write path for journal child data, touch the parent** or that path becomes a
hole in the guarantee — including bulk rewrites no caller names journal-by-journal,
like merging or deleting a tag, which touch every journal holding it *before* the
assignments stop pointing there.

**Where the aggregate stops.** The tag tracks the journal's own rows and its
*child* rows — types, type-specific data, tag assignments, contact
relationships — whenever they are written by the application's own write paths,
whether a user or an MCP client drove them.

It deliberately does **not** track two things.

*Referenced entities a read merely embeds.* Renaming or recolouring a journal
tag changes the tag resource, not the journals carrying it, and bumping every
one of them would turn a single rename into a mass update. A client that needs
to detect that has the tag's own resource to watch. Assignment changes are a
different matter and are tracked, because they change which tags a journal has.

*Changes applied by an inbound integration sync* — Google Calendar writing
`journal_calendar_info`, or Immich writing the album link that carries a
journal's `PHOTO_ALBUM` type. This one is a genuine trade-off rather than a
definitional line, and it goes this way because **`journals.updated_at` is also
the merge-protection signal**: both integrations decide whether the user edited
a journal since the last sync by comparing it against the link's anchor
(`_has_local_edits`, `_merge_fields_with_protection`), and Immich deliberately
holds the anchor back while a journal is protected. Writing `updated_at` from
inside a sync mixes "the user changed this" with "the sync changed this" and
moves one side of that comparison from within the sync itself — risking silent
loss of a user's edits, which is a far worse failure than the missed detection
it would buy.

The cost is stated plainly: a conditional write will **not** notice a
concurrent inbound sync. Fixing that properly means giving merge protection its
own column so `updated_at` is free to be purely a version, which is a migration
and a change to both integrations — worth doing, but not here.

**Lock ordering matters.** Every write takes the journal's lock first — through
`guard_journal_write`, conditional or not — and then writes child rows. A child write that touched the parent afterwards
would take the same two locks in the opposite order, and PostgreSQL would break
the resulting cycle by aborting one transaction with a deadlock — which
`@transactional` does not retry. So every child-write path takes the parent lock
**up front** (`guard_journal_write`, `lock_journal`, or the touch itself where
it is unconditional), and all writers queue instead of deadlocking.

**Inbound contact syncs take the same path, in the same order.** An inbound
`contact.updated` — and a `contact.created` reconciled onto an existing contact
by email — builds the contact to save inside `modify_contact`, from the contact
as read under its lock: the fields outside the sync's scope, archived values
and unsynced tags come from that read, so a local edit committed before the
event is kept rather than written back (#1735). Locks come **contact first,
then the sync link**, which is the order a contact merge takes them in (both
contacts, then it repoints their links); the old link-first order deadlocked
against a merge. The link is peeked unlocked to find the contact, then re-read
under its lock and must still name it; a contact merged away in between fails
the event as transient, and its redelivery resolves the link onto the
survivor.

**Inbound journal syncs merge under the journal's lock too.** An inbound
`journal_event.updated` merges the calendar's fields with protection, and builds
the journal to save, inside `modify_journal`, from the journal as read under
its lock: the protection check compares *that* read's `updated_at` against the
link's anchor, so a local edit committed while the event was in flight is seen
and kept (#1813). A sync that changes nothing on its earlier, unlocked read
skips without locking. Writing nothing cannot revert anything, and it keeps a
no-op sync off the journal's lock, which would otherwise come ahead of the
series locks. A split adoption takes those locks first. A journal merged away
between the two reads fails the event, and its redelivery is skipped as merged.

**Lock modes are the aggregate's choice.** Contacts lock `FOR UPDATE`. Journals
lock `FOR NO KEY UPDATE` — the mode a plain `UPDATE` of the row takes anyway —
because a task link holds `FOR KEY SHARE` on the journal it anchors to, and an
ordinary journal edit must never wait behind somebody retargeting a task into
it; `FOR NO KEY UPDATE` still queues journal writers behind each other and
behind a merge's `FOR UPDATE`. A transaction must not take the guard and then
`FOR UPDATE` on the same row: two doing so at once deadlock on the upgrade. The
journal merge takes `FOR UPDATE` directly and never goes through the guard.

**Hierarchy changes queue on a lock of their own.** A write locks only its own
journal, but validating a new parent reads the journals above it, unlocked —
so two overlapping re-parents ("A under B", "B under A") would each see an
acyclic tree and commit a cycle between them. `_validate_hierarchy` first takes
`lock_hierarchy(user_id)`, a transaction-scoped advisory lock per owner, so the
second waits and then validates against the first's committed parent. A
hierarchy never spans two owners, so one owner's lock is enough.

## Error Handling Guidelines

### JSON API Error Format

- Use `errors` array with structured error objects
- Include `status`, `title`, and `detail` fields
- Add `source` pointer for validation errors
- Map HTTP status codes to appropriate error types
- Log unexpected errors for debugging

### Another User's Entity Is a 404

An owned entity (journal, task, contact, …) that belongs to another user answers exactly as a
missing one does: **404, never 403**, with an error body that names nothing about the row, and a
write against it changes nothing. A 403 would confirm that the id exists. This holds on every
by-id route, including child-row routes (a contact's methods, a journal's tags) and the *second*
id of a two-id write (a merge source, a relationship's other end).

The rule is enforced in SQL by the owner-scoped repositories (see
[Domain Architecture](domain-architecture.md)). It is proven per aggregate by a cross-user
isolation suite whose coverage guard fails when a new by-id route lacks an ownership test:
`backend/tests/integration/api/test_journal_ownership.py` (journals and journal tags) and
`test_contact_ownership.py` (contacts and their methods, addresses, notes, important dates, tags,
relationships, summary, history, avatar and merge; and the contact tag routes under
`/api/tags`). MCP tools follow the same rule: another user's
contact gets exactly the payload a missing id gets, proven by
`backend/tests/integration/mcp/test_mcp_contact_ownership.py`, whose guard requires every tool with
a contact-id argument to be in its tables or exempted in `COVERED_ELSEWHERE` with a reason. See
[Testing Strategy → Cross-User Isolation Suites](testing-strategy.md#cross-user-isolation-suites).

### Structured Error Detail (`errors[].meta`)

Most refusals are fully expressed by their prose — a caller told "journal 4 not
found" has everything it can act on. A few are not: a refusal that names *other*
rows the caller now has to go and deal with leaves it parsing English for ids.

Those errors override `DomainError.error_meta()` (`core_shared/core_shared/exceptions.py`),
returning a dict of plain JSON types. `create_domain_error_response` renders it
as the JSON:API error object's `meta`, and the MCP tool decorator renders the
same dict as the failure payload's context — **one builder, two surfaces**, so a
refusal cannot describe itself differently depending on who asked.

Conventions:

- **Opt-in.** The base implementation returns `None`, which `exclude_none=True`
  drops, so an error that adds nothing keeps exactly the body it has today.
- **Alongside the prose, never instead of it.** `detail` still carries the
  explanation a person reads; `meta` is what a client builds links from.
- **Plain JSON only.** Neither surface applies an encoder that knows about enums
  or dataclasses, so the conversion happens in the builder rather than twice.
- **Both an id and a label** for anything the caller is expected to link to, so
  it can render the link and follow it without a second request.

Two errors use it today, for the two different reasons a refusal outgrows its
prose.

`JournalHasAnchoredTasksError` names **other rows the caller must deal with**:
`DELETE /api/journals/{id}` answers 409 with code `JOURNAL_HAS_ANCHORED_TASKS`
and a `meta.blocking_tasks` list giving each blocking task's id, text, status
and blocking roles, plus the id and title of the journal it can be actioned
from. Only tasks with no list block: a task on a list loses its link to the
journal instead, and `GET /api/journals/{id}/delete-preview` answers beforehand
with a `journal-delete-previews` resource whose `list_tasks_losing_link` counts
them (404 for a missing or another user's journal, as the delete does). The MCP
pair is `preview_journal_delete` and `delete_journal`'s `list_tasks_unlinked`.

`TaskValidationError` names **the field the refusal is about**: every task
write can answer 400 with code `TASK_VALIDATION_ERROR` and `meta.field`. The
name is in the message too — these read `"{field}: ..."` — but a form deciding
which input to mark from an English prefix breaks silently the first time the
wording changes. One code covering several fields is what makes this necessary:
a refusal a client can place from the code alone (`TASK_DUE_JOURNAL_NOT_FUTURE`,
`TASK_DUE_DATE_IN_PAST`, `TASK_JOURNAL_IS_ANCHOR`) needs no meta and has none.
`TASK_DUE_DATE_IN_PAST` (400) refuses a list task's due date before today in the
user's timezone, naming both days; `POST /api/task-lists/{list_id}/tasks` and the
`create_task` MCP tool raise it (see *[List-task dates and overdue derivation](./domain-architecture.md#list-task-dates-and-overdue-derivation)*).
`TASK_LIST_CHANGED` (409) refuses a list membership write — a reorder naming a
task and the neighbour it should follow, or a removal — when, once the list's
lock is held, either task has closed or left the list. A plain edit locks only
its own task, so this can happen however carefully the caller checked first; the
client re-reads the list and retries. It is mapped ahead of the first endpoint
that can raise it — `POST /api/tasks/{task_id}/reorder` and the
`reorder_list_tasks` MCP tool since ITER21-001 Phase 25, the move and the
removal since Phases 26 and 27. `DELETE /api/task-lists/{list_id}` and
`delete_task_list` answer it too (`TaskListBusyError`, ITER21-001 Phase 29) when
another request holds the list at the moment the delete removes it — the delete
takes the list without waiting, because waiting there could deadlock; see *Tasks on a list* in
[`database-design.md`](./database-design.md).

`TaskAnchorJournalNotFoundError` names **which journal anchor was refused**:
a create or retarget can answer 404 with code `TASK_ANCHOR_JOURNAL_NOT_FOUND`
and `meta.anchor` (`"creating"` or `"due"`), so a form that lets the user pick
both journals can mark the right one. The journal id is deliberately not in the
meta: the role is the same whether the journal is absent or another user's, so
the two stay indistinguishable. MCP carries the same `anchor` beside its
`"Not found"` message.

### FastAPI Exception Handling

- Create custom exception handlers for common errors
- Use `HTTPException` for API errors
- Return JSON API compliant error responses
- Handle Pydantic validation errors gracefully
- Provide meaningful error messages for users

## Pagination Guidelines

### JSON API Pagination

- Use `page` and `limit` query parameters
- Include `meta` object with total count and page info
- Provide `links` object with navigation URLs
- Calculate `offset` from page and limit
- Handle edge cases (empty results, invalid pages)
- Use generic types for reusable pagination responses

### Implementation Pattern

- Create reusable pagination models with Pydantic
- Build pagination links dynamically from base URL
- Return both data and metadata in responses
- Use consistent parameter names across endpoints
- Validate page and limit parameters

## Incomplete Outdoor Activities Review Endpoints

The incomplete outdoor activities review (outdoor logbook) is exposed as a
journal sub-resource projection keyed by journal id:

| Verb + path | Purpose | Status |
|---|---|---|
| `GET /api/journals/incomplete-outdoor-activities` | List flagged journals with per-entry `reasons` (`no_attributes`, `missing_template`, `no_participants`), `subtypes`, `event_date_range`, and `dismissed`. Only activities that have already started are listed (one beginning after end-of-today in the user's timezone is a plan, not a gap). `?include_dismissed=true` also returns dismissed journals (flagged `dismissed: true`) so the UI can offer un-dismiss; by default they are excluded | 200 |
| `POST /api/journals/incomplete-outdoor-activities/{journal_id}/dismiss` | Dismiss a journal from the review (provenance recorded as `ui`) | 200; 404 unknown/not-owned |
| `POST /api/journals/incomplete-outdoor-activities/{journal_id}/undismiss` | Restore a journal to the review | 200 (idempotent no-op with `was_dismissed: false` when never dismissed); 404 unknown/not-owned |

Conventions this surface pins down:

- **Action-verb POSTs** mirror the existing `POST /review-items/{id}/dismiss`
  precedent rather than introducing a second style (e.g. `DELETE .../dismissal`).
- **Idempotent undismiss:** 404 is reserved for "journal doesn't exist or isn't
  yours" (checked before the write, so unknown ids never surface as FK errors);
  un-dismissing a never-dismissed journal is a 200 no-op, observable via the
  `was_dismissed` attribute.
- **Unpaginated by design:** the review is a bounded advisory list computed by
  rule evaluation over a single facts query; repo-level limit/offset does not
  apply. The Pagination Guidelines above apply to stored collections, not this
  projection.
- **Transactions:** the controllers pass the request-scoped `AsyncConnection`
  into the `@transactional` dismissal service, which owns the commit —
  controllers never open transactions.

## Outdoor Dashboard Endpoint

The outdoor logbook dashboard is a read-only aggregate over the user's outdoor
activity journals, exposed as a **singleton JSON:API resource**:

| Verb + path | Purpose | Status |
|---|---|---|
| `GET /api/journals/outdoor-dashboard` | The four dashboard sections in one call: `upcoming_activities` (next 30 days, soonest first, capped at 10, outdoor + `OUTDOOR_PLANNING`), `checked_out_gear` (open checkouts, longest out first), `activity_totals` (counts by journal type over rolling 30/365-day windows), and `templates_done` (unique templates referenced by abseiling activities, grouped by template type with per-template done-counts and `template_id` for linking) | 200 |

Conventions this surface pins down:

- **Singleton resource:** resource type `outdoor-dashboards` with the resource
  id set to the user's id (the daily-summary precedent for aggregates that are
  projections keyed by user, not stored entities).
- **Server-side "now":** the endpoint takes no date parameters — the upcoming
  and totals windows are anchored on "today" in the user's configured timezone
  (UTC fallback), matching the dashboard service's anchoring rules.
- **Read-only:** no transaction is opened anywhere on this path; the controller
  awaits the four service reads sequentially on the request-scoped connection.
- The matching MCP tool is `get_outdoor_dashboard` (documented in its
  docstring, per the MCP documentation convention).

## Home Dashboard Endpoint

The home page is a read-only aggregate over the user's day — the daily summary,
today's agenda, tasks due this week and upcoming contact dates — exposed as a
**singleton JSON:API resource**:

| Verb + path | Purpose | Status |
|---|---|---|
| `GET /api/home-dashboard` | The four dashboard sections in one call: `summary`, `agenda`, `tasks` and `upcoming_dates`, each in a status envelope. No date parameters; every window is anchored on today in the user's timezone, reported in `meta.anchor` | 200 (always, including when a section could not be read); 401 unauthenticated |

Conventions this surface pins down, several of them the specification's rulings
rather than this API's taste:

- **Singleton resource:** type `home-dashboards`, id set to the user's id.
  JSON:API has no singleton concept and requires an `id` on every resource
  object, so a projection keyed by user has exactly one honest id. Same
  reasoning as `outdoor-dashboards` and the daily summary.
- **A top-level `/api/home-dashboard`, not `/api/journals/…`.** The outdoor
  dashboard is journal-scoped; this one reads across journals, tasks, contacts
  and the summary. Named `home-dashboard` rather than `dashboard` so the path,
  the resource type and `HomeDashboardService` name the same thing.
- **Per-section status is *in* `data`, because it cannot be anywhere else.** The
  specification requires a document's top level to hold "at least one of `data`,
  `errors`, `meta`" and forbids `data` and `errors` from coexisting, so "three
  sections and a failure in the fourth" has no representation as an error
  document. Each section is therefore
  `{ "status": "ready" | "unavailable", "data": … }`:
  - `ready` — the section was read. An **empty** payload is a real answer
    ("nothing scheduled today") and renders as one line, not an error.
  - `unavailable` — it could not be read, and `data` is `null` so an empty day
    and a failed read can never be confused.

  The response stays **200**: the request succeeded, and the client renders the
  sections it has. Nested objects inside `attributes` are explicitly allowed
  ("attributes can hold any valid JSON value, including complex objects").
- **The anchor travels in `meta`, not `attributes`:**
  `meta.anchor = { "date": "…", "timezone": "…" }`. `attributes` is information
  about the resource; which day was read, and in whose zone, is information about
  how the answer was computed — the same call `GET /api/tasks/upcoming` makes
  with `meta.window`, and present even when every section is empty. A
  purpose-built meta model is used rather than the shared `JsonApiMeta`, whose
  fields are the pagination ones a singleton does not have. Clients should label
  the page from `meta.anchor.date` rather than re-deriving "today" in the
  browser's zone, which can differ from the configured one.
- **The `summary` section is a pure read of today's daily summary.** It returns
  the same `journal_daily_summaries` row `GET /api/journals/daily-summary/{date}`
  serves, read through `JournalDailySummaryRepository` rather than
  `DailySummaryService.get_or_generate` — that path commits a row and then calls
  an AI model, and a dashboard load must not write. (`GET
  /api/journals/daily-summary/{date}` itself, and MCP `get_daily_summary`,
  regenerate today's summary on read when it was not generated today in the
  user's timezone; that rule is the service's, so neither surface has logic of
  its own for it.) Which of the five stored statuses the page can show is the
  section's own decision:

  | Stored status | Section `status` | `data.state` |
  |---|---|---|
  | no row (including AI not configured) | `unavailable` | — |
  | `failed` | `unavailable` | — |
  | `disabled` (a past or future day below the two-journal threshold; today is always eligible) | `unavailable` | — |
  | `pending` | `ready` | `generating` |
  | `generating` | `ready` | `generating` |
  | `generated`, generated today in the user's timezone | `ready` | `generated` |
  | `generated`, but not generated today (stale) | `ready` | `generating` |

  A summary section has no *empty* state — it is not a list — so `unavailable`
  covers both "could not be read" and "there is none today", which the page
  renders as one quiet line either way. `pending` folds into `generating`
  because to a reader waiting for words, queued and in-flight are the same
  condition, and a **stale** generated row folds the same way: the
  specification's freshness rule says today's summary must have been generated
  today in the user's timezone, so yesterday evening's prose is withheld this
  morning rather than served. The dashboard judges that from the row's
  `generated_at` and never writes — so **nothing on this path moves a journal
  daily summary out of `generating`**: only the daily-summary endpoints (and the
  MCP tool) generate, and this one does not call them. The dashboard's client
  closes that gap itself (ITER18-005 Phase 8): once per mount of the card
  and anchor day, when the first settled read of today has no prose, the summary
  card calls `GET /api/journals/daily-summary/{date}` — the read that regenerates
  a missing, invalidated or stale summary — and reads this endpoint back when
  that answer carries a row.
  It reads and never forces, and a later read of the same day (a task tick's
  refetch, say) never triggers it again, so a summary is not regenerated
  underneath a reader acting on the page. Any other client that renders
  `generating` needs the same read, or the regeneration action.
  The payload is
  `{state, summary_text, journal_count, event_count, contact_count,
  mood_average}`: `summary_text` comes from the entity's `get_display_text`, so
  it is `null` unless the summary is generated and prose from a superseded
  generation never reaches a client. The four counters are the row's own and are
  carried in both states; `mood_average` is out of ten and `null` on a day
  nothing was rated. The section is **read-only** — no links, no action fields.
  Regeneration is `POST /api/journals/daily-summary/{date}/regenerate`, and the
  date it needs is `meta.anchor.date`, which is present even when the section is
  not.
- **The `agenda` section is the user's local day, read in one query — with
  tomorrow beneath it, read the same way.** Its payload is
  `{entries: [...], tomorrow: {date, entries: [...]}}`, and an **empty list is a
  real answer** — nothing is scheduled today — which is why the section stays
  `ready` rather than reporting `unavailable`. An entry is
  `{journal_id, title, is_all_day, starts_at, ends_at, start_time, end_time,
  timezone, location, calendar_color, is_cancelled, tags[], participants[]}`.

  | Rule | What it means on the wire |
  |---|---|
  | Which journals | Journals with a `journal_calendar_info` row — the EVENT type — belonging to the acting user. A journal without one is a note about the day, not something on it. |
  | Which day | `local_day_window(anchor, tz)`: local midnight to the final microsecond of the local day. A large-offset zone's day spans two UTC dates, and the whole of it is returned. |
  | Overlap, not containment (timed events) | Matched on `event_date_range_end >= start AND event_date_range_start <= end`, so a multi-day trip running through today is on today's agenda. |
  | All-day events are matched by **date** | They happen on a date and have no meaningful instants, and the two writers disagree about which instant means that date — the Google worker stores midnight UTC with no event timezone, the app stores midnight in the browser's zone and records it. So the bounds are read back in the zone they were written in, `AT TIME ZONE COALESCE(jci.timezone, 'UTC')`, and compared as dates against `meta.anchor.date`. Matching them by instant put every synced holiday a day early for users west of UTC. |
  | Order | Every all-day entry first, then timed ones ascending by `starts_at`, ties broken on `journal_id`. Applied in the service, not in SQL. |
  | Two time representations | `starts_at`/`ends_at` are the journal's stored instants — the ordering key, and the only way to see that an entry began before today. `start_time`/`end_time` are the calendar info's clock values, `null` for an all-day event. |
  | …and the zone they are in | `timezone` is the IANA zone `start_time`/`end_time` are expressed in — the **event's**, not the reader's, since migration 0045 derives them `AT TIME ZONE jci.timezone`. Render the clock values against it rather than against `meta.anchor.timezone`; `null` means UTC. Without it a 09:00 New York meeting on a Sydney reader's agenda reads as a morning event that sorts into their evening. The journals API sends the same field beside the same two values. |
  | Cancellation | Returned **flagged**, never filtered: the specification requires a cancelled event to be shown clearly marked, and a surface cannot mark an entry it was never sent. |
  | Participants | Contacts linked as `PARTICIPANT` **or** `INVITEE` — both ways of being at an event, and the type the Google worker writes synced attendees as. `MENTION` and `ABOUT` are people the journal is about and are not attendees. |
  | Tomorrow | `tomorrow` is **always present on a ready agenda** and rides in this payload rather than behind a second request, so the page stays one round trip. It is a *day*, `{date, entries}`: `date` is the local day after `meta.anchor.date`, in the anchor's zone — label the disclosure from it, not from the browser's clock — and `entries` are in exactly today's form and order, so one renderer serves both. It is the same query run for the next local day (all-day events matched against that date, timed ones by overlap), which is why a multi-day event running through tonight is on **both** lists. The collapsed count is `entries.length`; the list is not capped, so no separate count is sent. Cancelled entries are flagged there as here, and they count. |

  Tags and participants are aggregated in `LATERAL` sub-selects so each day is
  **one statement whatever it holds** — two for the section; an integration test
  counts them for both days, because an N+1 is functionally invisible.
- **The `tasks` section reuses the upcoming-window listing; it has no query of
  its own.** Its payload is `{window: {start_date, end_date, days_ahead}, total,
  tasks: [...]}` — the same three-part shape the upcoming dates carry, over the
  same `UpcomingWindow` — and an **empty list is a real answer**: nothing is due
  this week, which the card renders as a good outcome rather than an error. A row
  is `{task_id, text, due_journal: {id, title, date}, days_away, contacts: [...]}`,
  and a contact is `{contact_id, name, photo_url}`.

  | Rule | What it means on the wire |
  |---|---|
  | Which tasks | Exactly what `GET /api/tasks/upcoming` returns for the default window: not-done tasks dated between today and seven days ahead, both ends inclusive — by a due journal, which may be **under way** (started, not ended) when the task is due today, or by a list task's due date — plus **overdue** list tasks for seven days after their date passed, listed first, oldest first, plus undated list tasks surfaced by their list's associated journal while it is coming up or under way. One listing serves the endpoint, MCP `list_upcoming_tasks`, the daily summary's inputs and this section, so four surfaces cannot disagree about what is coming up. |
  | Which window | Today to seven days ahead, anchored on `meta.anchor.date`. The same `UpcomingWindow` the `upcoming_dates` section is built from — the specification requires the two evidence columns to cover the same week, and one window type is what makes that structural rather than coincidental. |
  | What is absent | Done, cancelled and **lapsed** tasks, undated list tasks no list journal surfaces, every task on an archived list, and an overdue list task more than seven days past its date (it stays open on its list). Inside a *forward* window the only lapse that can bite is a **cancelled due journal**; a date-passed one is behind the window by construction. The excluded task is still on its own journals, where a lapsed task is meant to be found again: hidden here, not lost. |
  | The relative chip | `days_away` counts from the window's first day, `0` meaning today, and the window's first day *is* `meta.anchor.date` — so the chip's `Today` and the page's own header cannot disagree. A task due in a journal under way is `0`, though its `due_journal.date` is the day that journal started. Sent rather than derived, because subtracting dates in the browser's zone can land a day out near midnight. |
  | The due journal | Nested, not flattened: `id` and `title` for the "Due in *journal*" link, and `date` already resolved in the user's zone. No `cancelled` flag, because a cancelled due journal lapses its task and a lapsed task is not here. |
  | What a row does *not* carry | No `status`, `lapsed`, `lapse_reason`, creating journal or intermediate journals. The first three are constant for every row this section can hold — those are its entry conditions — and a constant on the wire invites a surface to branch on it; the journals are material no dashboard row draws. The single read and the journal listing carry all of them, and this is deliberately less than `TaskReadResource` rather than a subset that drifted. |
  | Flag, icon, list, overdue | Each row carries `flagged`, `icon` (a `TaskIcon` key or `null`), `task_list` (`{id, name, icon, archived}` or `null`) and `overdue`. `task_list` names the list a list task is on and is `null` for a journal-only task; `overdue` marks a list task past its date, whose `days_away` is then negative. `due_journal` is `null` for a list task dated by its own due date. |
  | Surfaced list tasks | `surfacing_journal` (`{id, title, date}` or `null`) names the journal whose association put an undated list task on the card. Such a row is placed on that journal's first day (`0` once it has started), sends `due_journal: null`, and follows the day's dated rows, list by list in each list's order; the card draws one row per list. `null` on every other row. Today's briefing gives each such list one line. |
  | The cap | **None on the server.** The whole window travels with `total`, and the card renders five of it, so the show-more reveals the remainder without a second request and can name a count larger than the rows on screen. `total` equals `tasks.length` and is named because that is what the show-more displays. |
  | Round trips | The listing's own — one statement for the tasks and a batched read per link collection — invariant in the number of tasks. An integration test counts the whole request at one task and at six. |

  The section is handed the zone and the instant the projection already
  resolved, so the page reads `user_settings` **once** for all four sections and
  every window is as at one moment. `TaskReadService` takes no `today`: it
  derives the day from that pair, which is the pair the anchor came from.

- **The `upcoming_dates` section is the same seven days the tasks cover, ranked
  by inferred contact importance.** Its payload is
  `{window: {start_date, end_date, days_ahead}, total, dates: [...]}`, and an
  **empty list is a real answer** — nothing is coming up — which is why the
  section stays `ready`. A row is
  `{contact_id, contact_name, photo_url, date_type, custom_date_type_name,
  occurs_on, days_away, years, observed_for_leap_day}`.

  | Rule | What it means on the wire |
  |---|---|
  | Which dates | Every `contact_important_dates` row whose stored month and day fall in the window once resolved. **Every `date_type` participates** — precision alone decides whether a date recurs, so a `year`-precision row never appears whatever its type, and no type filter exists to disagree with that rule. |
  | Which window | Today to seven days ahead, **both ends inclusive**, anchored on `meta.anchor.date`. Literally the same `UpcomingWindow` the tasks section and `GET /api/tasks/upcoming` are built from, so the two evidence columns cannot disagree about which week it is. |
  | Resolved, not stored | `occurs_on` is the day the date falls on **this** time round — a birthday recorded in 1991 comes back on this year's day — and `days_away` counts from the window's first day, `0` meaning today. Both are sent rather than left to be derived: subtracting dates in the browser's zone can disagree with the day the server windowed on. |
  | The derived count | `years` is the age or anniversary count where the precision allows one, and **`null` where it does not** — the date was recorded without a year, or with a year *after* the occurrence, and a negative age is not an age. `0` is a real count. A surface renders the bare type when it is null (**W31**). |
  | 29 February | Observed on **28 February** in a year that has no 29th, with `observed_for_leap_day` set so the substitution is visible rather than looking like a quietly different date. Dropping the date instead would hide a birthday in three years out of four from a section whose only job is to give notice. |
  | Order | Occurrence date ascending, then **contact importance descending**, then contact and date row for stability. Importance breaks ties *within* a day and never reorders the days. |
  | What importance is | The favourite flag, then the recent journal count, then the recent activity count — `CONTACT_IMPORTANCE_ORDER`, the same signals and precedence the MeiliSearch contact ranking rules derive from, read through `ContactImportanceRepository` rather than out of the index, so the section still ranks with search down. |
  | …and what is *not* on the wire | Those signals are **deliberately absent** from the payload. The specification requires importance to stay inferred and unconfigured: there is no field for a user to set and none for a surface to show, and publishing the numbers would invite one. |
  | The cap | **None on the server.** The whole window travels with `total`, and the card renders three of it (ITER18-004 open decision 3), so a show-more reveals the remainder without a second request and can name a count larger than the rows on screen. `total` equals `dates.length` and is named because that is what the show-more displays. |

  Two statements: one candidate query, one batched importance read — and one for
  an empty window, since the signals read short-circuits on an empty batch. The
  recurrence is **not** in SQL: the database is asked only which stored
  `(month, day)` pairs could land in the window, passed as two parallel integer
  arrays through a multi-argument `unnest`, and `resolve_occurrence` decides what
  actually does. The candidate pairs include `(2, 29)` whenever the window covers
  a 28 February that is not itself a leap day, or a leap-day birthday would never
  be fetched to be observed.
- **Sections embed denormalised refs; there is no compound document.**
  `relationships` + `included` is the specification's way to serve related
  resources in one round trip, and it was the live alternative here. It cannot
  carry a section's `status` (a relationship's `data` is resource identifiers
  only), and it has nowhere for the per-context material sections hold — all-day
  ordering, a relative due chip, a resolved occurrence date and its days-away —
  which belongs to no referenced resource. So sections embed journal, task and
  contact refs in their attributes, as `TaskReadAttributes` already does.
- **Read-only:** no transaction is opened on this path. Each section is read
  inside its own `savepoint(connection)` so a failed query rolls back to the
  savepoint instead of aborting the transaction and taking the remaining
  sections down with it; the sections are read sequentially because a request
  holds a single `AsyncConnection`.
- **No *composite* MCP tool, deliberately.** An agent composes the same view from
  the daily-summary tool, journal browsing, the task listing tools
  (`list_upcoming_tasks`) and the contacts tools
  (`list_upcoming_important_dates`), so nothing on this surface is UI-only.
  Recorded in the service and endpoint docstrings. The per-section tools are not
  an exception to this: each is a capability in its own right, and each landed in
  the same phase as the section it mirrors.
- Member names are snake_case, as everywhere else in this API; JSON:API's
  camelCase preference is on its non-normative Recommendations page.

## Outdoor Logbook Basemap Tiles (Outbound)

The outdoor-logbook PDF renders each activity's GPX track over a basemap. Basemap
tiles are fetched through a **swappable tile-source port** (`TileSource` in
`app/core/journal/models/tile_source.py`) so the concrete source can change without
the renderer changing.

The default adapter, `OsmTileSource`
(`app/core/journal/adapters/http/osm_tile_source.py`), fetches **OpenStreetMap
standard tiles** — the same source the in-app `GPXTrackMap.tsx` uses. Because PDF
export is a **batch** operation that may render many tracks at once, the adapter is
batch-safe per OSM's tile-usage policy:

- **On-disk cache** keyed by `z/x/y`, so a tile shared across entries or zoom levels
  is fetched only once (cache dir: `LOGBOOK_TILE_CACHE_DIR`).
- **Throttle** pacing network fetches to ≈2 tiles/second
  (`LOGBOOK_TILE_THROTTLE_PER_SECOND`); cache hits skip the throttle.
- **Valid User-Agent** on every request (`LOGBOOK_TILE_USER_AGENT`), as OSM requires.
- **Clean failure:** any HTTP/connection failure raises the typed `TileFetchError`
  and leaves the cache untouched, so the renderer can fall back to a plain background
  rather than failing the export.

Swappability: a keyed topo provider can be substituted later by pointing
`LOGBOOK_TILE_BASE_URL` at another `{z}/{x}/{y}` endpoint or providing an alternative
`TileSource` implementation in the `JournalProvider` DI binding. The tile source is
registered at **APP scope** so its cache and throttle are shared across the whole
export batch and across requests.

### Composing the map image

`GpxMapRenderer` (`app/core/journal/services/gpx_map_renderer.py`, also APP scope)
turns an entry's GPX routes into the PNG the PDF embeds. Because tile fetching is
asynchronous while `LogbookPdfRenderer` is synchronous, the images are composed
first and handed to `render(data, map_images=…)` as a mapping keyed by journal id —
an entry absent from that mapping simply gets no map:

```python
export_data = await data_service.get_logbook_data(...)
map_images = await map_renderer.build_map_images(export_data.entries)
pdf_bytes = renderer.render(export_data, map_images=map_images)
```

- **One map per entry.** All of an entry's routes are drawn on a single image whose
  bounding box fits every track, plus padding. Child activities get their own maps.
- **Bounded tile cost.** `utils/slippy_map.py` picks the closest zoom (capped at 17)
  whose tile grid still contains the whole track, within **2×2 tiles**, so one map
  costs at most **4** tile fetches however long the track is. There is deliberately
  no separate per-export budget: with the ≈2 tiles/second throttle, a cold-cache
  export costs roughly 2 s per mapped entry (≈100 s for 50 of them), and the
  on-disk cache removes that cost for tiles shared between entries or repeat
  exports.
- **Attribution is drawn onto the image**, bottom-right, on a light plate so it
  stays legible over dark map detail. It comes from the port's `attribution`
  property, so swapping the provider swaps the credit.
- **Degrade, never fail.** A tile that cannot be fetched, cannot be decoded, or
  arrives at the wrong size discards the whole basemap and the track is plotted on
  a plain background instead — half a basemap reads as a rendering bug, and a
  wrongly-sized tile is worse than none: the grid is laid out on 256px offsets, so
  a substituted provider's 512px retina tiles would leave the basemap misaligned
  against the track drawn over it. Fetching stops at the first failure rather than
  hammering a struggling tile server. A route whose GPX cannot be parsed is skipped,
  as are individual non-finite coordinates (a `lat="nan"` parses happily and only
  fails at the tile-index conversion, while `inf` fails inside gpxpy's own maths —
  both as a bare `ValueError`); an entry whose every route fails simply has no map.

Test stacks never fetch real tiles: `.env.test` points `LOGBOOK_TILE_BASE_URL` at a
dead address, which fails fast with a connection error and takes the plain-background
fallback. So an E2E run that exports a journal with a GPX route still succeeds without
the suite becoming a live OpenStreetMap client. Backend unit and integration tests stub
the `TileSource` outright and never reach the adapter at all.

Known limitation: a track crossing the ±180° antimeridian yields a bounding box
that spans the world, so the zoom clamps to its minimum and the map renders as a
world view with the track drawn across it. It still exports — nothing fails — and
the in-app Leaflet map has the same behaviour, so this is left as-is rather than
special-cased.

Ordering note: `SqlLogbookExportRepository` loads route GPX ordered by
`created_at, name, id`. The name tiebreak is load bearing — `created_at` defaults to
the *transaction* timestamp, so routes saved in one request tie on it, and falling
through to the random `uuid` primary key would order them differently on every
export.

## Task Endpoints

A task is either anchored to two journals — the one it arose in and the
future-dated one it is due in — or on a list, with no journal and an optional due
date. So creation hangs off the journal path or the list path rather than a
top-level collection. There is deliberately **no unbounded `/api/tasks`
collection**: no endpoint lists *all* tasks, because no screen does. A task's own
member routes under `/api/tasks/` exist for operations that involve no journal at
all. There are exactly two listings, and each is bounded by something: a
*journal's* tasks, bounded by the journal, and the *upcoming window*, bounded by
a capped span of days. Neither can be widened into a task browser.

| Verb + path | Purpose | Status |
|---|---|---|
| `POST /api/journals/{journal_id}/tasks` | Create a task in the journal it arose from. Body attributes: `text`, `due_journal_id`, optional `contact_ids`, optional `flagged` (a JSON boolean, default false) and optional `icon` (a key from the fixed set) | 201; 400 empty text, unknown attribute, a non-boolean `flagged` or an icon outside the set (`VALIDATION_ERROR`), or a due journal that is not future-dated; 404 either journal anchor unknown/not-owned, or an unknown contact |
| `POST /api/task-lists/{list_id}/tasks` | Create a task at the bottom of one of your lists, with no creating journal. Body attributes: `text`, optional `due_date` (`YYYY-MM-DD`, today or later in your timezone) **or** optional `due_journal_id` (one of your journals, dated in the future) — never both — optional `contact_ids`, and optional `flagged` and `icon` as on the journal create. MCP: `create_task` with `task_list_id` (and `due_date` or `due_journal_id`) | 201 with the task; 400 empty text (`TASK_VALIDATION_ERROR`, `meta.field` = `text`), both a due date and a due journal (`TASK_VALIDATION_ERROR`, `meta.field` = `due_date`), an unknown attribute (a creating journal included), a due date that is not a `YYYY-MM-DD` string, a non-boolean `flagged` or an icon outside the set (`VALIDATION_ERROR`), a due date before today (`TASK_DUE_DATE_IN_PAST`), a due journal not in the future (`TASK_DUE_JOURNAL_NOT_FUTURE`), an out-of-range id; 404 `TASK_LIST_NOT_FOUND` for a list unknown/not-owned, `TASK_ANCHOR_JOURNAL_NOT_FOUND` (`meta.anchor` = `due`) for a due journal unknown/not-owned, or an unknown contact; 409 `TASK_LIST_ARCHIVED` |
| `GET /api/tasks/{task_id}` | Read one task whole: its journals **by role** (each with title, date and whether it is a cancelled event), its contacts, and `lapsed` with `lapse_reason` | 200; 400 an out-of-range id; 404 task unknown/not-owned |
| `GET /api/journals/{journal_id}/tasks` | The journal's tasks, **grouped by link role** — due here, created here, mentioned here. Optional `?role=due\|created\|mentioned` | 200 (a journal with no tasks answers three empty groups); 400 an out-of-range id or an unknown `role`; 404 journal unknown/not-owned |
| `GET /api/journals/{journal_id}/task-lists` | The task lists **associated with** the journal, active first then archived (marked), each group in your order of lists. Each list resource carries the list's attributes plus `open_task_count`, `completed_task_count` and `open_tasks` (every open task, in manual order, as task read resources). Unpaged; `meta.total` is the number of lists. Additive: the role groups above still include list tasks | 200 (a journal with no lists answers `data: []`); 400 an out-of-range id; 404 journal unknown/not-owned (`JOURNAL_NOT_FOUND`) |
| `GET /api/tasks/upcoming` | Not-done tasks due between **today and `?days_ahead=` days ahead** (default 7, both ends inclusive), anchored on today in your timezone; a task due in a journal **under way** is due today. A task on a list is listed by its due date or due journal, and one past its date is listed **first**, oldest first, with `overdue: true`, for seven days after that date (its due date, or its due journal's last day). An undated list task is listed only while its list's associated journal is coming up or under way, placed on that journal's first day (today once it has started), with `surfacing_journal` naming the journal (null on every other row; this field is on this listing only). Done, cancelled, lapsed and other undated tasks excluded, and so is every task on an archived list. MCP: `list_upcoming_tasks` | 200 (an empty window is a 200 with `data: []`, never a 404); 400 `days_ahead` below 0 or above 90 |
| `PATCH /api/tasks/{task_id}` | Change a task's text, status, flag, icon or dates, in one write. Body attributes: `text`, `status` (`not_done`, `done`, `cancelled`), `flagged` (a JSON boolean; `null` refused), `icon` (a fixed-set key, or `null` to clear; absent keeps it), `due_date` (a `YYYY-MM-DD` day, or `null` to clear; absent keeps it), `due_journal_id` (a strict integer id, or `null` to clear; absent keeps it), `acknowledge_reopen` (a JSON boolean, default false; not a change on its own) — each optional, at least one change required. Flag and icon apply to every task, journal-only ones included, in any status. A due date belongs to a task on a list: changing it is a plain edit that keeps the status, a day being set must be today or later in the user's timezone, and resending the day it has changes nothing. A due journal being set must be the user's and dated after today; the journal a task leaves is kept as an intermediate journal. On a **list task** the due journal is a plain edit like the date: the status is kept, setting either date clears the other, and it may be cleared. On a **journal-only task** it is a retarget under `POST .../retarget`'s rules: the task lands not done, a done one only with `acknowledge_reopen` or `"status": "not_done"`, and it cannot be cleared | 200; 400 unknown status, blank text, a null or non-boolean flag, an icon outside the fixed set, a due date that is not a `YYYY-MM-DD` string, `TASK_DUE_DATE_IN_PAST`, `TASK_VALIDATION_ERROR` with `meta.field` = `due_date` for setting a date on a task not on a list or beside a `due_journal_id` (clearing a date a task does not have is a no-op), `TASK_DUE_JOURNAL_NOT_FUTURE`, `TASK_VALIDATION_ERROR` with `meta.field` = `due_journal_id` for clearing a journal-only task's due journal or `status` for moving it beside a status other than `not_done`, unknown attribute, a body naming no change, or a body `id` disagreeing with the path; 404 task unknown/not-owned, or `TASK_ANCHOR_JOURNAL_NOT_FOUND` (`meta.anchor` = `due`) for a due journal unknown/not-owned; 409 a refused transition (a cancelled journal-only task; a list task is never refused); 409 `TASK_REOPEN_NOT_ACKNOWLEDGED` for a done journal-only task moved without the acknowledgement; 409 `TASK_LIST_ARCHIVED` for a task on an archived list |
| `POST /api/tasks/{task_id}/retarget` | Move a task onto a new due journal, keeping the old one as an intermediate link. Body type `task-retarget`, attributes: `due_journal_id`, optional `acknowledge_reopen`. A journal-only task lands not done; a **task on a list** keeps its status (a done or cancelled one moves and stays closed, with no acknowledgement) and an undated or dated one is given the journal, the date cleared — the same rules `PATCH` applies to a `due_journal_id` | 200; 400 a due journal that is not future-dated, an unknown attribute, another resource type, or an out-of-range id; 404 task or new due journal unknown/not-owned; 409 a *done* journal-only task reopened without acknowledgement; 409 `TASK_LIST_ARCHIVED` for a task on an archived list |
| `POST /api/tasks/{task_id}/reorder` | Move an open task on a list to the top, or directly after another open task on it — the list page's drag and keyboard move (ITER21-001 Phase 25). Body type `task-reorders`, attributes: `after_task_id` (**required**, nullable: `null` is the top). Answers the list's open tasks in their new order as a `tasks` collection. Records nothing: no event, no history, no `updated_at` | 200; 400 `TASK_VALIDATION_ERROR` with `meta.field` — `task_id` for a task on no list or a closed one, `after_task_id` for the task itself or an anchor that is closed or on another list — or a malformed body or out-of-range id; 404 task or anchor unknown/not-owned, indistinguishably; 409 `TASK_LIST_ARCHIVED` (a no-op included); 409 `TASK_LIST_CHANGED` when a task closed or left the list while the move waited |
| `POST /api/tasks/{task_id}/move` | Put a task on one of your lists, or move it to another: it joins the **bottom**. A journal-only task keeps its journals and stops lapsing (past its date it is overdue on the list); status, flag, icon and contacts are kept. Moving to the list it is already on is a no-op. Body type `task-moves`, attribute `task_list_id` (a JSON integer; `null` refused) | 200 with the task and its intermediate journals; 400 another resource type, an unknown attribute, or a `task_list_id` that is not a JSON integer in range; 404 `TASK_NOT_FOUND` task unknown/not-owned; 404 `TASK_LIST_NOT_FOUND` list unknown/not-owned; 409 `TASK_LIST_ARCHIVED` for the task's own archived list (checked first), else an archived target; 409 `TASK_LIST_CHANGED` when the task moved to another list while the move waited (read it again and retry) |
| `POST /api/tasks/{task_id}/remove-from-list` | Take a task off its list, making it journal-only (ITER21-001 Phase 27). No body. Only a task holding **both** a creating and a due journal may leave; it keeps its journals, status, flag, icon and contacts. Answers with the task **read model** — the `GET /api/tasks/{task_id}` shape — so `lapsed` and `lapse_reason` say whether it is lapsed now (an ended or cancelled due journal lapses it the moment it leaves). Leaving clears a recurrence, and `meta.recurrence_cleared` says whether this request did. A task on no list is a no-op | 200 with the read model and that `meta`; 400 an out-of-range id; 404 `TASK_NOT_FOUND` task unknown/not-owned; 409 `TASK_LIST_ARCHIVED` (checked first); 409 `TASK_LIST_CHANGED` when the task left its list while the removal waited (read it again and retry); 409 `TASK_LIST_REMOVAL_NEEDS_JOURNALS` for a task missing a creating or a due journal — undated, due on a date, or holding one journal (move, cancel or delete it instead) |
| `DELETE /api/tasks/{task_id}` | Delete a task and its link rows permanently. The exception — cancelling is the ordinary action | 204 (no body); 404 task unknown/not-owned, including a repeat delete; 409 `TASK_LIST_ARCHIVED` for a task on an archived list |
| `GET /api/tasks/{task_id}/history` | The task's field-level change history, paginated and most recent first, each entry carrying its provenance and actor. A flag change is field `flagged` with `"False"`/`"True"` values; an icon change is field `icon` with fixed-set keys, `null` being "no icon" (set `null → key`, cleared `key → null`); a due-date change is field `due_date` with `YYYY-MM-DD` days, `null` being undated. A list-membership change is field `task_list_id` with list ids (`null → id` added to a list, `id → id` moved, `id → null` removed); position is never recorded, because reordering is not history. Query params: `page` (default 1), `limit` (default 20, max 100) | 200 (a task with nothing projected yet answers `data: []`, **including a task created moments ago**); 400 an out-of-range id or a `limit` above 100; 404 task unknown/not-owned |
| `POST /api/tasks/{task_id}/relationships/contacts` | Link a contact. Body: a resource identifier, `{"data": {"type": "contacts", "id": "5"}}` | 204; 400 unknown field, a relationship attribute, another resource type, or a non-integer id; 404 task unknown/not-owned or contact unknown; 409 `TASK_LIST_ARCHIVED` for a task on an archived list |
| `DELETE /api/tasks/{task_id}/relationships/contacts/{contact_id}` | Remove a contact link | 204; 404 task unknown/not-owned; 409 `TASK_LIST_ARCHIVED` for a task on an archived list |
| `POST /api/tasks/{task_id}/relationships/intermediate-journals` | Attach an intermediate journal. Body: a resource identifier, `{"data": {"type": "journals", "id": "9"}}` | 204; 400 unknown field, a role attribute, another resource type, or a non-integer id; 404 task or journal unknown/not-owned; 409 the journal is already the creating or due journal; 409 `TASK_LIST_ARCHIVED` for a task on an archived list |
| `DELETE /api/tasks/{task_id}/relationships/intermediate-journals/{journal_id}` | Remove an intermediate-journal link | 204; 404 task unknown/not-owned; 409 the journal is the creating or due journal *and* holds no intermediate link; 409 `TASK_LIST_ARCHIVED` for a task on an archived list |

Conventions this surface pins down:

- **A task on a list may have no journal, or only one.** Every route that returns
  a task — reads and the answers to writes alike, except retarget, which still
  needs both anchors until it learns list tasks — renders `creating_journal_id`
  and `due_journal_id` as `null` for an anchor the task does not have, and the
  read shape's `creating_journal` / `due_journal` refs are `null` exactly when
  their ids are. A task with no list always has both. A list task is **never
  `lapsed`**: when its date passes it becomes overdue and stays on its list, so
  `lapsed` is `false` and `lapse_reason` `null`. `GET /api/tasks/upcoming` and the
  home dashboard's tasks card list list tasks by their due date or due journal, and overdue ones
  first for seven days, and so does today's daily summary (REST and MCP `get_daily_summary`); a past
  day's summary is still journal-only. The journal
  list's "tasks due" badge *does* count a list task due in that journal, and
  hides with the journal once it has ended or been cancelled, as it does for
  every task.
- **Every task resource carries its list, due date, flag and icon.** The write
  answers and the reads alike carry `task_list_id`, `due_date` (`YYYY-MM-DD` in
  your timezone; only a list task has one, never beside a due journal),
  `flagged` and `icon` (a `TaskIcon` key). The read shape adds `task_list`
  (`{id, name, icon, archived}`, `null` exactly when `task_list_id` is) and
  `overdue`: a list task still not done after its due date, or once its due
  journal's **last** day has ended — a multi-day trip's list is not overdue on
  day two. A cancelled due journal leaves the task undated, so not overdue.
  `overdue` is always `false` for a journal-only task, which lapses instead, and
  `lapsed` always `false` for a list task. A task naming a list you cannot read
  answers `404 TASK_LIST_NOT_FOUND` rather than another user's list name. The
  dashboard's task row carries `flagged`, `icon`, `task_list` and `overdue` too,
  and so does each
  `list_upcoming_tasks` / `get_task` / `list_journal_tasks` answer over MCP.
- **A contact's task record is labelled with its list.** On
  `GET /api/contacts/{id}/history`, a task row whose task is on a list carries
  `task_list` (`{id, name, icon, archived}`, the task's current list, owner-scoped
  on both the task and the list); every other row carries `null`. MCP has no
  contact-history listing, so the label is REST-only.
- **The path journal is the creating anchor**, never a body field, so a client
  cannot anchor a task to a journal it did not come from. The request schema has
  no `creating_journal_id`.
- **No bare date, and no implicit journal creation.** A task is due *in a
  journal*, so `due_journal_id` must name one that already exists. Offering a
  date would make the surface create journals as a side effect.
- **Unknown attributes are rejected** (`extra="forbid"`). The service's `now`
  parameter is a test seam for the future-dated invariant; a request able to set
  it would make that invariant opt-out, so its absence is enforced rather than
  assumed.
- **404 for an unreachable anchor, in the error mapping rather than the
  controller.** A due journal that does not exist and one belonging to somebody
  else raise the same `TaskAnchorJournalNotFoundError` with a byte-identical
  message, so a rejected create cannot be used to probe for another user's
  journals. The payload's `code` and `detail` name *which* anchor failed, which
  is what disambiguates a body-field 404 from a path-journal one. Because the
  answer lives in the mapping, the MCP tool inherits it unchanged.
- **Transactions:** the controller passes the request-scoped `AsyncConnection`
  into the `@transactional` service method, which owns the commit. The controller
  opens none and catches no domain error.
- **An update or a delete reaches the task by its own id, not through a
  journal.** Marking a task done or cancelled requires no journal and creates no
  journal link; rewording one infers no link either; and the due journal is not
  re-read on any of these paths — which is what keeps a *lapsed* task (one whose
  due journal has ended) both completable and editable. Routing them through a
  journal would imply a relationship the operations do not have.
- **409 for a refused transition.** Only two are refused, both leaving
  *cancelled*, and only for a **journal-only** task: a cancelled journal-only
  task is reopened by retargeting it onto a new future journal, which returns it
  to not done. A task **on a list** is never refused a status: a done or
  cancelled list task is reopened directly with `status: not_done` (and may go
  from cancelled straight to done). The rule is
  `is_status_transition_allowed(current, target, *, on_list)` in `core_shared`,
  and the service answers `on_list` from the row it has locked. The body is well formed and the status
  it names is real, so what it conflicts with is the task's state — and the
  `detail` names retargeting rather than merely refusing.
- **A `PATCH` body must carry `data.id`, and it must match the path.** JSON:API
  identifies the resource in the body as well as in the URL; preferring one
  silently would let a client change a task it believes it is not touching. This
  is the one check the controller makes itself, because it is an envelope
  concern with no domain rule and no MCP counterpart behind it.
- **A `PATCH` must name at least one change, and both attributes are otherwise
  optional.** JSON:API sends the attributes that changed, so a client rewording a
  task sends no `status` and one completing it sends no `text`. A body naming
  neither is refused with 400: down in the service that is simply nothing to do,
  but out here it is a client that built a request wrong, and answering 200 would
  tell it an edit it thinks it made was applied. This also settles explicit
  `null` — text is required on a task, so `{"text": null}` cannot mean "remove
  it" and is read as "not sent".
- **Text and status arriving together are one change, not two.** They are applied
  by a single `TaskService.update_task` under one locking read and one write, so
  a request can never be half-applied. `set_status` delegates to the same method
  rather than reimplementing the transition matrix.
- **204 and no body for a delete**, matching every other delete in this codebase:
  there is no resource left to return. The task's intermediate-journal and
  contact links go with it by cascade; the journals and contacts themselves are
  untouched, including both anchors — deleting the task is the supported way to
  unblock a journal deletion a task was holding up, not a reason to lose the
  journal too. A repeat delete answers 404 rather than 204, because reporting
  success for a task that was not there would tell a client a commitment is gone
  when it may still be on a journal.
- **Delete is the exception and both surfaces say so.** The specification keeps
  hard deletion for genuine mistakes and puts cancelling in its place otherwise,
  mirroring the journals specification's stance on event journals. Nothing in the
  transport can enforce a preference, so it is carried by what the endpoint and
  the tool *say* — and for the MCP tool that is load-bearing rather than
  decorative, since the description is the only steer a model gets when choosing
  between them.
- **A contact link is a relationship route, and it answers 204.** The link
  carries no relationship type, no role and no attendance status — the
  specification calls it a plain reference — so there is no resource to return
  and nothing to put in an `attributes` member. 204 is also what keeps the
  operation's *idempotency invisible*: linking a contact that is already linked,
  or unlinking one that is not, answers exactly as the first call did. Returning
  the task instead would mean re-deriving its linked set in the controller,
  which would be a second definition of what got linked sitting beside a read
  model that does not exist yet.
- **The link body is a single resource identifier, not a to-many array.** JSON:API
  models a to-many relationship update as an array; this surface takes one
  contact per call, because that keeps "was anything created" unambiguous and
  matches the shape `POST /api/contacts/{id}/tags` already uses. Recorded as a
  knowing narrowing rather than an oversight. Unknown members are forbidden at
  both nesting levels and the `contacts` type is pinned, as on the other task
  request models.
- **Unlinking does not require the contact to still exist.** `task_contacts`
  cascades from the contact side, so a deleted contact's links are already gone;
  404-ing there would fail exactly the call a user reaches for while tidying up.
  Task ownership is still enforced, so another user's task answers 404 on both
  verbs, byte-identically to an absent one.
- **Ids are bounded to what the column can hold.** Every id column here is a
  PostgreSQL `INTEGER`, and Python's `int` is not, so `2147483648` used to parse
  cleanly, reach the repository and die in asyncpg's *parameter binding* — a 500
  for an id no row could ever have. `app/api/common/identifiers.py` bounds them
  to `1..2147483647` on every id the tasks API and its MCP tools accept, path
  and body alike, so the answer is the 400 the client deserves. The lower bound
  is `1` because serial columns start there: 404 would suggest the row might
  have existed once. **Other domains' endpoints are still unbounded** — issue
  #1272 tracks the sweep, which is deliberately not done inside a feature phase.
- **A retarget is an action sub-resource, and the `PATCH` carries the due
  journal too, refusing a body with two answers.**
  `POST /api/tasks/{id}/retarget` follows `POST /api/journals/{id}/merge`. On a
  journal-only task a retarget is not a plain field assignment: it forces the
  status to *not done* and writes an intermediate link row. The `PATCH` was
  first kept free of `due_journal_id` so a body could not carry a `status`
  beside it with two answers; once a list task's due journal became a plain
  date (the status kept), the field joined the `PATCH` for every task (user
  decision, ITER21-001 Phase 23), and the collision is answered by refusing it:
  a journal-only task's new due journal beside a status other than `not_done`
  is a 400 (`meta.field` = `status`), as is a due date beside a due journal
  (`meta.field` = `due_date`) and clearing a journal-only task's due journal
  (`meta.field` = `due_journal_id`). `"status": "not_done"` agrees with the
  retarget, and counts as the reopen acknowledgement. JSON:API's canonical to-one
  relationship route
  (`PATCH .../relationships/due-journal`) was considered and rejected: a
  relationship endpoint's 200 must return the *relationship*, and this operation
  has to return the task. The body's `type` names the **operation**
  (`task-retarget`) and carries no `id`, because it is an instruction rather
  than the task's own attributes; the path already says which task.
- **The reopen acknowledgement is a body attribute, defaulting to false.** Not a
  query parameter and not a header: it is part of what the caller is asking for,
  it must be *refused* if misspelled — `extra="forbid"` cannot guard a query
  string — and MCP has no concept of either. Its refusal is **409 with its own
  code**, `TASK_REOPEN_NOT_ACKNOWLEDGED`, rather than a validation error: the
  body is well formed and the journal it names is a real, future, owned one, so
  what it conflicts with is the state the task is in. The distinct code is what
  lets a surface offer *"reopen it anyway"*; one that could only see a generic
  failure would have nothing but "invalid" to show.
- **Every task response carries the same attributes, including
  `intermediate_journal_ids`.** The trail is on create, `PATCH` and retarget
  alike, so a client can write one renderer for the resource: a `PATCH` on a
  previously-retargeted task answering `[]` would be wrong rather than merely
  terse. It is an *attribute* rather than a `relationships` member because the
  resource already exposes `creating_journal_id` and `due_journal_id` as
  attributes — one convention, not two — and it is read through the service
  rather than in the controller, since controllers resolve services and never
  repositories.
- **The read resource is a superset of the written one, not a second type.**
  `GET` answers type `tasks` with every attribute the write routes return —
  `intermediate_journal_ids` included — plus the resolved `creating_journal`,
  `due_journal` and `intermediate_journals`, the `contacts`, and `lapsed` with
  `lapse_reason`. Replacing the id list with the objects would break the one
  renderer the rule above exists to make possible. `lapsed` is taken from the
  read model rather than recomputed from the reason, so the flag and the reason
  cannot disagree; the reason is structured rather than pre-worded, because "the
  day went by" and "the meeting was called off" ask the user for different
  things and the wording is the UI's.
- **A journal reference carries a resolved `date`, never an instant.** The lapse
  verdict was reached in the acting user's timezone, so sending a timestamp
  would let a browser re-derive the day in its own zone and disagree with the
  verdict it was sent alongside.
- **The `self` link arrives with the read, and it is absolute.** The write
  responses deliberately emitted none while `GET /api/tasks/{id}` did not exist —
  a `PATCH` target is not a `GET` target, and a link that 404s is worse than an
  absent one. Now that the route exists, every task resource carries one, built
  from the request's base URL exactly as `ContactConverter.to_resource`,
  `JournalConverter` and `create_pagination_links` build theirs. The base URL is
  a **parameter with an empty default** rather than something the renderer reads
  from a request, which keeps `to_task_read_resource` a pure function of its
  arguments — testable without a request — while the controller supplies
  `get_request_base_url(request)`. A relative `self` would have given a client
  resolving links uniformly two different shapes from the same API.
- **A journal's listing groups by link role, and a task can hold two roles.**
  One journal can be a task's creating *and* due anchor (invariant 6), and
  retargeting onto a journal the task already mentioned leaves that mention
  beside the new due anchor. JSON:API forbids the same resource appearing twice
  in `data`, so each task appears **once** carrying in `link_roles` every role it
  holds *among the groups returned*, with the grouping itself as ordered id lists
  in `meta.groups`. Under a `role` filter the two narrow together, so
  `link_roles` can never name a group the same response reports as empty; the
  unfiltered call is the one that answers "every role this task holds here".
  The matching MCP tool has no such rule and nests whole tasks under the three
  roles instead — the same data, the same ordering, the same 404s, a different
  envelope. `meta` is a listing-specific model rather than the shared paginated
  one: a journal's tasks are bounded by the journal, so advertising page
  controls that do not exist would be worse than having none.
- **Ordering is a total order the surface promises.** Rows come back by due-journal
  date ascending, then by task id. The tie-break is not defensive: every task in
  the *due* group shares the journal and therefore its date, so id order is the
  whole of that group's order. The same reasoning applies inside a task —
  `intermediate_journals` and `contacts` are ordered by link `created_at` then by
  the linked id, because `created_at` is `transaction_timestamp()` and every link
  written in one request ties on it.
- **Every linked task is listed, in every status.** Done, cancelled and lapsed
  tasks all appear on a journal: the specification keeps lapsed tasks "visible on
  every journal they are linked to", which is how a user finds one again, and a
  done task's link to the journal it arose in is part of the record. The
  dashboard's tasks section is the surface that hides them, and there is
  deliberately no status filter here — one would reconstruct the
  "everything outstanding" browser the specification refuses.
- **The listing's 404 is the journal domain's**, and it costs no extra query:
  the journal is resolved through the same owner-scoped fetch the read models
  already need. An unknown journal and another user's are the same answer, while
  a journal of the caller's with nothing linked to it is a 200 with three empty
  groups — the distinction that check buys.
- **Reads open no transaction.** All three read controllers await
  `TaskReadService`, which carries no `@transactional`, takes no lock and
  publishes no event: a read that opened a unit of work would hold a transaction
  for the length of a page render.
- **`/api/tasks/upcoming` is registered before `/api/tasks/{task_id}`, and the
  order is load-bearing.** FastAPI matches in registration order, so the member
  route would otherwise claim `upcoming` as an id and answer 400 — the same
  footgun `main.py` records for `/journals/series`. An integration test asserts
  the literal route wins, because the failure mode is a working endpoint that
  silently became unreachable.
- **The upcoming window includes today, and the future-dated invariant does
  not.** The two rules disagree about today deliberately: a journal must be
  strictly future-dated to *become* a deadline, while a deadline landing today
  is exactly what a dashboard exists to surface. Both ends of the window are
  inclusive, so a task due on the last day is in it.
- **The window is anchored on today in the acting user's timezone**, resolved
  once per request from their settings, and turned into instants before it
  reaches SQL. No timezone conversion happens in the database: a journal's date
  is defined in `JournalDateResolver`, and a second definition in a query could
  drift from it. There is no way for a caller to move the anchor — no `now`, no
  `date`, no `today` parameter on either surface — since one would let a client
  ask what next month will look like as though it were now.
- **The upcoming listing excludes done, cancelled and lapsed tasks; a journal's
  listing excludes nothing.** That difference is the product's, not an
  inconsistency: the dashboard shows what is outstanding, and a journal is where
  a lapsed task is meant to be found again. A task lapses once its due journal
  has **ended** (its last day has passed), so a journal under way lapses
  nothing and its tasks are listed as due today; inside a *forward* window the
  lapse cause that bites is a **cancelled due journal**, which is why that
  fixture is required at every test level.
- **The lapse exclusion is applied to the assembled read model, not in SQL.**
  The statement filters status and the date window (by overlap, so a journal
  under way is in it); cancellation is known from
  the batched lookup the assembler already makes, so the exclusion reads the
  verdict rather than recomputing it. One definition of *lapsed*, in the read
  model, where the endpoint, the tool and the journal listing all get it from.
- **The whole window is returned: no cap, no pagination.** `meta.total` equals
  `len(data)`, and it is named anyway because it is the count a capped UI's
  *show more* displays — the dashboard applies its five-item cap client-side, so
  revealing the rest costs no second request. `meta` is a listing-specific model
  rather than the shared paginated one, for the reason the journal listing's is:
  advertising page controls that do not exist is worse than having none. What
  bounds the collection instead is `days_ahead`, capped at 90 on both surfaces
  *and* in the domain rule, so the cap cannot be bypassed by reaching the service
  another way.
- **The window travels in `meta`, including when the answer is empty.** No row
  carries it, so a client with no rows could not otherwise say *what* was empty —
  and "nothing due between today and next Tuesday" is the empty state the
  specification asks for, not "nothing due".
- **The rows are the same `TaskReadResource` the single read returns**, so a
  dashboard renders one with the renderer it already has. `link_roles` is absent
  and deliberately so: that field answers "how is this task linked to the journal
  being listed", and in a window the question has no meaning.
- **A journal relationship is named for the role it holds, not for the resource
  it points at.** A task has three journal relationships — creating, due and
  intermediate — and only the last is a row in a link table, so the route is
  `/relationships/intermediate-journals`. Calling it `/journals` would promise a
  route that can set an anchor, which the service refuses. The body's resource
  `type` is still `journals`, because the relationship's name lives in the path
  and the type names what the identifier points at. This is the first kebab-case
  relationship member in this API; every earlier one happened to be a single
  word.
- **An anchor journal is 409, on both verbs.** A journal that is already the
  task's creating or due journal cannot be attached — it is linked in a role an
  intermediate link cannot express — and its anchor *role* cannot be detached.
  One rule, so one error (`TASK_JOURNAL_IS_ANCHOR`), whose `detail` names *which*
  anchor and how that anchor is really changed: the creating journal never
  changes and the due journal is changed by retargeting. Detaching answers
  explicitly rather than succeeding silently, because a bare 204 would read as
  "it was not attached". **The detach refusal applies only when there is no link
  row**: a journal can legitimately be both an anchor and an intermediate link —
  attach it, then retarget onto it — and refusing there would leave a link the
  client created with no way to remove it.
- **An unreachable journal answers the journal domain's `JOURNAL_NOT_FOUND`**,
  not `TASK_ANCHOR_JOURNAL_NOT_FOUND`. An intermediate journal is not an anchor,
  and that error's message describes a rule this call is not about. Ownership is
  enforced by the owner-scoped read, so another user's journal and an absent one
  produce bodies that differ **only in the id the caller supplied** — the same
  hedge the anchor 404 above carries, and the reason a rejection here cannot be
  used to probe for other users' journals.
- **The history read answers for a task that no longer exists, and that is what
  shapes it.** Every other history endpoint authorises by loading the aggregate
  and comparing `user_id` — `GET /api/journals/{id}/history` does exactly that.
  A task is **hard-deleted**, so a task-scoped read has nothing to load, and the
  `__deleted__` marker its deletion projects would otherwise sit on a surface
  nobody could ever be authorised to read. Ownership is therefore carried on the
  history rows (`field_history.user_id`, stamped by the projection from the
  event payload) and resolved by `TaskHistoryService`: **the rows answer first**,
  and the live `tasks` row is only a fallback for the window before the
  projection has caught up. Both callers — this endpoint and `get_task_history`
  — go through that one resolution rather than checking ownership themselves, so
  they cannot disagree about whose history it is.
- **"Not projected yet" is not "does not exist".** Projection is asynchronous, so
  a task created a moment ago has no history rows. That answers `200` with an
  empty list; answering 404 would tell a user their new task is missing, and go
  on saying so until a background process they cannot see caught up. The two
  cases are distinguished by the fallback above, not by a timer.
- **A history read is task-scoped and has no collection beside it.** The
  specification's *Where tasks appear* allows exactly two working surfaces, and
  a record of the past is not a third one: there is no `/api/tasks/history`, no
  filter, and no way to reach a task through this route that you did not already
  have the id of.
- **`GET /api/contacts/{contact_id}/history` also answers with task rows**
  (ITER18-003 Phase 9). A task linked to a person surfaces on their activity
  history as a read-only record of the link: an entry with
  `entity_type: "task"`, `entity_id` the task's id, `field_name` `contact:{id}`
  and the `source` / `changed_by` the link was made with. Four things about it
  are contractual. It records **the link, plus the task's deletion** — a task's
  text, status and retarget rows stay on the task's own history, because a
  contact page is not a place to work through commitments, but a hard delete is
  the end of the thing the record points at rather than progress on it. It
  **survives the task being unlinked or deleted**, because the aggregate reaches
  those rows by field name rather than through `task_contacts`. Each such entry
  carries **`entity_label`**, the task's name, because both of the row's own
  values are the contact's id and a task has no route of its own to link to; it
  is resolved from `field_history` (so a deleted task is still named), and is
  `null` on every row that names itself and on a task whose history has not been
  projected yet. And it adds **no new authorisation surface**: the rows are
  reached through a contact the caller can already read, and the endpoint's
  shape, pagination and JSON:API resource type are unchanged.
  Contact history has no MCP tool of its own; the count inside
  `get_contact(include_history=true)` includes these records, and an agent
  reading the task's side uses `get_task_history`.
- **Detaching does not require the journal to still exist**, the same asymmetry
  the contact link carries and for the same reason:
  `task_intermediate_journals` cascades from the journal side, and the
  specification permits deleting a journal that is only an intermediate link.
- The matching MCP tools are `create_task`, `set_task_status`, `retarget_task`,
  `move_task_to_list`, `remove_task_from_list`,
  `update_task`, `delete_task`, `link_task_to_contact`,
  `unlink_task_from_contact`, `attach_intermediate_journal_to_task`,
  `detach_intermediate_journal_from_task`, `get_task`, `list_journal_tasks`,
  `list_upcoming_tasks` and `get_task_history`
  (documented in their docstrings and
  parameter schemas, per the MCP documentation convention). `create_task` takes
  either placement — both journal ids, or a `task_list_id` with an optional
  `due_date` — and refuses any other mix as a "Task error" naming the argument.
  Either placement takes an optional `flagged` and `icon`, so a task starts
  flagged with its icon in one write and one `TaskCreated` event.
  **A task's own
  independent fields share `update_task`** — text, flag, icon, a list task's
  due date and any task's due journal, every argument optional and only what is
  supplied changed, mirroring the `PATCH` body. `clear_icon=true`,
  `clear_due_date=true` and `clear_due_journal=true` remove the icon and the
  dates, because a tool cannot tell a null argument from an omitted one; each
  beside its value, and naming no change, are refused. `due_journal_id` follows
  the `PATCH`'s rules — a plain edit on a list task, a retarget on a
  journal-only one, with `acknowledge_reopen` as on `retarget_task` — and, as
  there is no `status` argument, the status clash cannot arise here. **Lifecycle moves and links keep their own tools**: `update_task`
  offers no `status` parameter and `set_task_status` no `text`, because a status
  move has its own transition rules and refusals, and the same holds for
  retargeting and the link tools. The four link tools return the resulting state — `linked` or `attached` —
  beside `changed` (whether a row moved), which is the one thing the 204
  withholds and an agent may want. The trail is on every task-returning answer,
  which mattered more over MCP than over HTTP while nothing read a task back —
  `get_task` now does, and it keeps `intermediate_journal_ids` beside the
  resolved journals for the same reason the endpoint does: an agent that learned
  the shape from `create_task` should not have to learn a second one to read the
  same task back. `list_upcoming_tasks` returns the same window, total and
  ordering the endpoint does, in the same read shape per row; its description
  carries what the one-integer schema cannot say, and in particular **names
  `list_journal_tasks` as where an excluded task is still found**, because an
  agent that reported "you have nothing due" to a user holding three
  cancelled-meeting commitments would be confidently wrong in a way the user
  could not check.
  `get_task_history` is the one read tool that answers for an id `get_task`
  reports as **not found** — a deleted task keeps its history — and its
  description says so, because an agent that does not know it will not think to
  ask when a user wonders what became of something. The description also carries
  what the three-integer schema cannot: that the entries are most recent first,
  that projection lags the change so an agent's own edit may not be there yet
  (and that this is not a failed write), what the non-literal field names mean
  (`__created__`, `__deleted__`, `journal:{id}`, `contact:{id}`), and that this
  is a record rather than a way to browse tasks.

## Task List Endpoints

A task list is a user's named home for tasks (ITER21-001). Lists are part of the
tasks domain, so their refusals use the task error codes, and the JSON:API type
is `task-lists`.

| Verb + path | Purpose | Status |
|---|---|---|
| `POST /api/task-lists` | Create a list at the bottom of your lists. Body type `task-lists`, attributes: `name`, optional `icon` | 201; 400 a blank or over-200-character name (`TASK_VALIDATION_ERROR`, `meta.field` = `name`), an icon outside the fixed set, an unknown attribute or another resource type (`VALIDATION_ERROR`) |
| `GET /api/task-lists/{list_id}` | Read one list: `name`, `icon`, `position`, `archived`, `archived_at`, `associated_journal_id` (the journal's id, or `null`), `associated_journal` (`{id, title, date, cancelled}` — the journal's title, its first day in your timezone and whether it is a cancelled event, resolved as a task's `due_journal` is; `null` when the list has none), timestamps. Every answer that returns a list — create, update, move, archive, unarchive and the listing — carries `associated_journal` too | 200; 400 an out-of-range id; 404 `TASK_LIST_NOT_FOUND` for a list unknown/not-owned |
| `PATCH /api/task-lists/{list_id}` | Rename a list, set or clear its icon, associate it with a journal or change or remove the association — any of them at once. Body type `task-lists` with `id` matching the path; attributes: optional `name`, optional `icon` (`null` clears it), optional `associated_journal_id` (one of your journals; `null` removes the association) | 200 with the list; 400 a blank or over-200-character name (`TASK_VALIDATION_ERROR`, `meta.field` = `name`), a body id that disagrees with the path (`TASK_VALIDATION_ERROR`, `meta.field` = `id`), a null name, an icon outside the fixed set, a journal id that is not a JSON integer from 1 to 2³¹−1, an unknown attribute, a body naming no change or another resource type (`VALIDATION_ERROR`), an out-of-range id; 404 `TASK_LIST_NOT_FOUND` for a list unknown/not-owned; 404 `TASK_LIST_JOURNAL_NOT_FOUND` (`meta.field` = `associated_journal_id`) for a journal unknown/not-owned; 409 `TASK_LIST_ARCHIVED` for an archived list |
| `GET /api/task-lists` | Your lists by archived state, each with `open_task_count` (its not-done tasks; 0 for none). Optional `?archived=active\|archived\|all` (default `active`): `active` and `all` in your manual order, `archived` most recently archived first (`archived_at`, then the newest id). `active` leaves out an instance list until its journal is at most seven days ahead; `?include_next_copies=true` adds each template's next copy. Optional `?name=` keeps lists whose name contains it, ignoring case (`%` and `_` match themselves). Unpaged by default (`data` alone); `?page=` or `?limit=` (1–100, default 20) pages it with the shared pagination `meta` and `links` — the archived lists page's listing | 200 (no lists is `data: []`; a page past the end is `data: []` and still carries `total_count`); 400 an unknown `archived` value, an out-of-range `page` or `limit`, or a blank or over-200-character `name` (`TASK_VALIDATION_ERROR`, field `name`) |
| `POST /api/task-lists/{list_id}/move` | Move a list to a new place among the lists `?archived=active` returns. Body type `task-list-moves`, attributes: `index` (0 at the top; past the end → the bottom). Answers your active lists in their new order | 200 (a `task-lists` collection); 400 a negative, non-integer or out-of-range index, an unknown attribute or another resource type (`VALIDATION_ERROR`), an out-of-range id; 404 `TASK_LIST_NOT_FOUND`; 409 `TASK_LIST_ARCHIVED` for an archived list |
| `POST /api/task-lists/{list_id}/archive` | Archive a list: read-only until unarchived. No body. Its tasks and its `position` are untouched | 200 with the list (`archived: true`, `archived_at` set); already archived → 200 unchanged, nothing recorded; 400 an out-of-range id; 404 `TASK_LIST_NOT_FOUND` |
| `POST /api/task-lists/{list_id}/unarchive` | Unarchive a list: back among the active lists in its old place, writable again; a template's copy whose journal is further ahead is listed from seven days before it, unless the system has archived that copy before. No body | 200 with the list (`archived: false`, `archived_at: null`); not archived → 200 unchanged, nothing recorded; 400 an out-of-range id; 404 `TASK_LIST_NOT_FOUND` |
| `DELETE /api/task-lists/{list_id}` | Delete a list permanently, for mistakes (archiving is the ordinary retirement). No body. Its tasks are deleted with it, open or closed, except tasks holding both a creating and a due journal, which stay as journal-only tasks (no list, position, due date or recurrence). Publishes `TaskDeleted` per deleted task, `TaskListMembershipChanged {task_list_id: [id, null]}` per kept task, with the `recurrence` it lost if it had one, then `TaskListDeleted` | 204; 400 an out-of-range id; 404 `TASK_LIST_NOT_FOUND` (a repeat delete included); 409 `TASK_LIST_ARCHIVED` (unarchive first); 409 `TASK_LIST_CHANGED` when another request held the list — re-read and retry |
| `GET /api/task-lists/{list_id}/history` | The list's field-level change history, most recent first, paginated (`?page=`, `?limit=` 1–100, default 20). The shared `HistoryListResponse` shape with type `task_list_history`; field names `__created__`, `name`, `icon`, `archived_at` (null → instant archives, instant → null unarchives), `associated_journal_id` (null → id associates, id → id changes or a journal merge, id → null removes or a journal delete) | 200 (a list whose events have not been projected yet is `data: []`, not 404; an archived list is readable); 400 an out-of-range id, `page` or `limit`; 404 `TASK_LIST_NOT_FOUND` for a list unknown/not-owned |
| `GET /api/task-lists/{list_id}/tasks` | The list's **open** tasks in your manual order (`position`, then id), each in the task read shape `GET /api/tasks/{task_id}` answers (list, due date or due journal, flag, icon, contacts, `overdue`). Unpaginated; `meta.total` is the count | 200 (an empty list is `data: []`, `meta.total: 0`; an archived list is readable, each row's `task_list.archived` true); 400 an out-of-range id; 404 `TASK_LIST_NOT_FOUND` for a list unknown/not-owned |
| `GET /api/task-lists/{list_id}/tasks/completed` | The list's **done and cancelled** tasks, most recently closed first (`closed_at`, then the newest id), paginated (`?page=`, `?limit=` 1–100, default 20) with the shared pagination `meta` and `links`. Rows are the task read shape; `status` marks a cancelled one | 200 (a page past the end is `data: []` and still carries `total_count`; an archived list is readable); 400 an out-of-range id, `page` or `limit`; 404 `TASK_LIST_NOT_FOUND` for a list unknown/not-owned |

Conventions this surface pins down:

- **`icon` is the `TaskIcon` enum on the request and the response**, so the
  fixed key set is published as a named schema in the OpenAPI document (and in
  the MCP tools' schemas). Clients take the keys from there; the set is
  add-only.
- **Another user's list is a missing list.** `TaskListNotFoundError` carries the
  same message for both, and every `{list_id}` route is held to it by the
  route-coverage guard in `backend/tests/integration/api/test_task_list_ownership.py`,
  which fails when a `{list_id}` route is mounted without an ownership test.
- **A new list's place is not the client's to choose**: `position` is refused
  on create (`extra="forbid"`), and a new list is never archived.
- **Page the completed tasks (and the history) by `meta`, not by `links`.**
  `links` are absolute URLs built from the backend's own base URL, which need
  not be the origin a client reaches it through, and `next` is `null` on the
  last page. The web client asks for `current_page + 1` while
  `current_page < page_count`.
- **The listing is unpaginated** — the lists a user keeps are a sidebar-sized
  set; paging arrives with the archived lists page.
- **Only the listing and a journal's lists carry `open_task_count`.** It is
  one owner-scoped count for the whole listing (MCP `list_task_lists` answers
  the same); reading one list and the write answers return the list alone, and
  a client refetches the listing after a write rather than reading a count off
  it.
- **On update, `null` and absent differ**: `"icon": null` clears the icon,
  while an absent `icon` leaves it alone. A list must have a name, so
  `"name": null` is refused. `position` and the archive state are not
  attributes of this update; they are their own operations.
- **A list is associated with at most one journal, and a journal holds any
  number of lists.** Any of your journals may be chosen — past, future or
  cancelled — and associating never changes a task's own date. The journal is
  held `FOR KEY SHARE` before the list's row lock, the order a journal delete
  or merge takes, so an association made while the journal is being deleted
  waits and then answers `TASK_LIST_JOURNAL_NOT_FOUND`. Somebody else's journal
  and one that does not exist answer the same message. A list that is not
  yours is refused first (`TASK_LIST_NOT_FOUND`), then an archived one
  (`TASK_LIST_ARCHIVED`), then the journal. MCP `update_task_list` takes
  `associated_journal_id` and `clear_associated_journal=true` (not both).
- **An update that changes nothing records nothing**: values the list already
  has write no row and publish no event. A body naming no attribute at all is
  refused, so a client never reads a 200 as an edit that was applied.
- **Reordering is a move, not an attribute edit.** `index` counts only the
  lists the `active` listing returns — the view a person reorders — so it is not
  the stored `position`, which orders every list, archived ones, templates and
  instance lists not yet timely included. Those keep their place relative to their neighbours (so unarchiving returns a list
  near where it was), every list is then renumbered `0..N-1`, and the answer is
  the whole active order, because one move changes several positions. All the
  owner's lists are locked for the move — and by a create before it computes
  the bottom — so concurrent moves and creates serialize.
- **An archived list is read-only, and so are its tasks**: every write to one
  but unarchive — the update, the move, the delete and creating a task on it — and every
  write to a task on one — `PATCH /api/tasks/{task_id}` (text, status, flag,
  icon and due date), retarget, delete, and the contact and intermediate-journal relationship
  routes, with their MCP tools — answers 409 `TASK_LIST_ARCHIVED` (`TaskListArchivedError`), with a message
  naming unarchiving as the way out. Each list write checks
  `TaskList.ensure_writable()` right after its locked read, and each task write
  checks it, through `ensure_tasks_writable()`, on the task's list, held `FOR SHARE` for the unit of work, so even
  a no-op is refused and an archive cannot land between the check and the
  write. Creating a task on a list holds the list `FOR NO KEY UPDATE` instead,
  because its insert computes the bottom of that list under the same lock. Reads stay open, and another user's task is still a plain 404.
- **A template is not a working list.** `GET /api/task-lists` neither returns nor
  counts templates, and reading one by id, its open tasks or its completed ones
  answers 404 `TASK_LIST_NOT_FOUND`, as MCP does. Creating a task on a template,
  moving one onto it, and every write to a task on one answer 409
  `TASK_LIST_IS_TEMPLATE` (`TaskListIsTemplateError`), which comes before
  `TASK_LIST_ARCHIVED`. So does `POST .../move` on a template. Templates are
  created and read through [Task Template Endpoints](#task-template-endpoints).
- **An instance list joins the active listing once it is timely**: from its
  journal entering the dashboard's upcoming window (today to seven days ahead, in
  your timezone) until it is archived. Before that, `?archived=all`, its id and
  `GET /api/journals/{journal_id}/task-lists` still return it, and it can be
  moved by id though the answer leaves it out. One with no journal, or that
  archived itself and was unarchived, is always listed. Nothing creates an
  instance list yet.
- **`include_next_copies` is for choosing a list.** With `active`, it adds the
  next copy of each template: the earliest whose journal is today or later and
  not cancelled, skipping one the system has archived before. The app's list
  pickers ask for it; the sidebar and `/tasks` do not, and a move's `index` and
  answer never count them. The other filters ignore it. MCP `list_task_lists`
  takes it too.
- **Archive and unarchive are actions, and idempotent.** They are their own
  routes, not a `PATCH` attribute. Archiving an archived list (or unarchiving an
  active one) answers the list unchanged and records nothing, so a retry
  succeeds and `archived_at` keeps the instant the list was first archived.
- Creating a list publishes `TaskListCreated`; changing its name or icon
  publishes one `TaskListUpdated` per write, carrying `changed_fields` as
  `{field: [old, new]}` for exactly the fields that moved. Archiving and
  unarchiving publish a `TaskListUpdated` too, with one `archived_at` key:
  `[null, "<ISO instant>"]` archives, `["<ISO instant>", null]` unarchives. All
  record
  `source=ui` (REST) or `mcp`. **Moving publishes nothing**: reordering is not
  part of a list's history, and it leaves `updated_at` as it was. Deleting a
  list publishes `TaskListDeleted` (`name`, `deleted_task_count`,
  `kept_task_count`, owner and provenance), projected as the list's last
  history line, `__deleted__` with the name as its old value.
- **The history read authorises on the history rows, as the task history read
  does.** The owner stamped on the list's `field_history` rows answers first and
  the owner-scoped live row is only the fallback for a list whose events have
  not been projected yet, so the history stays readable by its owner — and only
  its owner — once lists can be deleted. `TaskListHistoryService` holds the
  check, shared with `TaskHistoryService` through `OwnerScopedHistory`, so the
  endpoint and `get_task_list_history` cannot answer it differently. Reorders
  and task changes are not in it; a task's changes are on the task's own
  history.
- The matching MCP tools are `create_task_list`, `update_task_list`,
  `get_task_list`, `list_task_lists`, `move_task_list`, `archive_task_list`,
  `unarchive_task_list`, `delete_task_list` (answers `deleted`, `task_list_id`,
  `deleted_task_ids`, `kept_task_ids` and `recurrence_cleared_task_ids`, none
  of which the REST 204 carries), `get_task_list_history` and
  `list_task_list_tasks`, documented in their
  docstrings and parameter schemas. Reordering a list's **tasks** is
  `reorder_list_tasks(task_list_id, task_ids, after_task_id?, before_task_id?)`
  (ITER21-001 Phase 25, user decision): the named open tasks move as one block,
  in the order given, to the top, directly after one open task or directly
  before one, and every other open task keeps its order — so it covers the REST
  route's single move and a whole new order alike. It answers the list's open
  tasks in their new order, records nothing, and refuses a duplicate, both
  anchors, an anchor inside the block, or any id that is not an open task on
  the list (another user's included, indistinguishably) as a "Task error". `update_task_list` clears the icon with
  `clear_icon=true`, because a tool cannot tell a null argument from an omitted
  one. Their integer arguments (`task_list_id`, `index`) take only JSON
  integers, as REST does: `true` or `"1"` is refused rather than read as `1`.
- **A list's tasks are two reads on REST, one on MCP.** The open tasks are the
  list's working set and come back whole; the done and cancelled ones grow
  without bound and are paged. The list page loads them at different times —
  its Completed group is collapsed and fetched when opened — so they are two
  routes, rather than one route whose pagination changes with a filter. Both
  resolve the list first, so another user's list is a 404 rather than an empty
  answer (the repository reads an unowned list as empty). `list_task_list_tasks`
  answers the list, its open tasks and, unless `include_completed` is false, a
  completed page in one call: `page` and `limit` always page the completed
  tasks, and page the open tasks too when `page_open_tasks` is true. Each
  section reports its own `total_count`.
- **A journal's lists** are read from the journal:
  `GET /api/journals/{journal_id}/task-lists` (MCP `list_journal_task_lists`).
  Every associated list comes back, archived ones included and listed after
  the active ones, each with every open task in manual order and its open and
  completed counts; the completed rows stay on the list's own completed read.
  It is unpaged and costs the same statements whatever the number of lists or
  tasks. Its 404 is the journal's, so another user's journal answers exactly
  as a missing one.

## Task Template Endpoints

A task template is a reusable list of tasks that other lists are copied from
(ITER21-007). It is stored as a task list, so its id is a task list id, but it has
its own resource, `task-templates`, because no working-list read returns one. It is
unrelated to the outdoor `activity-templates`.

| Verb + path | Purpose | Status |
|---|---|---|
| `POST /api/task-templates` | Create a template with no tasks, attached to no series. Body type `task-templates`, attributes: `name`, optional `icon`. Publishes `TaskListCreated` | 201 with the template; 400 a blank or over-200-character name (`TASK_VALIDATION_ERROR`, `meta.field` = `name`), an icon outside the fixed set, an unknown attribute or another resource type (`VALIDATION_ERROR`) |
| `GET /api/task-templates` | Your templates by archived state, without their tasks. Optional `?archived=active\|archived\|all` (default `active`): `active` and `all` oldest first, `archived` most recently archived first. Unpaged | 200 (none is `data: []`); 400 an unknown `archived` value |
| `GET /api/task-templates/{template_id}` | Read one template with its tasks, archived or not: the shared attributes below, and `tasks` in your order | 200; 400 an out-of-range id; 404 `TASK_TEMPLATE_NOT_FOUND` |

- **Every answer carries** `name`, `icon`, `archived`, `archived_at`, `task_count`,
  `copy_count`, `attached_series` and timestamps. `copy_count` is how many of your
  lists were copied from it, ordinary and instance, archived ones included.
  `attached_series` is `{id, name, regeneration_mode}` (`each_journal` or
  `after_previous`), or `null`.
- **A template's task is a plain object**, `{id, text, flagged, icon, contacts}`, not a
  `tasks` resource: it has no status, date, journal or recurrence to show.
- **A missing template, another user's, and a list that is not a template** answer the
  same 404. Template routes are held to it by the same route-coverage guard as
  `{list_id}` ones.
- **MCP**: `create_task_template`, `list_task_templates` and `get_task_template` answer the same fields, flat.

## Contact Important Date Endpoints

```
POST   /api/contacts/{contact_id}/important-dates
PUT    /api/contacts/{contact_id}/important-dates/{date_id}
DELETE /api/contacts/{contact_id}/important-dates/{date_id}
```

- **The date is edited as a whole resource, not field by field.** Every other
  contact sub-resource — methods, addresses, notes — is edited through
  `PATCH .../{id}/fields/{field_name}`, one field per call. An important date
  cannot be, because its fields constrain each other: `precision` decides which
  of `year`/`month`/`day` may be present *and* which must be, and `date_type`
  decides whether `custom_date_type_id` may be set at all. Both rules are
  enforced by `ImportantDateAttributes` in the request schema and again by
  `ImportantDate.__post_init__` in the domain. Turning a year-only 2020 into a
  full-precision 9 March 2015 means moving four fields at once; any
  field-at-a-time sequence passes through a state both layers reject, so the
  edit would be impossible to express rather than merely awkward. `PUT` rather
  than `PATCH` because the body is always the date's complete attributes.
- **A custom type must be the contact owner's own.** `custom_date_type_id`
  naming another user's type answers 404 `CUSTOM_DATE_TYPE_NOT_FOUND`, exactly
  as a missing type does, here and on the whole-contact `POST` / `PUT`; nothing
  is written. `/api/custom-date-types` lists, creates and deletes only the
  session user's types.
- **The path id wins over the body id.** `ImportantDateUpdateData` accepts an
  optional `id` so the request reads as a JSON:API resource, but the converter
  takes the id from the URL. A body id that disagreed with the path would
  otherwise quietly decide which row got written.
- **All three answer with the whole contact** (`ContactResponse`), matching the
  address and method endpoints, so a client can replace its cached contact from
  the response to a write against one date. `DELETE` answers 204.
- **A date id that is unknown, or belongs to another contact, is 422**
  `CONTACT_VALIDATION_ERROR` — the same answer
  `DELETE /{contact_id}/addresses/{address_id}` gives for an unknown address.
  A missing *contact* is 404 `CONTACT_NOT_FOUND`. Retyping a second date as the
  birthday is 409 `DUPLICATE_BIRTHDAY`, from the `uq_contact_birthday` partial
  unique index; editing the contact's existing birthday is not a second
  birthday and is allowed.
- **Editing writes per-field history.** The service publishes
  `ImportantDateUpdated` carrying `changed_fields`, projected through
  `_rows_from_changed_fields`, so the feed shows `year: 1990 → 1991` rather
  than a bare status marker. The add and delete markers either side of it are
  unchanged. A submitted date identical to the stored one writes nothing at
  all. The whole-contact save runs the same body for a date it matches, so an
  MCP edit writes the same rows (#1524).

### Why these exist

Until LOCAL-176 the only way to change an important date was the whole-contact
`PUT /api/contacts/{id}`, which replaced the date list wholesale: every date was
deleted and re-inserted, so ids churned on each save and the per-item events
were flagged `affects_history=False` — leaving an edit with no trace in the
feed. The contact detail page's Important Dates card was the last UI writing
through that route.

## The whole-contact save reconciles its sub-resources

`PUT /api/contacts/{id}` and the MCP `update_contact` tool both hand
`ContactService.update_contact` the whole desired state of a contact's methods,
addresses, notes, tags and important dates. Since #1524 that state is reached
by a **reconcile** rather than by replacement:

- **A submitted item is matched to a stored row** by `id` — which the REST
  converter preserves on every nested resource — or, for an important date, by
  its `date_type` and custom type, since the MCP schema carries no id and a
  contact has at most one birthday. Notes are matched by id alone: content is a
  note's payload, not a key, so a new note is never mistaken for an edit of the
  one already there.
- **A matched row is updated in place and keeps its id.** What moved is
  published exactly as the per-item endpoints publish it: `method_{id}_{field}`
  keys on the aggregate `ContactUpdated` for methods, addresses and notes, and
  `ImportantDateUpdated` for a date. A submitted item identical to the stored
  one is not written at all.
- **In-place updates are ordered around the unique indexes.** Postgres checks
  `ix_contact_methods_primary_unique`, `ix_contact_methods_email_unique` and
  `uq_contact_birthday` row by row, and being partial they cannot be deferred,
  so moving the primary flag or the birthday between two rows would fail in the
  wrong order. A row that lets a value go is updated before the row that takes
  it. Two rows *swapping* emails have no such order, so the first of them is
  re-created — deleted before the updates and re-inserted after — which is safe
  because nothing references a method row by id. Its edit is still reported,
  as `method_{new_id}_value`, so both halves of a swap reach the feed.
- **An added or removed item is recorded on the list's aggregate key** —
  `contact_methods`, `addresses`, `notes` or `important_dates` on the
  `ContactUpdated` — and the per-item add events keep `affects_history=False`,
  so a bulk save still writes no spurious "created" markers (ITER12-003
  Phase 2, locked by `test_bulk_update_produces_no_spurious_subentity_markers`).
  The aggregate key is written **only** when the save added or removed
  something, and it names the items either side (`birthday:1990-03-09`)
  rather than counting them, so a same-count swap — a retyped date, a replaced
  note — is recorded too. A matched edit is described by its per-field rows
  alone, with no aggregate row beside it, which is what a field-level `PATCH`
  writes. Consumers read only the key's presence: the daily-summary
  invalidation treats it as "a date may have gone", and handles
  `ImportantDateUpdated` itself by testing the date as it read before and
  after the edit.
- **Tags are the exception**: a tag has no fields of its own to edit, so a
  submitted set still replaces the stored one and shows one aggregate `tags`
  row.

The reconcile helpers live in
`backend/app/core/contacts/services/contact_subentity_sync.py`, which is also
where the `{prefix}_{id}_{field}` key format the history projection decodes is
written.

**MCP names its changes; the service applies them under the row lock.** The
tool hands the service a `ContactPatch` (`contact_patch.py`) through
`patch_contact`, never a whole contact built from a read of its own. The patch
names the scalar fields the request gave, and its child changes are named too:
`email`/`phone` edit the primary method of that type in place (or add one) and
leave every other method alone, `notes` appends, `important_dates` is the
caller's whole list and `tags` the whole set, as their descriptions say. The
service applies the patch to the contact as it reads it **after** taking the
contact's row lock, so nothing the request did not name - a scalar or a row
another writer added in between - can be overwritten (#1557; see
[Domain Architecture → Read-modify-write](domain-architecture.md)). Before
#1524 the tool passed a list holding only the new value, which the service
rightly read as the whole desired state — so setting an email deleted the
phone, and adding a note deleted every note already there.


## Authentication Guidelines

### Session-Based Authentication

- Use Starlette SessionMiddleware for session management
- Store session data securely with proper encryption
- Implement session timeout and renewal
- Handle concurrent sessions appropriately
- Provide clear authentication error responses

### Security Considerations

- Use HTTPS in production environments
- Implement proper CSRF protection
- Validate all input parameters
- Log authentication events for audit trails
- Handle rate limiting for authentication endpoints

## API Documentation

### OpenAPI Integration

- Use FastAPI's automatic OpenAPI generation
- Provide clear descriptions for all endpoints
- Include example requests and responses
- Document error responses and status codes
- Use tags to organize endpoints by domain

### Documentation Best Practices

- Write clear, concise endpoint descriptions
- Include parameter validation rules
- Provide realistic example data
- Document authentication requirements
- Keep documentation up-to-date with code changes

## Related Documents

- [Architecture Overview](../architecture.md) - High-level system architecture and API principles
- [AI Guidelines](../../AGENTS.md) - API development standards and guidelines
- [Technology Stack](./technology-stack.md) - API technology choices and frameworks
- [Domain Architecture](./domain-architecture.md) - Domain layer patterns and business logic
- [Testing Strategy](./testing-strategy.md) - API testing patterns and validation
- [Frontend Design](./frontend-design.md) - Frontend API integration patterns
- [Security & Performance](./security-performance.md) - API security considerations
- [Deployment Guide](./deployment-guide.md) - API deployment and configuration
