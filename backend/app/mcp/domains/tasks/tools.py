"""Tasks domain MCP tools.

A task is a short commitment, either on one of the user's lists — undated, due
on a date, or due in a future journal — or anchored to two of their journals:
the one it arose in, and the future-dated one where it matters. ``create_task``
takes either placement, and both journal anchors are its arguments because an
AI client has no path to take the first from, unlike the REST surface.

The tools are controller-equivalent and stay that way: they open **no**
transaction and enforce **no** invariant of their own — only which placement a
create's arguments describe, which is argument parsing, not a rule. Every rule —
the list and any journal named exist and are the acting user's, the list is not
archived, a due date is today or later, the due journal is future-dated at the moment
it is set, referenced contacts exist, and the status transition is one the
lifecycle permits — belongs to ``TaskService``, which owns the commit. That is
what makes the answers here identical to the endpoint's rather than merely
similar.

**No parameter sets "now".** The service takes one so a test can stand either
side of a local midnight; exposing it would make the future-dated rule opt-out
for any caller, so it is absent here and the transport rejects it as an unknown
argument.
"""

import datetime
from typing import Annotated

from core_shared.models.history import Provenance
from core_shared.models.tasks import (
    DEFAULT_UPCOMING_DAYS_AHEAD,
    MAX_UPCOMING_DAYS_AHEAD,
    JournalTaskGroups,
    TaskIcon,
    TaskLinkRole,
    TaskStatus,
    TaskValidationError,
    UpcomingTasks,
)
from fastmcp import FastMCP
from fastmcp.tools import tool
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.common.identifiers import INT32_MAX
from app.core.history.services.task_history_service import TaskHistoryService
from app.core.tasks.services.task_read_service import TaskReadService
from app.core.tasks.services.task_service import TaskService
from app.mcp.domains.tasks.placement import (
    InJournals,
    OnList,
    resolve_create_placement,
)
from app.mcp.domains.tasks.read_models import (
    task_mcp_fields,
    task_read_mcp,
    upcoming_task_mcp,
)
from app.mcp.domains.tasks.schemas import (
    GroupedTaskMCP,
    JournalTasksResponse,
    TaskContactLinkResponse,
    TaskDeletedResponse,
    TaskGroupsMCP,
    TaskHistoryEntryMCP,
    TaskHistoryResponse,
    TaskJournalLinkResponse,
    TaskMCP,
    TaskReadMCP,
    TaskRemovedFromListMCP,
    UpcomingTasksResponse,
    UpcomingWindowMCP,
)
from app.mcp.domains.tasks.task_list_tools import (
    archive_task_list,
    create_task_list,
    delete_task_list,
    get_task_list,
    get_task_list_history,
    list_journal_task_lists,
    list_task_list_tasks,
    list_task_lists,
    move_task_list,
    reorder_list_tasks,
    unarchive_task_list,
    update_task_list,
)
from app.mcp.domains.tasks.task_template_tools import (
    create_task_template,
    get_task_template,
    list_task_templates,
)
from app.mcp.shared.annotations import (
    ADDITIVE_WRITE,
    DESTRUCTIVE_WRITE,
    IDEMPOTENT_WRITE,
    READ_ONLY,
)
from app.mcp.shared.arguments import JsonBool, JsonIntOnly, JsonIsoDate
from app.mcp.shared.decorators import mcp_unified_error_handler
from app.mcp.shared.dependencies import (
    get_async_connection,
    get_current_user_id,
    get_task_history_service,
    get_task_read_service,
    get_task_service,
    mcp_depends,
)
from app.shared.patch import UNSET, Unset


def _contact_link(
    task_id: int, contact_id: int, *, linked: bool, changed: bool
) -> TaskContactLinkResponse:
    """The answer both link tools give.

    ``linked`` is the *resulting state* and ``changed`` says whether this call
    moved a row. Both are needed because the operations are idempotent: without
    ``changed`` an agent could not tell a fresh link from a no-op, and without
    ``linked`` it would have to infer the state from which tool it called. There
    is no read tool yet to ask instead.
    """
    return TaskContactLinkResponse(
        task_id=task_id, contact_id=contact_id, linked=linked, changed=changed
    )


def _journal_link(
    task_id: int, journal_id: int, *, attached: bool, changed: bool
) -> TaskJournalLinkResponse:
    """The answer both intermediate-journal tools give.

    ``attached`` is the *resulting state* and ``changed`` says whether this call
    moved a row, for the reason the contact tools carry the same pair: the
    operations are idempotent, so without ``changed`` an agent could not tell a
    fresh link from a no-op, and without ``attached`` it would have to infer the
    state from which tool it called.

    **These two tools return the pair rather than the task**, which the
    task-returning tools now carry a trail on. Answering with the whole task
    would mean re-reading the trail on every link call to say something the
    caller did not ask about, and would hide the one fact it did: whether this
    call moved a row.
    """
    return TaskJournalLinkResponse(
        task_id=task_id, journal_id=journal_id, attached=attached, changed=changed
    )


