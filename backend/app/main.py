"""
Lifecontour - FastAPI Backend

Main application entry point with FastAPI configuration,
middleware setup, and route registration.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, Final

import structlog
from core_shared.background_tasks import start_logged_task
from core_shared.product import PRODUCT_NAME, PRODUCT_TAGLINE
from core_shared.telemetry import setup_telemetry
from dishka.integrations.fastapi import setup_dishka
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastmcp.utilities.lifespan import combine_lifespans
from starlette.middleware.sessions import SessionMiddleware

from app.core.history.services.task_history_backfill import TaskHistoryBackfill
from app.infrastructure.config import Settings, get_settings
from app.infrastructure.database import get_async_database_engine, get_database_engine
from app.infrastructure.di.container import create_container
from app.infrastructure.events.outbox_relay import run_outbox_relay_loop
from app.infrastructure.logging import setup_logging
from app.infrastructure.secret_paths import redact_secret_path_span_attributes
from app.infrastructure.tasks.attendance_transition_task import (
    run_attendance_transition_loop,
)
from app.infrastructure.tasks.contact_search_backfill_task import (
    run_contact_search_backfill_loop,
)
from app.mcp.server import create_mcp_app


async def _run_task_history_backfill() -> None:
    """Repair historic task history once, at start, without ever blocking boot.

    Two gaps this closes are described in ``TaskHistoryBackfill``: task events
    the ``history-projection`` group acknowledged before its patterns matched
    them (and which will therefore never be redelivered), and rows projected
    before ``field_history.user_id`` existed.

    **Failure is logged, not raised.** History is a derived read surface; an
    application that refused to start because a repair of it failed would trade
    an incomplete feed for no application at all. The repair is idempotent and
    runs again on the next start.
    """
    logger = structlog.get_logger()
    try:
        engine = get_async_database_engine()
        async with engine.connect() as connection:
            result = await TaskHistoryBackfill().run(connection)
        logger.info(
            "Task history backfill complete",
            events_examined=result.events_examined,
            rows_written=result.rows_written,
            owners_filled=result.owners_filled,
        )
    except Exception as exc:  # noqa: BLE001 - see the docstring
        logger.warning("Task history backfill failed; retrying next start", error=exc)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Application lifespan manager for startup and shutdown events."""
    settings: Settings = app.state.settings
    logger = structlog.get_logger()

    logger.info("Starting backend", product=PRODUCT_NAME, version="0.1.0")
    if settings.enabled_test_only_switches:
        logger.warning(
            "Test-only switches are enabled; they must never be set outside test/CI",
            switches=settings.enabled_test_only_switches,
        )

    # Initialize database
    get_database_engine()
    logger.info("Database engine initialized")

    # Setup Dishka container (get from app state)
    container = app.state.dishka_container
    logger.info("Dishka container initialized")

    # Start background tasks
    attendance_task = None
    search_backfill_task = None
    relay_task = None
    sweeper_task = None
    search_consumer_task = None
    summary_consumer_task = None
    inbound_consumer_task = None
    history_consumer_task = None
    invalidation_consumer_task = None
    try:
        # Make sure the search indexes carry the current settings before any
        # request can search them; a Meili outage must not block the app from
        # starting, so failures are logged and startup continues.
        from app.infrastructure.search.journal_indexing_service import (
            ensure_journal_search_index,
        )
        from app.infrastructure.search.search_indexer import (
            ensure_contact_search_index,
        )

        for index_name, ensure_index in (
            ("journals", ensure_journal_search_index),
            ("contacts", ensure_contact_search_index),
        ):
            try:
                await asyncio.to_thread(ensure_index)
            except Exception as exc:  # noqa: BLE001 — startup must not depend on Meili
                logger.warning(
                    "Could not verify search index settings at startup",
                    index_name=index_name,
                    error=str(exc),
                )

        # Start attendance transition background task (hourly)
        attendance_task = start_logged_task(
            run_attendance_transition_loop(container, interval_seconds=3600),
            "Attendance transition",
        )
        logger.info("Attendance transition background task started")

        # Restore contacts the search index has lost. Backgrounded so that a
        # slow or unavailable MeiliSearch cannot hold up startup.
        search_backfill_task = start_logged_task(
            run_contact_search_backfill_loop(
                container,
                interval_seconds=settings.search_backfill_interval_seconds,
            ),
            "Contact search backfill",
        )
        logger.info("Contact search backfill background task started")

        # Start the Redis Streams outbox relay
        from core_shared.stream_client import StreamClient

        stream_client = await container.get(StreamClient)
        relay_task = start_logged_task(
            run_outbox_relay_loop(
                stream_client,
                stream_name=settings.stream_name,
                batch_size=settings.stream_relay_batch_size,
                interval_seconds=settings.stream_relay_poll_interval,
            ),
            "Outbox relay",
        )
        logger.info(
            "Outbox relay background task started",
            stream=settings.stream_name,
        )

        # Start the buffered summary refresh sweeper (rolling debounce)
        from app.infrastructure.events.summary_refresh_sweeper import (
            run_summary_refresh_sweep_loop,
        )

        sweeper_task = start_logged_task(
            run_summary_refresh_sweep_loop(
                buffer_seconds=settings.summary_refresh_buffer_seconds,
                batch_size=settings.summary_refresh_sweep_batch_size,
                interval_seconds=settings.summary_refresh_sweep_interval,
            ),
            "Summary refresh sweeper",
        )
        logger.info(
            "Summary refresh sweeper background task started",
            buffer_seconds=settings.summary_refresh_buffer_seconds,
        )

        # Start stream consumers for search indexing and summary generation
        from app.infrastructure.events.search_indexer_consumer import (
            SearchIndexerConsumer,
        )
        from app.infrastructure.events.summary_consumer import SummaryConsumer

        search_consumer = SearchIndexerConsumer(
            stream_client=stream_client,
            stream_name=settings.stream_name,
        )
        search_consumer_task = start_logged_task(
            search_consumer.start(), "Search indexer consumer"
        )
        logger.info(
            "Search indexer consumer launched",
            group="search-indexer",
            stream=settings.stream_name,
        )

        summary_consumer = SummaryConsumer(
            stream_client=stream_client,
            container=container,
            stream_name=settings.stream_name,
        )
        summary_consumer_task = start_logged_task(
            summary_consumer.start(), "Summary generator consumer"
        )
        logger.info(
            "Summary generator consumer launched",
            group="summary-generator",
            stream=settings.stream_name,
        )

        # Start stream consumer for inbound sync events
        from app.infrastructure.events.inbound_event_consumer import (
            InboundEventConsumer,
        )

        inbound_consumer = InboundEventConsumer(
            stream_client=stream_client,
            container=container,
            settings=settings,
            stream_name=settings.stream_name,
        )
        inbound_consumer_task = start_logged_task(
            inbound_consumer.start(), "Inbound event consumer"
        )
        logger.info(
            "Inbound event consumer launched",
            group="inbound-processor",
            stream=settings.stream_name,
        )

        # Start stream consumer that projects journal events into field history
        from app.infrastructure.events.history_projection_consumer import (
            HistoryProjectionConsumer,
        )

        history_consumer = HistoryProjectionConsumer(
            stream_client=stream_client,
            stream_name=settings.stream_name,
        )
        history_consumer_task = start_logged_task(
            history_consumer.start(), "History projection consumer"
        )
        logger.info(
            "History projection consumer launched",
            group="history-projection",
            stream=settings.stream_name,
        )

        # Start the stream consumer that owns daily summary freshness. Its
        # group begins at the stream's latest id rather than replaying an
        # untrimmed history; see the consumer's module docstring.
        from app.infrastructure.events.summary_invalidation_consumer import (
            SummaryInvalidationConsumer,
        )

        invalidation_consumer = SummaryInvalidationConsumer(
            stream_client=stream_client,
            stream_name=settings.stream_name,
        )
        invalidation_consumer_task = start_logged_task(
            invalidation_consumer.start(), "Summary invalidation consumer"
        )
        logger.info(
            "Summary invalidation consumer launched",
            group="summary-invalidation",
            stream=settings.stream_name,
        )

        # Repair task history the projection group skipped before its patterns
        # were widened, and fill in ownership on rows written before the column
        # existed. Awaited rather than backgrounded: it is bounded by an
        # anti-join that returns nothing once the repair is done, and a task
        # history read that races the repair would answer 404 for a task the
        # user can see. Idempotent, so it is safe beside the consumer above and
        # safe on every restart.
        await _run_task_history_backfill()

        yield

    finally:
        # Collect all active background tasks for cleanup
        active_tasks: list[tuple[asyncio.Task[None], str]] = []
        for task, name in [
            (invalidation_consumer_task, "Summary invalidation consumer"),
            (history_consumer_task, "History projection consumer"),
            (inbound_consumer_task, "Inbound event consumer"),
            (summary_consumer_task, "Summary generator consumer"),
            (search_consumer_task, "Search indexer consumer"),
            (sweeper_task, "Summary refresh sweeper"),
            (relay_task, "Outbox relay"),
            (search_backfill_task, "Contact search backfill"),
            (attendance_task, "Attendance transition"),
        ]:
            if task:
                task.cancel()
                active_tasks.append((task, name))

        # Await all cancelled tasks concurrently; return_exceptions=True
        # ensures we don't abort mid-cleanup if one raises.
        if active_tasks:
            results = await asyncio.gather(
                *(t for t, _ in active_tasks), return_exceptions=True
            )
            for (_, name), result in zip(active_tasks, results, strict=True):
                if isinstance(result, asyncio.CancelledError):
                    logger.info("Background task stopped", task_name=name)
                elif isinstance(result, BaseException):
                    logger.error(
                        "Background task raised during shutdown",
                        task_name=name,
                        error=str(result),
                    )
                else:
                    logger.info("Background task stopped", task_name=name)

        # Close Dishka container
        await container.close()
        logger.info("Dishka container closed")

        logger.info("Shutting down backend", product=PRODUCT_NAME)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    if settings is None:
        settings = get_settings()

    # Create Dishka container once, shared between main app and MCP
    container = create_container(settings)

    # Create MCP app early so its lifespan can be combined with the parent app's.
    # FastMCP's StreamableHTTPSessionManager requires its lifespan to be passed
    # to the parent ASGI app's constructor — see https://gofastmcp.com/deployment/http
    mcp_app = None
    if settings.mcp_enabled:
        from app.mcp.auth.providers import create_mcp_auth_provider

        auth_provider = create_mcp_auth_provider(settings)
        mcp_app = create_mcp_app(
            container,
            auth_provider=auth_provider,
            allowed_hosts=(
                [settings.allowed_hosts]
                if isinstance(settings.allowed_hosts, str)
                else settings.allowed_hosts
            ),
        )
    else:
        auth_provider = None

    # Combine our lifespan with MCP lifespan using FastMCP's utility
    combined_lifespan: Any = lifespan
    if mcp_app is not None:
        mcp_lifespan = getattr(mcp_app, "lifespan", None)
        if mcp_lifespan is not None:
            combined_lifespan = combine_lifespans(lifespan, mcp_lifespan)

    app = FastAPI(
        title=PRODUCT_NAME,
        description=PRODUCT_TAGLINE,
        version="0.1.0",
        docs_url="/api/docs" if settings.debug else None,
        redoc_url="/api/redoc" if settings.debug else None,
        openapi_url="/api/openapi.json" if settings.debug else None,
        lifespan=combined_lifespan,
    )

    # Setup logging early so basicConfig runs before OTEL adds handlers
    setup_logging(settings.log_level)

    # Setup OpenTelemetry BEFORE middleware and routes are compiled by Uvicorn/Starlette
    setup_telemetry(
        settings, app, server_request_hook=redact_secret_path_span_attributes
    )

    # Setup Dishka dependency injection
    app.state.settings = settings
    app.state.dishka_container = container  # Store for lifespan access
    app.state.mcp_app = mcp_app

    setup_dishka(container, app)

    # Import routers after Dishka setup to avoid type annotation issues
    from app.api.auth.controllers import router as auth_router
    from app.api.calendars.controllers import router as calendars_router
    from app.api.contacts.controllers import router as contacts_router
    from app.api.contacts.custom_date_type_controllers import (
        router as custom_date_types_router,
    )
    from app.api.contacts.enum_controllers import router as enums_router
    from app.api.contacts.relationship_controllers import router as relationships_router
    from app.api.error_handlers import register_error_handlers
    from app.api.health import router as health_router
    from app.api.home_dashboard.controllers import router as home_dashboard_router
    from app.api.integrations.contact_import_issue_controllers import (
        router as contact_import_issues_router,
    )
    from app.api.integrations.contact_suggestion_controllers import (
        router as contact_suggestions_router,
    )
    from app.api.integrations.controllers import router as integrations_router
    from app.api.integrations.google_test_connect_controller import (
        router as google_test_connect_router,
    )
    from app.api.integrations.immich_auth_controller import (
        router as immich_auth_router,
    )
    from app.api.integrations.snipeit_auth_controller import (
        router as snipeit_auth_router,
    )
    from app.api.integrations.snipeit_settings_controller import (
        router as snipeit_router,
    )
    from app.api.integrations.snipeit_webhook_controller import (
        router as snipeit_webhook_router,
    )
    from app.api.integrations.strava_controllers import router as strava_router
    from app.api.journals.activity_template_controller import (
        router as activity_template_router,
    )
    from app.api.journals.controllers import router as journals_router
    from app.api.journals.daily_summary_controller import (
        daily_summary_router,
    )
    from app.api.journals.gear_item_controller import (
        router as gear_item_router,
    )
    from app.api.journals.logbook_export_controller import (
        router as logbook_export_router,
    )
    from app.api.journals.series_controller import series_router
    from app.api.routes.controllers import router as routes_router
    from app.api.search.controllers import router as search_router
    from app.api.settings.controllers import router as user_settings_router
    from app.api.tags.controllers import router as tags_router
    from app.api.tasks.controllers import router as tasks_router
    from app.api.tasks.task_list_controllers import router as task_lists_router
    from app.api.tasks.task_template_controllers import router as task_templates_router

    # Session middleware (must be added before other middleware that uses sessions)
    # Using standard Starlette SessionMiddleware
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret_key,
        max_age=86400 * 7,  # 7 days
        same_site="lax",
        https_only=not settings.debug,
    )

    # Security middleware
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.allowed_hosts,
    )

    # CORS middleware. Use cors_allow_origins (not the raw cors_origins) so the
    # app's own public origin is always trusted — the frontend calls the MCP
    # server and OAuth discovery routes cross-origin (they bypass the same-origin
    # Next.js /api proxy).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
        allow_headers=["*"],
        # ``ETag`` is not one of the CORS-safelisted response headers, so
        # browser JavaScript at an allowed origin cannot read it unless it is
        # exposed explicitly — and a client that cannot read the tag cannot
        # send it back in ``If-Match``. Without this the conditional-write flow
        # is advertised but unusable from any origin that is not behind the
        # same-origin Next.js ``/api`` proxy. The ``If-Match`` request header
        # needs no entry of its own: ``allow_headers=["*"]`` already covers it.
        expose_headers=["ETag"],
    )

    register_error_handlers(app)

    # Include routers
    app.include_router(health_router, prefix="/api", tags=["health"])
    app.include_router(auth_router, prefix="/api/auth", tags=["authentication"])
    app.include_router(search_router, prefix="/api", tags=["search"])
    app.include_router(enums_router, prefix="/api/contacts", tags=["contacts"])
    app.include_router(contacts_router, prefix="/api", tags=["contacts"])
    app.include_router(relationships_router, prefix="/api", tags=["relationships"])
    app.include_router(custom_date_types_router, prefix="/api", tags=["contacts"])
    # Series routes must be registered before the journals router so the
    # literal /journals/series paths win over /journals/{journal_id}.
    app.include_router(series_router, prefix="/api", tags=["journals"])
    app.include_router(journals_router, prefix="/api", tags=["journals"])
    # Tasks hang off a journal path (/journals/{journal_id}/tasks) but are their
    # own domain, so they get their own router rather than the journals one.
    app.include_router(tasks_router, prefix="/api", tags=["tasks"])
    app.include_router(task_lists_router, prefix="/api", tags=["tasks"])
    app.include_router(task_templates_router, prefix="/api", tags=["tasks"])
    # The home dashboard is a top-level singleton, not journal-scoped like the
    # outdoor one: it reads across journals, tasks, contacts and the summary.
    app.include_router(home_dashboard_router, prefix="/api", tags=["dashboard"])
    app.include_router(activity_template_router, prefix="/api")
    app.include_router(gear_item_router, prefix="/api")
    app.include_router(daily_summary_router, prefix="/api", tags=["journals"])
    app.include_router(logbook_export_router, prefix="/api", tags=["journals"])
    app.include_router(routes_router, prefix="/api")
    app.include_router(calendars_router, prefix="/api", tags=["calendars"])
    app.include_router(tags_router, prefix="/api", tags=["tags"])
    app.include_router(user_settings_router, prefix="/api", tags=["settings"])
    app.include_router(integrations_router, prefix="/api", tags=["integrations"])
    app.include_router(google_test_connect_router, prefix="/api", tags=["integrations"])
    app.include_router(strava_router, prefix="/api", tags=["integrations-strava"])
    app.include_router(
        contact_suggestions_router, prefix="/api", tags=["integrations-contacts"]
    )
    app.include_router(
        contact_import_issues_router, prefix="/api", tags=["integrations-contacts"]
    )
    app.include_router(snipeit_router, prefix="/api", tags=["integrations-snipeit"])
    app.include_router(
        snipeit_auth_router, prefix="/api", tags=["integrations-snipeit"]
    )
    app.include_router(
        immich_auth_router, prefix="/api/integrations", tags=["integrations-immich"]
    )
    app.include_router(
        snipeit_webhook_router, prefix="/api", tags=["integrations-snipeit"]
    )

    # Mount MCP server if enabled (mcp_app was already created above for lifespan)
    if settings.mcp_enabled and mcp_app is not None:
        mcp_logger = structlog.get_logger()
        mcp_logger.info("MCP: Mounting MCP server", mount_path=settings.mcp_mount_path)

        app.mount(settings.mcp_mount_path, mcp_app)  # type: ignore[arg-type]

        # Mount .well-known discovery routes at root level (required by MCP spec)
        if auth_provider is not None:
            well_known_routes = auth_provider.get_well_known_routes(mcp_path="/mcp")
            # Insert all .well-known routes at the front while preserving order
            app.routes[0:0] = well_known_routes
            mcp_logger.info(
                "MCP: Mounted .well-known OAuth discovery routes",
                route_count=len(well_known_routes),
            )

        mcp_logger.info(
            "MCP: Server mounted successfully",
            endpoint=f"{settings.mcp_mount_path}/mcp",
            auth_enabled=auth_provider is not None,
        )

    _configure_openapi_security(app, settings)

    return app


