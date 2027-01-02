"""
FastMCP server setup and configuration.

Creates and configures the FastMCP server with domain-specific tools,
OAuth authentication via FastMCP's built-in providers, and AI-optimized
instructions.
"""

import json

import structlog
from core_shared.product import PRODUCT_NAME
from dishka import AsyncContainer
from dishka.integrations.starlette import setup_dishka
from fastmcp import FastMCP
from fastmcp.server.auth.auth import AuthProvider
from fastmcp.server.auth.middleware import RequireAuthMiddleware
from starlette.types import Send

from app.mcp.domains.contacts.tools import register_contact_tools
from app.mcp.domains.integrations.tools import register_integration_tools
from app.mcp.domains.journals.tools import register_journal_tools
from app.mcp.domains.tasks.tools import register_task_tools

logger = structlog.get_logger()


async def _patched_send_auth_error(
    self: RequireAuthMiddleware,
    send: Send,
    status_code: int,
    error: str,
    description: str,
) -> None:
    """Enhanced authentication mistake responder with RFC 9728 compliant Link Header."""
    # Enhance error descriptions based on error type
    enhanced_description = description

    if error == "invalid_token" and status_code == 401:
        # This is the "Authentication required" error
        enhanced_description = (
            "Authentication failed. The provided bearer token is invalid, expired, or no longer recognized by the server. "
            "To resolve: clear authentication tokens in your MCP client and reconnect. "
            "Your client should automatically re-register and obtain new tokens."
        )

    # Build WWW-Authenticate header value
    www_auth_parts = [
        f'error="{error}"',
        f'error_description="{enhanced_description}"',
    ]
    if self.resource_metadata_url:
        www_auth_parts.append(f'resource_metadata="{self.resource_metadata_url}"')

    www_authenticate = f"Bearer {', '.join(www_auth_parts)}"

    # Send response
    body = {"error": error, "error_description": enhanced_description}
    body_bytes = json.dumps(body).encode()

    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body_bytes)).encode()),
        (b"www-authenticate", www_authenticate.encode()),
    ]

    # --- BUG FIX: ADD MISSING LINK HEADER FOR RFC 9728 COMPLIANCE ---
    if self.resource_metadata_url:
        link_val = f'<{self.resource_metadata_url}>; rel="oauth-protected-resource"'
        headers.append((b"link", link_val.encode()))

    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": headers,
        }
    )

    await send(
        {
            "type": "http.response.body",
            "body": body_bytes,
        }
    )

    # FastMCP uses structlog too so we can just use the standard logger
    logger.info(
        "MCP Auth error returned",
        error=error,
        status=status_code,
    )


# Apply the monkeypatch globally before any routes are created
RequireAuthMiddleware._send_auth_error = _patched_send_auth_error  # type: ignore[method-assign]