@tool(annotations=ADDITIVE_WRITE)
@mcp_unified_error_handler("create_task", "task")
async def create_task(
    text: Annotated[
        str, Field(description="The commitment, as plain text. Required and non-empty.")
    ],
    task_list_id: Annotated[
        Annotated[int, Field(ge=1, le=INT32_MAX), JsonIntOnly] | None,
        Field(
            description=(
                "The list to put the task on, at the bottom. A task on a list has "
                "no creating journal: give it a due_date or a due_journal_id "
                "(never both), or leave it undated. The list must be yours and "
                "not archived."
            )
        ),
    ] = None,
    due_date: Annotated[
        JsonIsoDate | None,
        Field(
            description=(
                "Only for a task on a list: the day it is due, as YYYY-MM-DD. "
                "Must be today or later in the user's timezone. Never together "
                "with due_journal_id. Omit for an undated task."
            )
        ),
    ] = None,
    creating_journal_id: Annotated[
        int | None,
        Field(
            ge=1,
            le=INT32_MAX,
            description=(
                "For a task in journals: the journal the commitment arose in — "
                "the entry you were reading or writing when it came up. Never "
                "changes. Give it with due_journal_id, and without task_list_id."
            ),
        ),
    ] = None,
    due_journal_id: Annotated[
        int | None,
        Field(
            ge=1,
            le=INT32_MAX,
            description=(
                "The journal the task is due in. Must be an existing journal of "
                "yours dated in the future: today is not the future, and a "
                "multi-day journal already under way is dated by the day it "
                "started. Create the journal first if the day you want has none. "
                "For a task in journals, give it with creating_journal_id; for a "
                "task on a list, give it with task_list_id instead of a due_date."
            ),
        ),
    ] = None,
    contact_ids: Annotated[
        list[Annotated[int, Field(ge=1, le=INT32_MAX)]] | None,
        Field(
            description=(
                "Optional ids of contacts this task involves. Duplicates are "
                "ignored; every id must be an existing contact."
            )
        ),
    ] = None,
    flagged: Annotated[
        JsonBool,
        Field(
            description=(
                "true to create the task flagged as one that matters. A JSON "
                "boolean. Either placement. Omit for an unflagged task."
            )
        ),
    ] = False,
    icon: Annotated[
        TaskIcon | None,
        Field(
            description=(
                "An icon from the fixed set of keys. Either placement. Omit for "
                "a task with no icon."
            )
        ),
    ] = None,
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskMCP:
    """
    Create a task: something to do, either on a list or in journals.

    Say where it goes in one of two ways:

    - **On a list:** task_list_id, and optionally either a due_date
      (YYYY-MM-DD, today or later) or a due_journal_id (a future journal of
      yours, such as the trip a packing list is for) — never both. The task
      joins the bottom of the list and has no creating journal. Use this for
      anything not tied to the journal entry it came up in, such as a packing
      list or a shopping list.
    - **In journals:** creating_journal_id (where it came up) and due_journal_id
      (the future journal it is due in), with no list and no due_date. To make
      such a task due on a particular day, that day's journal must already
      exist. The creating and due journal may be the same one.

    Either way it can start flagged and with an icon, so set them here rather
    than with a follow-up update_task.

    Any other mix is refused, naming the argument to change, before anything is
    written. Other rejections are actionable rather than generic: a list or
    journal that does not exist or is not yours is reported as not found, an
    archived list says to unarchive it, a past due date comes back with today's
    date, and a due journal that is not future-dated comes back with both its
    date and today's.
    """
    user_id = await get_current_user_id()
    placement = resolve_create_placement(
        creating_journal_id=creating_journal_id,
        due_journal_id=due_journal_id,
        task_list_id=task_list_id,
        due_date=due_date,
    )

    # A task an assistant created has to read as one an assistant created. The
    # service defaults to ``SYSTEM``, so saying nothing here would make an
    # agent's work indistinguishable from an internal one in the user's own
    # history — the distinction the activity-history specification asks for by
    # name.
    match placement:
        case OnList():
            created, trail = await task_service.create_list_task_with_trail(
                user_id=user_id,
                task_list_id=placement.task_list_id,
                text=text,
                transaction=db_connection,
                due_date=placement.due_date,
                due_journal_id=placement.due_journal_id,
                contact_ids=contact_ids,
                flagged=flagged,
                icon=icon,
                source=Provenance.MCP,
                changed_by="mcp",
            )
        case InJournals():
            created, trail = await task_service.create_task_with_trail(
                user_id=user_id,
                creating_journal_id=placement.creating_journal_id,
                due_journal_id=placement.due_journal_id,
                text=text,
                transaction=db_connection,
                contact_ids=contact_ids,
                flagged=flagged,
                icon=icon,
                source=Provenance.MCP,
                changed_by="mcp",
            )
    return task_mcp_fields(created, trail)


@tool(annotations=IDEMPOTENT_WRITE)
@mcp_unified_error_handler("set_task_status", "task")
async def set_task_status(
    task_id: Annotated[
        int, Field(ge=1, le=INT32_MAX, description="The id of the task to change.")
    ],
    status: Annotated[
        TaskStatus,
        Field(
            description=(
                "The status to move the task to. 'not_done' is outstanding, "
                "'done' is met, 'cancelled' is no longer relevant."
            )
        ),
    ],
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskMCP:
    """
    Mark a task done, not done, or cancelled.

    No journal is involved: marking a task done or cancelled needs no journal
    and creates no journal link, so a task whose due journal has already passed
    can still be completed or cancelled where it stands.

    Done is reversible — a task marked done can be moved back to not done.

    A task **on a list** (task_list_id set) moves between any statuses: a done
    or cancelled list task is reopened right here by setting not_done, with no
    retarget. A cancelled **journal-only** task is not left this way: it is
    reopened by **retargeting** it onto a new future journal, which returns it
    to not done, so asking here for not_done or done on a cancelled journal-only
    task is refused and the message says what to do instead. Setting the status
    a task already has changes nothing.

    Marking a **recurring** task done leaves its next copy, not done, in the same
    place on its list. One that recurs in a journal series is copied into the
    series' next journal; if there is none, no copy is made and
    stopped_series_name in the answer names the series, so tell the user the task
    will not come back. Cancelling a recurring task ends its recurrence. To skip
    one occurrence of a task that recurs in a journal series, cancel its event in
    that series instead: that cancels the task due in it and leaves the next copy
    in the following journal. No other recurring task is skipped that way.
    Setting a task that its event
    cancelled back to not done or done leaves the routine with that copy, or
    with the task itself when there is no copy or the copy's event was cancelled
    too.
    Moving a done recurring task back to not done leaves the next copy as it is,
    and the task itself stops recurring: the routine carries on from the copy,
    so tell the user the next one is still there. If the copy was cancelled by
    hand, the routine had already ended and neither recurs. If its event was
    cancelled, the routine still carries on from it. If the copy was deleted,
    the task keeps recurring.

    A task on an archived list is read-only, as the list is: this is refused,
    even when it would change nothing, until the list is unarchived.
    """
    user_id = await get_current_user_id()

    updated, trail = await task_service.set_status_with_trail(
        user_id=user_id,
        task_id=task_id,
        status=status,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return task_mcp_fields(updated, trail)


@tool(annotations=IDEMPOTENT_WRITE)
@mcp_unified_error_handler("link_task_to_contact", "task")
async def link_task_to_contact(
    task_id: Annotated[
        int, Field(ge=1, le=INT32_MAX, description="The id of the task to link.")
    ],
    contact_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description=(
                "The id of the contact the task involves. Must be an existing contact."
            ),
        ),
    ],
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskContactLinkResponse:
    """
    Reference a contact from a task.

    The link is a **plain reference** and nothing more: unlike a journal-contact
    link, it records no relationship type, no role and no attendance status, so
    there is nothing to send but the two ids. Contacts are never inferred from
    the task text — a person is on a task only because somebody linked them.

    Contact links can be changed in any status, including on a task that is
    already done or cancelled. Linking a contact that is already linked is
    accepted and changes nothing, so a retry is safe.

    A task on an archived list is read-only, as the list is: this is refused,
    even when it would change nothing, until the list is unarchived.
    """
    user_id = await get_current_user_id()

    changed = await task_service.link_contact(
        user_id=user_id,
        task_id=task_id,
        contact_id=contact_id,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return _contact_link(task_id, contact_id, linked=True, changed=changed)


@tool(annotations=DESTRUCTIVE_WRITE)
@mcp_unified_error_handler("unlink_task_from_contact", "task")
async def unlink_task_from_contact(
    task_id: Annotated[
        int, Field(ge=1, le=INT32_MAX, description="The id of the task to unlink.")
    ],
    contact_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description="The id of the contact to stop referencing.",
        ),
    ],
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskContactLinkResponse:
    """
    Stop referencing a contact from a task.

    Removes the link only — the contact and the task are both left alone, and no
    journal is involved. Works in any status, and unlinking a contact that is
    not linked is accepted rather than refused, so a retry is safe. Deleting the
    contact itself removes its task links automatically, so this is not needed
    for that.

    A task on an archived list is read-only, as the list is: this is refused,
    even when it would change nothing, until the list is unarchived.
    """
    user_id = await get_current_user_id()

    changed = await task_service.unlink_contact(
        user_id=user_id,
        task_id=task_id,
        contact_id=contact_id,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return _contact_link(task_id, contact_id, linked=False, changed=changed)


@tool(annotations=IDEMPOTENT_WRITE)
@mcp_unified_error_handler("retarget_task", "task")
async def retarget_task(
    task_id: Annotated[
        int, Field(ge=1, le=INT32_MAX, description="The id of the task to retarget.")
    ],
    due_journal_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description=(
                "The journal the task should now be due in. Must be an existing "
                "journal of yours dated in the future: today is not the future, "
                "and a multi-day journal already under way is dated by the day "
                "it started. The rule is re-checked here whatever the task's "
                "current status, so create the journal first if the day you "
                "want has none."
            ),
        ),
    ],
    acknowledge_reopen: Annotated[
        JsonBool,
        Field(
            description=(
                "Confirms that reopening a task which is already done is "
                "intended. Without it, retargeting a done task that is not on "
                "a list is refused. Ignored for a task that is not done or is "
                "cancelled, neither of which needs confirming, and for a task "
                "on a list, which keeps its status. Must be a JSON boolean — 1, "
                '"true" and "yes" are refused rather than treated as a '
                "confirmation."
            )
        ),
    ] = False,
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskMCP:
    """
    Move a task to a different due journal, keeping the one it is leaving.

    This is how a deadline is extended, and it is how a cancelled journal-only
    task is reopened — it is what set_task_status tells you to do when it
    refuses to leave cancelled. A task on a list needs no retarget to reopen:
    set_task_status with not_done does it. The previous due journal is kept
    automatically as an intermediate journal, so the trail of a
    repeatedly-deferred task stays visible on the journals it passed through.
    update_task with due_journal_id does the same.

    Retargeting a task that is not on a list always leaves it **not done**. For
    a task that is already done that means reopening it, which is rarely what
    moving a date was meant to do, so it is refused unless acknowledge_reopen
    is true; the refusal says so. A cancelled task needs no such confirmation.

    Asking for the journal the task is already due in changes nothing at all.
    The journal the task is *leaving* is never checked, so a task whose due
    journal has already passed can be moved onto a future one.

    A task on an archived list is read-only, as the list is: this is refused,
    even when it would change nothing, until the list is unarchived.

    A task on a list keeps its status, whatever it is: changing a list task's
    date never reopens or closes it, so a done or cancelled one moves and stays
    closed, with no acknowledgement. One that is undated, or due on a date, is
    given the journal (the date is replaced).
    """
    user_id = await get_current_user_id()

    retargeted, trail = await task_service.retarget_due_journal_with_trail(
        user_id=user_id,
        task_id=task_id,
        due_journal_id=due_journal_id,
        transaction=db_connection,
        acknowledge_reopen=acknowledge_reopen,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return task_mcp_fields(retargeted, trail)


@tool(annotations=IDEMPOTENT_WRITE)
@mcp_unified_error_handler("move_task_to_list", "task")
async def move_task_to_list(
    task_id: Annotated[
        int,
        Field(ge=1, le=INT32_MAX, description="The id of the task to move."),
        JsonIntOnly,
    ],
    task_list_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description=(
                "The list to put the task on: one of yours, not archived. Must "
                "be a JSON integer."
            ),
        ),
        JsonIntOnly,
    ],
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskMCP:
    """
    Put a task on one of your lists, or move it from one list to another.

    The task joins the bottom of the list. A journal-only task added to a list
    keeps its journals and its due journal, and stops lapsing: past its date it
    is overdue on the list instead. A list task moved to another list keeps its
    due date or due journal. Status, flag, icon and contacts are kept either
    way, and a task in any status may move.

    Moving a task to the list it is already on changes nothing. A task on an
    archived list cannot leave it, and an archived list takes no task, until
    it is unarchived. An unknown list, or another user's, is not found. If the
    task moved to another list while this call waited, it is refused: read the
    task again and retry.
    """
    user_id = await get_current_user_id()

    moved, trail = await task_service.move_to_list_with_trail(
        user_id=user_id,
        task_id=task_id,
        task_list_id=task_list_id,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return task_mcp_fields(moved, trail)


@tool(annotations=IDEMPOTENT_WRITE)
@mcp_unified_error_handler("remove_task_from_list", "task")
async def remove_task_from_list(
    task_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description="The id of the task to take off its list.",
        ),
        JsonIntOnly,
    ],
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
    task_read_service: TaskReadService = mcp_depends(get_task_read_service),
) -> TaskRemovedFromListMCP:
    """
    Take a task off its list, making it a journal-only task.

    Only a task holding both a creating journal and a due journal can leave its
    list, because a task off every list lives between those two journals. A
    task without both cannot be removed: move it to another list, cancel it or
    delete it instead. The task keeps its journals, status, flag, icon and
    contacts.

    The answer is the task as get_task reads it, and says whether it is now
    **lapsed**: off its list it follows the journal-only rule again, so a task
    whose due journal has already ended, or was cancelled, is lapsed the moment
    it leaves. Tell the user when that happens.

    A recurring task stops recurring when it leaves, because only a task on a
    list can recur; recurrence_cleared says whether this call did that, so tell
    the user. If the task was already completed, the next copy it left is a
    separate task: it stays on its list and keeps recurring.

    Removing a task that is on no list changes nothing. A task on an archived
    list cannot leave it until the list is unarchived. If the task left its
    list while this call waited, it is refused: read the task again and retry.
    """
    user_id = await get_current_user_id()

    cleared = await task_service.remove_from_list(
        user_id=user_id,
        task_id=task_id,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    model = await task_read_service.read_model(user_id, task_id)
    return TaskRemovedFromListMCP(
        **task_read_mcp(model).model_dump(), recurrence_cleared=cleared is not None
    )


@tool(annotations=IDEMPOTENT_WRITE)
@mcp_unified_error_handler("update_task", "task")
async def update_task(
    task_id: Annotated[
        int, Field(ge=1, le=INT32_MAX, description="The id of the task to change.")
    ],
    text: Annotated[
        str | None,
        Field(
            description=(
                "The task's new text. Replaces the existing text entirely — "
                "send the whole commitment, not an addition to it. Non-empty. "
                "Omit to keep it."
            )
        ),
    ] = None,
    flagged: Annotated[
        JsonBool | None,
        Field(
            description=(
                "true to flag the task as one that matters, false to unflag "
                "it. A JSON boolean. Omit to keep it."
            )
        ),
    ] = None,
    icon: Annotated[
        TaskIcon | None,
        Field(description="A new icon from the fixed set of keys. Omit to keep it."),
    ] = None,
    clear_icon: Annotated[
        JsonBool,
        Field(description="Remove the task's icon. Cannot be combined with icon."),
    ] = False,
    due_date: Annotated[
        JsonIsoDate | None,
        Field(
            description=(
                "Only for a task on a list: its new due day, as YYYY-MM-DD. "
                "Must be today or later in the user's timezone. Refused for a "
                "task due in a journal. Omit to keep it."
            )
        ),
    ] = None,
    clear_due_date: Annotated[
        JsonBool,
        Field(
            description=(
                "Remove a list task's due date, leaving it undated. Cannot be "
                "combined with due_date."
            )
        ),
    ] = False,
    due_journal_id: Annotated[
        Annotated[int, Field(ge=1, le=INT32_MAX), JsonIntOnly] | None,
        Field(
            description=(
                "The journal the task should now be due in. Must be an existing "
                "journal of yours dated in the future (today is not the "
                "future). The journal it leaves is kept as an intermediate "
                "journal. A task on a list keeps its status, and a due date it "
                "has is replaced. A task not on a list becomes not done, as "
                "retarget_task does: a done one only with acknowledge_reopen. "
                "Omit to keep it."
            ),
        ),
    ] = None,
    clear_due_journal: Annotated[
        JsonBool,
        Field(
            description=(
                "Remove a list task's due journal, leaving it undated; the "
                "journal is kept as an intermediate journal. Refused for a task "
                "not on a list, which must stay due in a journal. Cannot be "
                "combined with due_journal_id."
            )
        ),
    ] = False,
    acknowledge_reopen: Annotated[
        JsonBool,
        Field(
            description=(
                "Confirms that moving a done task that is not on a list to a "
                "new due_journal_id reopens it. Without it that move is "
                "refused. Ignored otherwise: a task on a list keeps its status."
            )
        ),
    ] = False,
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskMCP:
    """
    Change a task's own fields, in any status: reword it, flag or unflag it,
    set, change or remove its icon, set, change or clear a list task's due
    date, or move any task's due journal.

    Only the arguments you supply are changed, and everything you supply in
    one call is one change. Name at least one; values the task already has
    change nothing. To remove the icon pass clear_icon=true rather than a null
    icon, and to remove the due date pass clear_due_date=true, since an omitted
    argument means "keep it".

    A due date belongs to a task on a list. Changing it is a plain edit: no
    confirmation, and the status is kept — a done or cancelled task is
    re-dated, not reopened (use set_task_status for that). A date you set must
    be today or later in the user's timezone; an overdue task's own date can be
    resent unchanged. Setting one on a task due in a journal replaces the
    journal, which is kept as an intermediate journal. A task with no list
    cannot be given a due date; clearing one it does not have changes nothing.

    A due journal works the same way on a task on a list: set it, change it or
    clear it (clear_due_journal=true) as a plain edit — the status is kept, a
    due date is replaced, and the journal it leaves is kept as an intermediate
    journal. The journal you set must be dated in the future. On a task that
    is not on a list, a new due journal is a retarget, exactly as retarget_task
    does it: the task becomes not done, a done one only with
    acknowledge_reopen=true, and its due journal cannot be cleared. Sending
    both a due_date and a due_journal_id is refused: a task has one or the
    other.

    Every task takes a flag and an icon — journal-only tasks included, and
    tasks that are done, cancelled, or whose due journal has already passed.
    The flag marks a task as one that matters; it does not reorder a list and
    there are no priority levels. Text is editable at any time and in any
    status too: nothing about a task's state makes its wording unfixable.

    The status is not changed here, except by a journal-only task's retarget:
    use set_task_status. Apart from the journal a due-journal change leaves,
    no journal is linked — use the journal link tools for that.

    A task on an archived list is read-only, as the list is: this is refused,
    even when it would change nothing, until the list is unarchived.
    """
    # Argument shape, not a domain rule: the clear flag exists only because a
    # tool cannot tell a null argument from an omitted one.
    if clear_icon and icon is not None:
        raise TaskValidationError(
            "icon", "Pass either an icon or clear_icon=true, not both"
        )
    if clear_due_date and due_date is not None:
        raise TaskValidationError(
            "due_date", "Pass either a due_date or clear_due_date=true, not both"
        )
    if clear_due_journal and due_journal_id is not None:
        raise TaskValidationError(
            "due_journal_id",
            "Pass either a due_journal_id or clear_due_journal=true, not both",
        )
    if (
        text is None
        and flagged is None
        and icon is None
        and not clear_icon
        and due_date is None
        and not clear_due_date
        and due_journal_id is None
        and not clear_due_journal
    ):
        raise TaskValidationError(
            "update",
            "Name a change: new text, flagged, a new icon, clear_icon=true, a "
            "due_date, clear_due_date=true, a due_journal_id or "
            "clear_due_journal=true",
        )

    user_id = await get_current_user_id()
    icon_change: TaskIcon | None | Unset = UNSET
    if clear_icon:
        icon_change = None
    elif icon is not None:
        icon_change = icon
    due_date_change: datetime.date | None | Unset = UNSET
    if clear_due_date:
        due_date_change = None
    elif due_date is not None:
        due_date_change = due_date
    due_journal_change: int | None | Unset = UNSET
    if clear_due_journal:
        due_journal_change = None
    elif due_journal_id is not None:
        due_journal_change = due_journal_id

    updated, trail = await task_service.update_task_with_trail(
        user_id=user_id,
        task_id=task_id,
        text=text,
        flagged=flagged,
        icon=icon_change,
        due_date=due_date_change,
        due_journal_id=due_journal_change,
        acknowledge_reopen=acknowledge_reopen,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return task_mcp_fields(updated, trail)


@tool(annotations=DESTRUCTIVE_WRITE)
@mcp_unified_error_handler("delete_task", "task")
async def delete_task(
    task_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description="The id of the task to delete permanently.",
        ),
    ],
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskDeletedResponse:
    """
    Delete a task permanently. Prefer cancelling it instead.

    Cancelling is the ordinary way to retire a task: call set_task_status with
    'cancelled'. A cancelled task stays part of the record of what the user
    committed to, and can be reopened later by retargeting it onto a new future
    journal. Deleting is the exception, for genuine mistakes — a duplicate, or
    something recorded against the wrong thing — and it cannot be undone.

    The task's journal and contact links go with it. The journals and contacts
    themselves are untouched, including the journals it was created in and due
    in.

    Deleting a task that does not exist, or is not yours, reports not found —
    including a second delete of a task already deleted.

    A task on an archived list is read-only, as the list is: this is refused,
    even when it would change nothing, until the list is unarchived.
    """
    user_id = await get_current_user_id()

    await task_service.delete_task(
        user_id=user_id,
        task_id=task_id,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return TaskDeletedResponse(deleted=True, task_id=task_id)


@tool(annotations=IDEMPOTENT_WRITE)
@mcp_unified_error_handler("attach_intermediate_journal_to_task", "task")
async def attach_intermediate_journal_to_task(
    task_id: Annotated[
        int, Field(ge=1, le=INT32_MAX, description="The id of the task to link.")
    ],
    journal_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description=(
                "The id of the journal the task was discussed or revisited in. "
                "Must be an existing journal of yours, and must not already be "
                "the task's creating or due journal."
            ),
        ),
    ],
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskJournalLinkResponse:
    """
    Note that a task came up in another journal, as an intermediate link.

    An intermediate journal is one the task was **discussed, revisited, or
    previously due** in, so the task stays visible there as well as on the two
    journals it is anchored to. The link carries no role and no relationship
    type: it records that the task and the journal are connected, and nothing
    more.

    **The two anchors are not reachable from here.** A task's creating journal
    and its due journal are properties of the task itself, not links: the
    creating one is fixed when the task is created and never changes, and the
    due one is moved by retargeting. Naming either of them here is refused, and
    the message says which it was.

    Attaching a journal that is already attached is accepted and changes
    nothing, so a retry is safe. Retargeting a task keeps its previous due
    journal as an intermediate link automatically — this tool is for the links a
    person asks for, and nothing infers one from an ordinary edit.

    A task on an archived list is read-only, as the list is: this is refused,
    even when it would change nothing, until the list is unarchived.
    """
    user_id = await get_current_user_id()

    changed = await task_service.attach_intermediate_journal(
        user_id=user_id,
        task_id=task_id,
        journal_id=journal_id,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return _journal_link(task_id, journal_id, attached=True, changed=changed)


@tool(annotations=DESTRUCTIVE_WRITE)
@mcp_unified_error_handler("detach_intermediate_journal_from_task", "task")
async def detach_intermediate_journal_from_task(
    task_id: Annotated[
        int, Field(ge=1, le=INT32_MAX, description="The id of the task to unlink.")
    ],
    journal_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description="The id of the intermediate journal to stop referencing.",
        ),
    ],
    db_connection: AsyncConnection = mcp_depends(get_async_connection),
    task_service: TaskService = mcp_depends(get_task_service),
) -> TaskJournalLinkResponse:
    """
    Remove an intermediate-journal link from a task.

    Removes the link only — the task and the journal are both left alone. Works
    in any status, and detaching a journal that is not attached is accepted
    rather than refused, so a retry is safe. Deleting the journal itself removes
    its intermediate links automatically, so this is not needed for that.

    **One shape is not retry-safe**, and it is worth knowing before you build a
    retry on this: a journal that is *both* an anchor and an intermediate journal
    succeeds the first time and is refused the second, because once the link row
    is gone this call is indistinguishable from asking to unlink the task's due
    journal. Everywhere else, repeating the call is harmless.

    **The task's creating and due journals cannot be removed this way** and
    naming either is refused rather than quietly doing nothing: those roles are
    not links at all. To move a task off the journal it is due in, **retarget**
    it onto a new future journal; the creating journal never changes. A journal
    that is *both* an anchor and an intermediate journal — which happens when a
    task is retargeted onto a journal it already mentioned — keeps its
    intermediate link removable; only the anchor role is out of reach.

    A task on an archived list is read-only, as the list is: this is refused,
    even when it would change nothing, until the list is unarchived.
    """
    user_id = await get_current_user_id()

    changed = await task_service.detach_intermediate_journal(
        user_id=user_id,
        task_id=task_id,
        journal_id=journal_id,
        transaction=db_connection,
        source=Provenance.MCP,
        changed_by="mcp",
    )
    return _journal_link(task_id, journal_id, attached=False, changed=changed)


def _groups(groups: JournalTaskGroups) -> JournalTasksResponse:
    """A journal's tasks, nested under the role each link holds.

    **The roles are the structure here**, unlike the JSON:API endpoint, which
    lists each task once with its roles as an attribute because the
    specification forbids a duplicate resource in ``data``. JSON has no such
    rule, and an agent asked to list tasks "by link role" wants to read the
    roles off the answer rather than reassemble them — so a task holding two of
    the journal's roles appears under both, carrying ``link_roles`` so a nested
    copy still says which groups it is in. Under a ``role`` filter those roles
    narrow with the groups, so a copy never names a group this answer left
    empty.
    """
    return JournalTasksResponse(
        journal_id=groups.journal_id,
        groups=TaskGroupsMCP(
            **{
                str(role): [
                    GroupedTaskMCP(
                        **task_read_mcp(model).model_dump(),
                        link_roles=list(groups.roles_for(model.task.id or 0)),
                    )
                    for model in groups.for_role(role)
                ]
                for role in TaskLinkRole
            }
        ),
    )


@tool(annotations=READ_ONLY)
@mcp_unified_error_handler("get_task", "task")
async def get_task(
    task_id: Annotated[
        int,
        Field(ge=1, le=INT32_MAX, description="The id of the task to read."),
    ],
    task_read_service: TaskReadService = mcp_depends(get_task_read_service),
) -> TaskReadMCP:
    """
    Read one task whole: its journals by role, its contacts, and its lapse.

    Use this to check a task's current state before acting on it, or to see what
    a task you created earlier looks like now. Every journal comes back with its
    title and its date rather than as a bare id, so no follow-up lookup is needed
    to describe the task to the user.

    A task is **lapsed** when it is still not done and its due journal has either
    **ended** — its last day is behind the user, so a task due in a multi-day
    trip that is still under way is not lapsed — or been **cancelled**. Nothing lapses a done or cancelled task, and a
    task on a list never lapses: it may have no journal at all, or only one,
    and the missing journal and its id come back as null. The
    reason says which of the two happened, because they call for different
    follow-ups: a date that went by usually wants the task **retargeted** onto a
    new future journal, which is also how a lapsed or cancelled task is
    resurrected, while a cancelled meeting may mean the commitment no longer
    applies at all. Lapsed is worked out on every read from today's date in the
    user's own timezone — there is no stored flag, and it is not something to
    compute yourself.

    A lapsed task is not broken: it can still be completed, reworded, cancelled
    or retargeted.

    A task on a list comes back with its list (``task_list``: id, name, icon
    and whether it is archived — an archived list's tasks are read-only), and
    may carry a plain ``due_date``. Past its date such a task is **overdue**
    rather than lapsed: ``overdue`` is true once its due date has passed, or
    once its due journal's **last** day has ended, so a multi-day trip's list is
    not overdue on day two. A cancelled due journal leaves it undated, and so
    not overdue. ``flagged`` and ``icon`` apply to every task.
    """
    user_id = await get_current_user_id()

    model = await task_read_service.read_model(user_id, task_id)
    return task_read_mcp(model)


@tool(annotations=READ_ONLY)
@mcp_unified_error_handler("list_journal_tasks", "task")
async def list_journal_tasks(
    journal_id: Annotated[
        int,
        Field(
            ge=1,
            le=INT32_MAX,
            description="The journal whose tasks to list.",
        ),
    ],
    role: Annotated[
        TaskLinkRole | None,
        Field(
            description=(
                "Return only tasks holding this role in the journal. Omit for "
                "all three groups, which is usually what you want."
            )
        ),
    ] = None,
    task_read_service: TaskReadService = mcp_depends(get_task_read_service),
) -> JournalTasksResponse:
    """
    List the tasks linked to a journal, grouped by how each one is linked.

    A journal has three groups of tasks: those **due** in it, those **created**
    in it, and those merely **mentioned** in it through an intermediate link.
    They are genuinely different things — a task due here is a commitment
    landing on this day, one created here arose here and is due elsewhere, and a
    mention is a journal the task passed through.

    A task can appear in **more than one group**: the same journal may be both
    its anchors, and retargeting a task onto a journal it already mentioned
    leaves that mention in place. Each copy carries link_roles, so do not count
    rows across groups as distinct tasks.

    **Every linked task is listed, in every status** — done, cancelled and
    lapsed included. A journal is where a lapsed task is meant to be found
    again, so it is marked rather than hidden, and a done task's link to the
    journal it arose in is part of the record. There is deliberately no status
    filter: the product has no "everything still outstanding" list, and tasks
    are worked with on journals and on the home dashboard, nowhere else.

    Tasks are ordered by their deadline, soonest first: the due journal's date,
    or else a list task's due date, with undated list tasks last.

    Each task carries the fields ``get_task`` answers with — its list, due
    date, flag, icon and ``overdue``. A list task past its date is marked
    overdue, never lapsed.
    """
    user_id = await get_current_user_id()

    groups = await task_read_service.read_models_for_journal(
        user_id, journal_id, role=role
    )
    return _groups(groups)


def _upcoming(upcoming: UpcomingTasks) -> UpcomingTasksResponse:
    """The upcoming window as the tool hands it over.

    The window travels beside the tasks rather than being left for the agent to
    infer from the rows, because an **empty** answer has no rows to infer it
    from — and "nothing due between today and next Tuesday" is a different, more
    useful sentence than "nothing due".
    """
    return UpcomingTasksResponse(
        window=UpcomingWindowMCP(
            start_date=upcoming.window.first_day,
            end_date=upcoming.window.last_day,
            days_ahead=upcoming.window.days_ahead,
        ),
        total=upcoming.total,
        tasks=[upcoming_task_mcp(model) for model in upcoming.tasks],
    )


@tool(annotations=READ_ONLY)
@mcp_unified_error_handler("list_upcoming_tasks", "task")
async def list_upcoming_tasks(
    days_ahead: Annotated[
        int,
        Field(
            ge=0,
            le=MAX_UPCOMING_DAYS_AHEAD,
            description=(
                "How many days beyond today to include. Zero is today alone. "
                "Leave it out for the usual week."
            ),
        ),
    ] = DEFAULT_UPCOMING_DAYS_AHEAD,
    task_read_service: TaskReadService = mcp_depends(get_task_read_service),
) -> UpcomingTasksResponse:
    """
    List what the user has coming up: tasks due in the next few days, and
    overdue list tasks.

    The window runs from **today** to ``days_ahead`` days ahead, **inclusive at
    both ends**, and defaults to **seven days** — the same window the user's own
    home dashboard shows, so your answer and their screen agree. It is anchored
    on today in **their timezone**, and each task's due journal comes back with
    its date already resolved in that zone: do not compute the window, the day
    boundaries or "how many days away" from a timestamp yourself.

    Take care not to confuse this with the rule for *setting* a due journal,
    which requires a strictly future date. A task due today is not settable but
    is very much upcoming, and it is the one the user most needs telling about.

    **Done, cancelled and lapsed tasks are all absent**, so this is what is
    genuinely outstanding rather than everything that exists. A task lapses when
    it is still not done and its due journal has ended or been **cancelled** —
    inside a forward window it is the cancellation that does it, when a meeting
    a commitment was pinned to was called off. A task due in a multi-day journal
    that is **under way** is listed as due today, among today's tasks, though
    its due journal's date is the day the journal started: it is not late
    until the journal has ended.

    **Tasks on a list are listed too**, by their own due date or due journal.
    A list task never lapses: past its date it is **overdue**, and it is listed
    **first**, oldest first, for seven days after that date passed — its due
    date, or its due journal's last day — then it leaves this listing while
    staying open on its list. An **undated** list task is listed only while
    the journal its list is associated with is coming up or under way — a
    packing list for next week's trip — placed on that journal's first day, or
    today once it has started; ``surfacing_journal`` names that journal, and is
    null on every other task. Every other undated task, and every task on an
    archived list, is absent. This is exactly what the user's dashboard shows,
    where a list's surfaced tasks are one row.

    Each task carries ``flagged`` and ``icon``, and the same ``task_list`` and
    ``overdue`` fields ``get_task`` answers with: ``task_list`` names the list a
    task is on (null for a journal-only task), and ``overdue`` is true for a
    list task past its date.

    **An absent task has not been deleted.** If the user asks after something
    they expected to see, use ``list_journal_tasks`` on the journal it is linked
    to: that lists every status, marks the lapse and names the reason. The way
    back is to ``retarget_task`` onto a new future journal, which returns it to
    *not done* and puts it back in a window.

    The whole window comes back in one answer and is **not paginated**: there is
    no second page to ask for, and this is deliberately not a way to list every
    task the user has.
    """
    user_id = await get_current_user_id()

    upcoming = await task_read_service.read_models_for_upcoming_window(
        user_id, days_ahead=days_ahead
    )
    return _upcoming(upcoming)


@tool(annotations=READ_ONLY)
@mcp_unified_error_handler("get_task_history", "task")
async def get_task_history(
    task_id: Annotated[
        int,
        Field(
            ge=1, le=INT32_MAX, description="The id of the task to read the history of."
        ),
    ],
    page: Annotated[
        int, Field(description="Page number (1-based)", ge=1, le=INT32_MAX)
    ] = 1,
    limit: Annotated[int, Field(description="Entries per page", ge=1, le=100)] = 20,
    history_service: TaskHistoryService = mcp_depends(get_task_history_service),
) -> TaskHistoryResponse:
    """
    Read a task's change history: what changed, when, and where it came from.

    Entries are **most recent first** and paginated. Each one names the field
    that changed, its value on both sides, when it happened, who acted
    (``changed_by``) and the provenance of the change (``source`` — ``ui`` for
    the browser, ``mcp`` for an assistant like you, ``system`` for an automatic
    write). This is the same history the user sees, so your account of what
    happened to a task and theirs agree.

    **The field names are the vocabulary**, and three of them are not literal
    task fields: ``__created__`` opens the history and carries the task's
    original text, ``__deleted__`` closes it and carries nothing, and
    ``journal:{id}`` and ``contact:{id}`` name a journal link or a person being
    added (``old_value`` empty) or removed (``new_value`` empty). A retarget
    reads as ``due_journal_id`` moving from one journal to another, with a
    ``status`` line beside it when the retarget reopened a completed task.

    **History is written asynchronously**, a moment behind the change itself. If
    you make an edit and read the history straight back, your own change may not
    be there yet — that is the projection catching up, not a failed write, and a
    task whose events have not been projected answers an empty history rather
    than an error.

    **A deleted task still has a history**, and this is the one tool that will
    answer for it. ``get_task`` reports a deleted task as not found, because the
    task is gone; the record of what happened to it is not. Use this when the
    user asks what became of something they no longer see.

    This is a **record of the past, not a way to browse tasks.** It answers for
    one task you already have the id of. There is no way to list tasks through
    it, and no filter for "everything still outstanding" — for tasks to work
    with, use ``list_journal_tasks`` or ``list_upcoming_tasks``.

    A page past the end of the history is an ordinary empty answer rather than
    an error, and ``total_count`` still tells you how many entries there are, so
    an overshoot is recoverable without guessing.
    """
    user_id = await get_current_user_id()

    offset = (page - 1) * limit
    entries = await history_service.get_task_history(
        task_id=task_id,
        user_id=user_id,
        limit=limit,
        offset=offset,
    )
    total_count = await history_service.get_task_history_count(
        task_id=task_id,
        user_id=user_id,
    )

    return TaskHistoryResponse(
        task_id=task_id,
        total_count=total_count,
        page=page,
        limit=limit,
        entries=[TaskHistoryEntryMCP.from_entry(entry) for entry in entries],
    )


def register_task_tools(mcp: FastMCP[None]) -> None:
    """Register task MCP tools with the FastMCP server."""
    mcp.add_tool(create_task)
    mcp.add_tool(set_task_status)
    mcp.add_tool(retarget_task)
    mcp.add_tool(move_task_to_list)
    mcp.add_tool(remove_task_from_list)
    mcp.add_tool(update_task)
    mcp.add_tool(delete_task)
    mcp.add_tool(link_task_to_contact)
    mcp.add_tool(unlink_task_from_contact)
    mcp.add_tool(attach_intermediate_journal_to_task)
    mcp.add_tool(detach_intermediate_journal_from_task)
    mcp.add_tool(get_task)
    mcp.add_tool(list_journal_tasks)
    mcp.add_tool(list_upcoming_tasks)
    mcp.add_tool(get_task_history)
    mcp.add_tool(create_task_list)
    mcp.add_tool(update_task_list)
    mcp.add_tool(get_task_list)
    mcp.add_tool(list_task_lists)
    mcp.add_tool(move_task_list)
    mcp.add_tool(reorder_list_tasks)
    mcp.add_tool(archive_task_list)
    mcp.add_tool(unarchive_task_list)
    mcp.add_tool(delete_task_list)
    mcp.add_tool(get_task_list_history)
    mcp.add_tool(list_task_list_tasks)
    mcp.add_tool(list_journal_task_lists)
    mcp.add_tool(create_task_template)
    mcp.add_tool(list_task_templates)
    mcp.add_tool(get_task_template)