def _configure_openapi_security(app: FastAPI, settings: Settings) -> None:
    """Document the bearer-token security scheme in the OpenAPI schema.

    Adds an optional HTTP bearer (JWT) scheme so interactive docs show an
    "Authorize" button for direct API-token authentication. Runtime auth is
    enforced by the Dishka auth providers, not by this scheme.
    """
    if not settings.oauth_issuer:
        return

    from fastapi.openapi.utils import get_openapi

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )
        schema.setdefault("components", {}).setdefault("securitySchemes", {})[
            "bearerAuth"
        ] = {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": (
                "IdP-issued OAuth2 access token. Scopes: pms_read, pms_write, "
                "pms_admin."
            ),
        }
        # Optional bearer auth: the `{}` entry keeps every operation callable
        # anonymously (so public endpoints like /api/health aren't marked as
        # protected), while listing `bearerAuth` lets Swagger UI actually send
        # the Authorization header once you use "Authorize".
        schema["security"] = [{}, {"bearerAuth": []}]
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]


# The Next.js /api rewrite proxy pools its backend connections with no idle
# timeout of its own, so uvicorn is always the side that closes an idle one. A
# request the proxy sends on a socket at the moment uvicorn closes it is reset
# (ECONNRESET) and answered 500 (#1862). At uvicorn's 5 s default the gaps
# between bursts of traffic hit that window often; 65 s makes it rare. It is a
# mitigation, not a guarantee: Node ignores a Keep-Alive hint for an agent with
# no timeout of its own. Every uvicorn launch script passes the same value.
UVICORN_TIMEOUT_KEEP_ALIVE_SECONDS: Final = 65


def run_app(settings: Settings | None = None) -> None:
    """Run the application with the configured host and port."""
    import uvicorn

    resolved_settings = settings or get_settings()
    uvicorn.run(
        "app.main:app",
        host=resolved_settings.host,
        port=resolved_settings.port,
        reload=resolved_settings.debug,
        log_level=resolved_settings.log_level.lower(),
        timeout_keep_alive=UVICORN_TIMEOUT_KEEP_ALIVE_SECONDS,
    )


# Create the application instance
app = create_app()


if __name__ == "__main__":
    run_app()