def create_mcp_server(auth: AuthProvider | None = None) -> FastMCP[None]:
    """
    Create and configure FastMCP server with all domain tools.

    Args:
        auth: Optional OAuth provider for MCP authentication.
              None means no authentication (dev mode / disable_auth).

    Returns:
        Configured FastMCP server instance with registered tools
    """
    logger.info("MCP: Creating FastMCP server", auth_enabled=auth is not None)

    # Create FastMCP server with AI-optimized instructions
    mcp: FastMCP[None] = FastMCP(
        name=PRODUCT_NAME,
        instructions=f"""
        This server provides AI access to the data and operations of a {PRODUCT_NAME} instance.

        Available domains:
        - Contacts: Retrieve contact information, search contacts, manage relationships
        - Journals: Create, update, search, and manage journal entries with types, tags, and relationships
        - Tasks: Create commitments either on a list (undated, with a due date that is today or later, or due in a future journal) or anchored to journals (the journal it arose in and the future journal it is due in), change their own fields with update_task (reword them, flag or unflag them, set or clear their icon — any task, journal-only ones included, in any status — and set or clear a list task's due date, or set, change or clear a list task's due journal — plain edits that keep its status, keeping a journal it leaves as an intermediate journal; a journal-only task's new due journal is a retarget), mark them done, not done, or cancelled, and delete them (cancelling is the ordinary way to retire one). create_task takes either placement; a task on a list joins its bottom. move_task_to_list puts a task on a list or moves it to another list (it joins the bottom; a journal-only task added to a list keeps its journals and stops lapsing), and remove_task_from_list takes one off its list — only a task holding both a creating and a due journal, which then lapses as a journal-only task if its due journal has ended
        - Task lists: Create named lists (with an optional icon from a fixed set), rename them or set or clear their icon, associate one with a journal (update_task_list; every list answer carries associated_journal: the journal's title, first day in the user's timezone and whether it is cancelled), read one, read one with its tasks (list_task_list_tasks: the open tasks in the user's order, and the done and cancelled ones most recently closed first, paged), read the lists associated with a journal (list_journal_task_lists: each with its open tasks in order and its open and completed counts, archived lists last), list them by archived state (a copy of a series' template joins the active ones once its journal is at most seven days ahead), reorder them (move_task_list), reorder the open tasks on one (reorder_list_tasks: a block of tasks in the order given, at the top or after or before another task), and archive or unarchive them (an archived list is read-only until unarchived; its tasks keep their state but are read-only too — every task write on them is refused, creating one on it included), and delete one made by mistake (delete_task_list: archiving is the ordinary way to retire a list; its tasks are deleted with it except those holding both a creating and a due journal, which stay as journal-only tasks; an archived list must be unarchived first)
        - Task templates: Reusable lists of tasks that task lists are copied from, such as a packing list. Create an empty one (create_task_template), list them by archived state (list_task_templates), and read one with its tasks (get_task_template). Their tasks are not work to do, so the task list reads never return them. They are not the outdoor activity templates of create_template, get_template and search_templates

        All data is formatted for AI analysis and decision making. Use the tools to:
        - Get detailed contact information by ID
        - Access contact methods (email, phone) and tags
        - Create and manage journal entries with multiple types (NOTE, EVENT, MOOD_RATING, etc.)
        - Link journals to contacts and organize with tags
        - Search journals with filtering and full-text search
        - Understand relationships and context through AI-friendly summaries

        The system maintains data privacy and requires valid authentication.
        All operations are logged for audit purposes.
        """,
        auth=auth,
    )

    # Register domain-specific tools
    logger.info("MCP: Registering contact domain tools")
    register_contact_tools(mcp)

    logger.info("MCP: Registering journal domain tools")
    register_journal_tools(mcp)

    logger.info("MCP: Registering task domain tools")
    register_task_tools(mcp)

    logger.info("MCP: Registering integration domain tools")
    register_integration_tools(mcp)

    # Future domains can be registered here:
    # register_calendar_tools(mcp)
    # register_photos_tools(mcp)

    logger.info("MCP: FastMCP server created successfully")
    return mcp


def create_mcp_app(
    container: AsyncContainer,
    auth_provider: AuthProvider | None = None,
    allowed_hosts: list[str] | None = None,
    *,
    server: FastMCP[None] | None = None,
) -> object:
    """
    Create FastMCP ASGI app with Dishka integration and optional OAuth auth.

    Args:
        container: Dishka container for dependency injection
        auth_provider: Optional OAuth provider for MCP authentication.
                       None means no authentication (dev mode).
        allowed_hosts: Hostnames permitted in the Host header. FastMCP's
                       HostOriginGuardMiddleware (DNS-rebinding protection)
                       otherwise only trusts loopback + the ASGI bind host and
                       returns 421 Misdirected Request for anything else. Behind
                       a reverse proxy the public host (e.g. journal.hjed.net)
                       must be passed here or every request is rejected before
                       reaching the app.
        server: An already-built server to mount instead of building one. Every
                app still gets its own HTTP transport and lifespan; only the
                tool registry is reused. ``auth_provider`` is ignored when this
                is given, since a server's auth is fixed at construction.

    Returns:
        ASGI application ready for mounting in FastAPI
    """
    logger.info(
        "MCP: Creating FastMCP ASGI application",
        auth_enabled=auth_provider is not None,
        allowed_hosts=allowed_hosts,
    )

    mcp = server if server is not None else create_mcp_server(auth=auth_provider)

    # Create HTTP app — FastMCP handles auth internally via the provider.
    # Propagate the app's trusted hosts so requests arriving through the
    # reverse proxy under the public hostname aren't 421'd by the host guard.
    app = mcp.http_app(path="/mcp", allowed_hosts=allowed_hosts)

    # Set up Dishka integration with the Starlette app
    setup_dishka(container, app)

    logger.info(
        "MCP: ASGI application created",
        auth_type=type(auth_provider).__name__ if auth_provider else "none",
    )
    return app
