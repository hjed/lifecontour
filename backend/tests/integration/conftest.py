"""Integration test configuration with Docker PostgreSQL support."""

import asyncio
import json
import os
import subprocess
import time
from base64 import b64encode
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

import pytest
import pytest_asyncio
from dishka import AsyncContainer
from dishka.integrations.fastapi import setup_dishka as setup_fastapi_dishka
from dishka.integrations.starlette import setup_dishka as setup_starlette_dishka
from fastmcp import FastMCP
from fastmcp.server.auth.auth import AuthProvider
from itsdangerous import TimestampSigner
from meilisearch import Client as MeiliSearchClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.infrastructure.config import get_settings
from app.infrastructure.events.outbox_repository import OutboxEvent
from app.infrastructure.search.journal_indexing_service import JournalIndexingService
from app.infrastructure.search.meilisearch_client import (
    get_index_name,
    get_meilisearch_client,
)
from app.infrastructure.search.search_indexer import SearchIndexer
from tests.integration.migration_helpers import (
    MigrationTemplates,
    RunAlembic,
    drop_stale_templates,
    run_alembic_in_process,
)
from tests.integration.sse_helpers import reset_sse_starlette_appstatus_event

# Constants
DOCKER_COMPOSE_FILE = "docker-compose.yml"
MAX_DB_STARTUP_RETRIES = 30


def get_workspace_env() -> dict[str, str]:
    import json
    import subprocess
    import typing
    from pathlib import Path

    project_root = Path(__file__).parent.parent.parent.parent
    script = project_root / "scripts" / "workspace_env.py"
    result = subprocess.run(
        ["python3", str(script), "json"], check=True, capture_output=True, text=True
    )
    return typing.cast(dict[str, str], json.loads(result.stdout))


workspace_env = get_workspace_env()
CONTAINER_PREFIX = workspace_env.get("CONTAINER_PREFIX", "pms")
CONTAINER_NAME_FILTER = f"name={CONTAINER_PREFIX}-postgres"
BACKEND_POSTGRES_CONTAINER = f"{CONTAINER_PREFIX}-postgres"


@dataclass
class DatabaseConfig:
    """Centralized database configuration for tests."""

    host: str
    port: str
    user: str
    password: str
    name: str

    @classmethod
    def from_environment(cls) -> DatabaseConfig:
        """Create database config from environment variables with defaults."""
        return cls(
            host=os.getenv("TEST_DB_HOST", "localhost"),
            port=os.getenv("TEST_DB_PORT", workspace_env.get("DB_TEST_PORT", "5433")),
            user=os.getenv("TEST_DB_USER", "postgres"),
            password=os.getenv("TEST_DB_PASSWORD", "postgres"),
            name=os.getenv("TEST_DB_NAME", "personal_management_test"),
        )

    def get_async_url(self) -> str:
        """Get async database URL for SQLAlchemy."""
        return f"postgresql+asyncpg://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"

    def get_sync_url(self) -> str:
        """Get sync database URL for FastAPI."""
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"


class DockerManager:
    """Manages Docker operations for integration tests."""

    def __init__(self):
        self.backend_dir = self._get_backend_directory()
        self.project_root = self._get_project_root()
        self.docker_compose_cmd = self._get_docker_compose_cmd()
        # Keep a local copy so Docker/migration helpers don't rely on module globals.
        self.db_config = DatabaseConfig.from_environment()

    def _run_psql_in_container(
        self, container_name: str, database: str, sql: str
    ) -> None:
        """Execute a SQL statement via psql inside the Postgres container.

        This is used to reset the test database deterministically between runs.
        """
        subprocess.run(
            [
                "docker",
                "exec",
                container_name,
                "psql",
                "-U",
                "postgres",
                "-d",
                database,
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                sql,
            ],
            capture_output=True,
            text=True,
            check=True,
        )

    def _reset_test_database(self, container_name: str) -> None:
        """Drop + recreate the integration test database.

        We do this before running Alembic migrations because local runs can leave
        the test database in a partially-migrated state (e.g. if a previous test
        session crashed before teardown). That makes migrations non-deterministic
        and can cause failures like DuplicateTable.
        """
        db_name = self.db_config.name

        print(f"Resetting test database: {db_name}")

        # WITH (FORCE) terminates any remaining sessions atomically before
        # dropping the database, preventing the "being accessed by other users"
        # race condition that occurs when a dev backend container reconnects
        # immediately after a separate pg_terminate_backend call.
        # Requires PostgreSQL 13+ (we use postgres:15-alpine).
        self._run_psql_in_container(
            container_name,
            "postgres",
            f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE);",
        )
        self._run_psql_in_container(
            container_name,
            "postgres",
            f"CREATE DATABASE {db_name};",
        )

        # Ensure required extensions exist for migrations (many migrations use gen_random_uuid()).
        # NOTE: gen_random_uuid() is provided by pgcrypto.
        self._run_psql_in_container(
            container_name,
            db_name,
            'CREATE EXTENSION IF NOT EXISTS "uuid-ossp";',
        )
        self._run_psql_in_container(
            container_name,
            db_name,
            'CREATE EXTENSION IF NOT EXISTS "pg_trgm";',
        )
        self._run_psql_in_container(
            container_name,
            db_name,
            "CREATE EXTENSION IF NOT EXISTS pgcrypto;",
        )

    def _get_backend_directory(self) -> str:
        """Get the backend directory path."""
        return os.path.dirname(os.path.dirname(os.path.dirname(__file__)))

    def _get_project_root(self) -> str:
        """Get the project root directory path."""
        return os.path.dirname(self.backend_dir)

    def _get_docker_compose_cmd(self) -> list[str]:
        """Get the appropriate docker compose command."""
        # Try docker compose first (plugin version - preferred in CI)
        try:
            result = subprocess.run(
                ["docker", "compose", "--version"],
                check=True,
                capture_output=True,
                text=True,
            )
            if "Docker Compose" in result.stdout:
                return ["docker", "compose"]
        except subprocess.CalledProcessError, FileNotFoundError:
            pass

        # Try docker-compose (standalone version)
        try:
            result = subprocess.run(
                ["docker-compose", "--version"],
                check=True,
                capture_output=True,
                text=True,
            )
            if "docker-compose" in result.stdout:
                return ["docker-compose"]
        except subprocess.CalledProcessError, FileNotFoundError:
            pass

        # Default to docker compose (newer version)
        return ["docker", "compose"]

    def is_container_running(self, container_filter: str) -> bool:
        """Check if a container matching the filter is running."""
        try:
            result = subprocess.run(
                [
                    "docker",
                    "ps",
                    "--filter",
                    container_filter,
                    "--format",
                    "{{.Names}}",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return bool(result.stdout.strip())
        except subprocess.CalledProcessError:
            return False

    def get_container_name(self, name_filter: str) -> str | None:
        """Get the actual container name matching the filter."""
        try:
            result = subprocess.run(
                ["docker", "ps", "--filter", name_filter, "--format", "{{.Names}}"],
                capture_output=True,
                text=True,
                check=True,
            )
            return result.stdout.strip() or None
        except subprocess.CalledProcessError:
            return None

    def start_database(self) -> None:
        """Start Docker PostgreSQL container for testing."""
        try:
            # If the container isn't running yet, bring up the test-backend profile.
            # If it's already running, we keep it (to avoid disrupting dev workflows),
            # but we still reset the *test database* so migrations are deterministic.
            if not self.is_container_running(f"name={BACKEND_POSTGRES_CONTAINER}"):
                subprocess.run(
                    self.docker_compose_cmd
                    + [
                        "-f",
                        DOCKER_COMPOSE_FILE,
                        "--profile",
                        "test-backend",
                        "--env-file",
                        ".env.test",
                        "up",
                        "-d",
                    ],
                    cwd=self.project_root,
                    check=True,
                    env={**os.environ, **workspace_env},
                )
            else:
                print("Test database container already running")

            # Wait for database to be ready
            self._wait_for_database_ready()

            container_name = (
                self.get_container_name(CONTAINER_NAME_FILTER)
                or BACKEND_POSTGRES_CONTAINER
            )

            # Reset the test DB to avoid partially-migrated state from previous runs.
            self._reset_test_database(container_name)

            # Run database migrations
            print("Running database migrations...")
            self._run_migrations()

        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"Failed to start test database: {e}") from e

    def stop_database(self) -> None:
        """Stop Docker PostgreSQL container."""
        try:
            subprocess.run(
                self.docker_compose_cmd
                + [
                    "-f",
                    DOCKER_COMPOSE_FILE,
                    "--profile",
                    "test-backend",
                    "down",
                    "-v",
                ],
                cwd=self.project_root,
                check=True,
                env={**os.environ, **workspace_env},
            )
            print("Test database stopped")
        except subprocess.CalledProcessError as e:
            print(f"Warning: Failed to stop test database: {e}")

    def _run_migrations(self) -> None:
        """Run database migrations on test database."""
        try:
            import os
            import sys

            # Set test environment and database URL
            test_env = {
                **os.environ,
                "ENVIRONMENT": "test",
                "DATABASE_URL": self.db_config.get_async_url(),
            }

            print(f"Running migrations from directory: {self.backend_dir}")
            print(f"Python executable: {sys.executable}")
            print(f"Database URL: {test_env['DATABASE_URL']}")

            # Run migrations using alembic directly
            result = subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=self.backend_dir,
                capture_output=True,
                text=True,
                check=True,
                env=test_env,
            )
            print("Database migrations completed successfully")
            print(f"Migration output: {result.stdout}")

        except subprocess.CalledProcessError as e:
            print(f"Migration output: {e.stdout}")
            print(f"Migration error: {e.stderr}")
            raise RuntimeError(f"Failed to run migrations: {e}") from e

    def _wait_for_database_ready(self) -> None:
        """Wait for the database to be ready to accept connections."""
        for _i in range(MAX_DB_STARTUP_RETRIES):
            try:
                container_name = self.get_container_name(CONTAINER_NAME_FILTER)
                if not container_name:
                    time.sleep(1)
                    continue

                result = subprocess.run(
                    ["docker", "exec", container_name, "pg_isready", "-U", "postgres"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                if result.returncode == 0:
                    print("Test database is ready")
                    time.sleep(2)  # Give it a bit more time
                    return
            except subprocess.CalledProcessError:
                pass

            time.sleep(1)

        raise RuntimeError("Test database failed to start within timeout")


# Global instances
_docker_manager = DockerManager()
_db_config = _docker_manager.db_config


@pytest.fixture(scope="session")
def db_config() -> DatabaseConfig:
    """Shared database configuration fixture for integration tests."""
    return _db_config


def get_test_database_url() -> str:
    """Get test database URL from environment variables or use defaults."""
    # Use development database if available
    if _is_dev_database_available():
        return "postgresql+asyncpg://dev_user:dev_password@localhost:5432/personal_management_dev"

    return _db_config.get_async_url()


def restore_environment_variables(original_values: dict[str, str | None]) -> None:
    """Helper function to restore environment variables."""
    for key, value in original_values.items():
        if value is not None:
            os.environ[key] = value
        elif key in os.environ:
            del os.environ[key]


def clear_caches() -> None:
    """Helper function to clear FastAPI caches."""
    from app.infrastructure.config import get_settings
    from app.infrastructure.database import (
        get_async_database_engine,
        get_database_engine,
    )

    get_settings.cache_clear()
    get_database_engine.cache_clear()
    get_async_database_engine.cache_clear()


@asynccontextmanager
async def _authenticated_client_context(
    async_connection: AsyncConnection,
    test_settings: Any,
    test_user: Any,
    *,
    start_lifespan: bool = False,
) -> AsyncGenerator[Any]:
    """Create an authenticated async client for integration tests."""
    from dishka import Provider, Scope, make_async_container, provide
    from dishka.integrations.fastapi import FastapiProvider
    from httpx import ASGITransport, AsyncClient

    from app.infrastructure.auth.google_token_service import GoogleTokenService
    from app.infrastructure.auth.models import SessionUser
    from app.infrastructure.auth.oauth_service import OAuthService
    from app.infrastructure.config import Settings
    from app.infrastructure.di.auth import AdminAccess
    from app.infrastructure.di.contacts import ContactProvider
    from app.infrastructure.di.dashboard import DashboardProvider
    from app.infrastructure.di.infrastructure import InfrastructureProvider
    from app.infrastructure.di.integrations import IntegrationProvider
    from app.infrastructure.di.journal import JournalProvider
    from app.infrastructure.di.settings import SettingsProvider
    from app.infrastructure.di.tasks import TaskProvider
    from app.infrastructure.events.outbox_event_publisher import OutboxEventPublisher
    from app.infrastructure.search.search_service import SearchService
    from app.main import create_app

    class TestDatabaseProvider(Provider):
        """Provides the test savepoint connection to the DI container."""

        def __init__(self, connection: AsyncConnection):
            super().__init__()
            self.connection = connection

        @provide(scope=Scope.REQUEST)
        def get_connection(self) -> AsyncConnection:
            return self.connection

    class TestAuthProvider(Provider):
        """Test provider for authenticated client."""

        @provide(scope=Scope.APP)
        def get_settings(self) -> Settings:
            """Get test settings for app scope."""
            return cast(Settings, test_settings)

        @provide(scope=Scope.REQUEST)
        def get_session_user(self) -> SessionUser:
            return cast(SessionUser, test_user)

        @provide(scope=Scope.REQUEST)
        def require_admin(self) -> AdminAccess:
            # Test session users hold all scopes, including admin.
            return AdminAccess()

        @provide(scope=Scope.REQUEST)
        def get_oauth_service(self, settings: Settings) -> OAuthService:
            """Get OAuth service instance for request scope."""
            return OAuthService(settings)

        @provide(scope=Scope.REQUEST)
        def get_google_token_service(
            self, connection: AsyncConnection, settings: Settings
        ) -> GoogleTokenService:
            return GoogleTokenService(
                connection=connection, encryption_key=settings.google_encryption_key
            )

        @provide(scope=Scope.APP)
        def get_search_service(self) -> SearchService:
            """Get search service (test stub)."""
            return SearchService()

        @provide(scope=Scope.REQUEST)
        def get_outbox_event_publisher(
            self, connection: AsyncConnection
        ) -> OutboxEventPublisher:
            """Get outbox event publisher for request scope."""
            return OutboxEventPublisher(connection)

    original_values = {"DATABASE_URL": os.environ.get("DATABASE_URL")}
    if start_lifespan:
        os.environ["DATABASE_URL"] = str(test_settings.database_url)
        clear_caches()

    app = create_app(settings=test_settings)
    test_container = make_async_container(
        TestDatabaseProvider(async_connection),
        InfrastructureProvider(),
        TestAuthProvider(),
        ContactProvider(),
        JournalProvider(),
        TaskProvider(),
        DashboardProvider(),
        IntegrationProvider(),
        SettingsProvider(),
        FastapiProvider(),
    )

    try:
        try:
            await app.state.dishka_container.close()
        except RuntimeError, AttributeError:
            pass

        app.state.dishka_container = test_container
        setup_fastapi_dishka(test_container, app)
        mcp_app = getattr(app.state, "mcp_app", None)
        if mcp_app is not None:
            mcp_app.state.dishka_container = test_container
            setup_starlette_dishka(test_container, mcp_app)

        @asynccontextmanager
        async def client_context() -> AsyncGenerator[AsyncClient]:
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                client.cookies.set(
                    "session",
                    _create_session_cookie_value(
                        {"user": test_user.model_dump(mode="json")},
                        test_settings.session_secret_key,
                    ),
                )
                yield client

        if start_lifespan:
            reset_sse_starlette_appstatus_event()
            async with app.router.lifespan_context(app):
                async with client_context() as client:
                    yield client
        else:
            async with client_context() as client:
                yield client
    finally:
        if not start_lifespan:
            await test_container.close()
        if start_lifespan:
            reset_sse_starlette_appstatus_event()
            restore_environment_variables(original_values)
            clear_caches()


def start_test_database():
    """Start Docker PostgreSQL container for testing."""
    _docker_manager.start_database()


def stop_test_database():
    """Stop Docker PostgreSQL container."""
    _docker_manager.stop_database()


def _is_dev_database_available() -> bool:
    """Check if development database is available."""
    try:
        import psycopg2

        # Try to connect to development database
        conn = psycopg2.connect(
            host="localhost",
            port=5432,
            database="personal_management_dev",
            user="dev_user",
            password="dev_password",
        )
        conn.close()
        return True
    except psycopg2.Error, OSError:
        return False


@pytest.fixture(scope="session")
def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """Setup and teardown test database for the entire test session."""
    # Skip Docker setup in CI - services are provided by GitHub Actions
    if os.getenv("CI") or os.getenv("GITHUB_ACTIONS"):
        print("Running in CI - using GitHub Actions services")
        yield
        return

    # Check if development database is available
    if _is_dev_database_available():
        print("Using existing development database for integration tests")
        yield
        return

    # Local development - use Docker Compose
    print("Running locally - starting Docker services")
    start_test_database()
    yield
    stop_test_database()


@pytest_asyncio.fixture(scope="function")
async def async_engine(setup_test_database) -> AsyncGenerator[AsyncEngine]:
    """Create async database engine for testing."""
    engine = create_async_engine(
        get_test_database_url(),
        echo=False,  # Set to True for SQL debugging
        pool_pre_ping=True,
        pool_recycle=300,
    )
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def async_connection(
    async_engine: AsyncEngine,
) -> AsyncGenerator[AsyncConnection]:
    """Create an async connection wrapped in a test-owned outer transaction.

    Application code commits as-you-go (issue #945): service-layer units of work
    call ``connection.commit()``, which would end the test's transaction. To keep
    tests isolated we open one outer transaction here and mark the connection with
    ``EXTERNAL_TRANSACTION_MARKER`` so that ``unit_of_work`` / ``savepoint``
    emulate commit/rollback with SAVEPOINTs instead, leaving the outer
    transaction intact.

    Writes therefore stay visible to later reads on this shared connection
    (exercising read-after-write within a test) while the single ``rollback()``
    at teardown discards everything — no DDL touched, no state leakage.

    Database schema is expected to be prepared (migrated) before tests run.
    In local development this is typically done when starting the test
    database (e.g. via setup_test_database / DockerManager.start_database()).
    In CI, migrations are applied by the workflow before pytest is invoked.
    """
    from app.infrastructure.unit_of_work import EXTERNAL_TRANSACTION_MARKER

    async with async_engine.connect() as conn:
        await conn.begin()
        conn.info[EXTERNAL_TRANSACTION_MARKER] = True
        try:
            yield conn
        finally:
            conn.info.pop(EXTERNAL_TRANSACTION_MARKER, None)
            await conn.rollback()


@pytest_asyncio.fixture
async def clean_database(
    async_connection: AsyncConnection,
) -> AsyncGenerator[AsyncConnection]:
    """Provide a clean database connection for each test."""
    # Since we're using transaction rollback, each test starts with a clean state
    yield async_connection


@pytest.fixture
def integration_test_client():
    """Create test client for integration tests with real database setup."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    # Store original environment values
    original_values = {
        "DATABASE_URL": os.environ.get("DATABASE_URL"),
        "ALLOWED_HOSTS": os.environ.get("ALLOWED_HOSTS"),
        "REDIS_URL": os.environ.get("REDIS_URL"),
    }

    # Set environment variables for test database and allowed hosts
    os.environ["DATABASE_URL"] = _db_config.get_sync_url()
    os.environ["ALLOWED_HOSTS"] = '["*"]'
    os.environ["REDIS_URL"] = os.environ.get("REDIS_URL") or (
        "redis://localhost:" + workspace_env.get("REDIS_TEST_PORT", "6380")
    )

    # Clear the cached settings and database engine
    clear_caches()

    try:
        app = create_app()
        yield TestClient(app)
    finally:
        # Restore original environment
        restore_environment_variables(original_values)
        # Clear cache again to restore original settings
        clear_caches()


# Shared fixtures for API integration tests with authentication
@pytest.fixture
def test_user():
    """Create a test user for authentication."""
    from app.infrastructure.auth.models import SessionUser
    from tests.integration.contact_seeding import TEST_USER_ID

    return SessionUser(
        id=TEST_USER_ID,
        email="test@example.com",
        name="Test User",
        avatar_url="https://example.com/avatar.jpg",
        provider="test",
    )


def _create_session_cookie_value(session_data: dict[str, Any], secret_key: str) -> str:
    """Create a Starlette SessionMiddleware-compatible session cookie value."""
    encoded_session = b64encode(json.dumps(session_data).encode("utf-8"))
    signer = TimestampSigner(secret_key)
    return signer.sign(encoded_session).decode("utf-8")


@pytest.fixture
def test_settings():
    """Create test settings that allow all hosts and use the correct test database."""
    from app.infrastructure.config import Settings

    return Settings(
        debug=True,
        database_url=get_test_database_url(),  # Use the same database URL as other integration tests
        redis_url=os.getenv(
            "REDIS_URL",
            "redis://localhost:" + workspace_env.get("REDIS_TEST_PORT", "6380"),
        ),  # Use test Redis port
        meilisearch_url=os.getenv(
            "MEILISEARCH_URL",
            "http://localhost:" + workspace_env.get("MEILI_TEST_PORT", "7701"),
        ),
        meilisearch_api_key=os.getenv("MEILISEARCH_API_KEY", "test_master_key"),
        immich_encryption_key=os.getenv(
            "IMMICH_ENCRYPTION_KEY", "uO6F-e9F_m65sS8Yh1c4G6fM2D_jO4rV3U-f1Y-tLnM="
        ),
        allowed_hosts=["*"],  # Allow all hosts for testing
        cors_origins=["*"],
    )


@pytest.fixture(scope="session", autouse=True)
def shared_mcp_server() -> Iterator[None]:
    """Mount one FastMCP server in every app the suite builds without MCP auth.

    Building a server registers every tool and generates its JSON schemas,
    which was most of each API and MCP test's setup. Each app still gets its
    own HTTP transport, Dishka wiring and lifespan; only the tool registry is
    shared, so tests must never mutate it.

    Only ``create_app``'s call is redirected: an app with an auth provider, and
    every direct ``create_mcp_server()`` caller (the read-only AI server, which
    sanitises its tools' schemas in place, and the coverage guards), still
    build their own.
    """
    import app.main as main_module
    from app.mcp.server import create_mcp_app, create_mcp_server

    built: list[FastMCP[None]] = []

    def create_mcp_app_sharing_server(
        container: AsyncContainer,
        auth_provider: AuthProvider | None = None,
        allowed_hosts: list[str] | None = None,
    ) -> object:
        if auth_provider is not None:
            return create_mcp_app(
                container, auth_provider=auth_provider, allowed_hosts=allowed_hosts
            )
        if not built:
            built.append(create_mcp_server(auth=None))
        return create_mcp_app(container, allowed_hosts=allowed_hosts, server=built[0])

    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(main_module, "create_mcp_app", create_mcp_app_sharing_server)
        yield


@pytest.fixture
def authenticated_app(test_settings):
    """Create a FastAPI app for testing."""
    from app.main import create_app

    # Note: With Dishka, authentication is handled through the container
    # For integration tests, we use the real authentication flow
    # Individual tests can mock the session as needed
    app = create_app(settings=test_settings)
    return app


@pytest.fixture
def mock_search_service():
    """Create a mock search service for testing."""
    from unittest.mock import MagicMock

    def _create_mock_service(search_results: dict[str, Any]):
        mock_service = MagicMock()
        mock_service.search_contacts.return_value = search_results
        mock_service.global_search.return_value = search_results
        return mock_service

    return _create_mock_service


@pytest.fixture
def authenticated_search_client(
    test_settings, mock_search_service, test_user, async_connection
):
    """
    Create a test client with authentication and search service mocking.

    Returns a tuple of (test_client, setup_search_mock).
    The setup_search_mock can be called with search results to set up the mock.
    """
    from typing import cast

    from dishka import Provider, Scope, make_async_container, provide
    from dishka.integrations.fastapi import setup_dishka
    from fastapi.testclient import TestClient

    from app.infrastructure.auth.models import SessionUser
    from app.infrastructure.config import Settings
    from app.infrastructure.di.auth import AdminAccess
    from app.infrastructure.search.search_service import SearchService

    # Use a mutable container to store the mock service so it can be updated
    mock_service_container = {"instance": None}

    class SearchServiceWrapper:
        """Wrapper that defers to mock or real service at runtime."""

        def __init__(self, mock_container: dict[str, Any]):
            self.mock_container = mock_container

        def _get_service(self):
            """Get the appropriate service (mock or real)."""
            if self.mock_container["instance"] is not None:
                return self.mock_container["instance"]
            return SearchService()

        def __getattr__(self, name):
            """Delegate all method calls to the appropriate service."""
            return getattr(self._get_service(), name)

    class TestAuthSearchProvider(Provider):
        """Test provider for authenticated search client."""

        @provide(scope=Scope.APP)
        def get_settings(self) -> Settings:
            """Get test settings for app scope."""
            return cast(Settings, test_settings)

        @provide(scope=Scope.REQUEST)
        def get_session_user(self) -> SessionUser:
            return cast(SessionUser, test_user)

        @provide(scope=Scope.REQUEST)
        def require_admin(self) -> AdminAccess:
            # Test session users hold all scopes, including admin.
            return AdminAccess()

        @provide(scope=Scope.APP)
        def get_search_service(self) -> SearchService:
            # Return a wrapper that defers to mock or real service at runtime
            return cast(SearchService, SearchServiceWrapper(mock_service_container))

    def setup_search_mock(search_results: dict[str, Any]):
        """Setup search mock for testing."""
        mock_service_container["instance"] = mock_search_service(search_results)
        return mock_service_container["instance"]

    class TestDatabaseProvider(Provider):
        """Provides the test savepoint connection to the DI container."""

        def __init__(self, connection: AsyncConnection):
            super().__init__()
            self.connection = connection

        @provide(scope=Scope.REQUEST)
        def get_connection(self) -> AsyncConnection:
            return self.connection

    # Create app with test settings
    from dishka.integrations.fastapi import FastapiProvider

    from app.infrastructure.di.contacts import ContactProvider
    from app.infrastructure.di.dashboard import DashboardProvider
    from app.infrastructure.di.infrastructure import InfrastructureProvider
    from app.infrastructure.di.integrations import IntegrationProvider
    from app.infrastructure.di.journal import JournalProvider
    from app.infrastructure.di.settings import SettingsProvider
    from app.infrastructure.di.tasks import TaskProvider
    from app.main import create_app

    app = create_app(settings=test_settings)

    # Replace container with test container
    # TestAuthSearchProvider provides Settings, SessionUser, and SearchService
    # IMPORTANT: TestAuthSearchProvider must come AFTER ContactProvider because
    # ContactProvider also provides SearchService (duplicate in production code).
    # Later providers override earlier ones in Dishka.
    test_container = make_async_container(
        TestDatabaseProvider(async_connection),
        InfrastructureProvider(),
        ContactProvider(),
        JournalProvider(),
        # The journal list reads its tasks-due indicator through
        # ``TaskReadService``. Without this the endpoint answers 500 rather than
        # failing to resolve at construction, so a test that only reads the body
        # goes on passing while the route is broken.
        TaskProvider(),
        DashboardProvider(),
        IntegrationProvider(),
        SettingsProvider(),
        TestAuthSearchProvider(),  # Must be after ContactProvider to override SearchService
        FastapiProvider(),
    )
    # Don't try to close the old container - just replace it
    app.state.dishka_container = test_container
    setup_dishka(test_container, app)

    test_client = TestClient(app)
    return test_client, setup_search_mock


@pytest_asyncio.fixture
async def authenticated_client(
    async_connection: AsyncConnection, test_settings, test_user
):
    """Create an authenticated test client for integration tests.

    Uses the test savepoint connection (async_connection) so that all DB writes
    during a test are rolled back when the savepoint is released, preventing
    state leakage between tests.
    """
    async with _authenticated_client_context(
        async_connection,
        test_settings,
        test_user,
    ) as client:
        yield client


@pytest_asyncio.fixture
async def authenticated_lifespan_client(
    async_connection: AsyncConnection, test_settings, test_user
) -> AsyncGenerator[Any]:
    """Provide an authenticated client factory that manages app lifespan."""

    @asynccontextmanager
    async def factory() -> AsyncGenerator[Any]:
        async with _authenticated_client_context(
            async_connection,
            test_settings,
            test_user,
            start_lifespan=True,
        ) as client:
            yield client

    yield factory


@pytest.fixture
def app_uses_test_meilisearch(monkeypatch: pytest.MonkeyPatch, test_settings):
    """Point the app's own ``SearchService`` at the test MeiliSearch.

    The mounted app builds ``SearchService()`` from the cached ``get_settings()``
    (environment) and the lru_cached client factory, so without this a real search
    through the REST endpoints or MCP tools would hit the default dev URL and fail.
    """
    monkeypatch.setenv("MEILISEARCH_URL", test_settings.meilisearch_url)
    monkeypatch.setenv("MEILISEARCH_API_KEY", test_settings.meilisearch_api_key)
    # Both the settings and the client factory are lru_cached, so an earlier
    # test may have pinned the default URL; clear both before and after.
    get_settings.cache_clear()
    get_meilisearch_client.cache_clear()
    yield
    get_settings.cache_clear()
    get_meilisearch_client.cache_clear()


def _test_meilisearch_client(test_settings) -> MeiliSearchClient:
    return MeiliSearchClient(
        url=test_settings.meilisearch_url, api_key=test_settings.meilisearch_api_key
    )


def _empty_index(client: MeiliSearchClient, index_name: str) -> None:
    task = client.index(index_name).delete_all_documents()
    client.wait_for_task(task.task_uid)


def _created_event(event_type: str, aggregate_id: int, key: str) -> OutboxEvent:
    now = datetime.now(UTC)
    return OutboxEvent(
        id=aggregate_id,
        event_id=f"test-index-{event_type}-{aggregate_id}",
        aggregate_id=aggregate_id,
        event_type=event_type,
        event_data={key: aggregate_id},
        occurred_at=now,
        retry_count=0,
        created_at=now,
    )


@pytest_asyncio.fixture
async def index_journal(
    clean_database: AsyncConnection, test_settings, app_uses_test_meilisearch
) -> Callable[[int], Awaitable[None]]:
    """Index one already-inserted journal into the test MeiliSearch.

    Journals written straight to SQL in a test are never indexed (indexing is
    event-driven), and the index is not rolled back with the database, so this
    empties the journals index first — stale documents from earlier sessions
    reuse the same ids — and then indexes on demand through the real
    ``JournalIndexingService`` so documents look exactly as they do in prod.
    """
    client = _test_meilisearch_client(test_settings)
    service = JournalIndexingService(db_connection=clean_database, client=client)
    index_name = get_index_name("journals")
    service._ensure_journals_index_exists(index_name)
    _empty_index(client, index_name)

    async def _index(journal_id: int) -> None:
        await service.process_event(
            _created_event("JournalCreated", journal_id, "journal_id")
        )

    return _index


@pytest_asyncio.fixture
async def index_contact(
    clean_database: AsyncConnection, test_settings, app_uses_test_meilisearch
) -> Callable[[int], Awaitable[None]]:
    """Index one already-seeded contact into the test MeiliSearch.

    The contacts counterpart of ``index_journal``: empties the contacts index,
    then indexes on demand through the real ``SearchIndexer``.
    """
    indexer = SearchIndexer(db_connection=clean_database)
    index_name = get_index_name("contacts")
    indexer._ensure_contacts_index_exists(index_name)
    _empty_index(_test_meilisearch_client(test_settings), index_name)

    async def _index(contact_id: int) -> None:
        await indexer.process_event(
            _created_event("ContactCreated", contact_id, "contact_id")
        )

    return _index


@pytest.fixture
def redis_pool():
    """Create a mock Redis pool for testing."""
    from unittest.mock import AsyncMock

    mock_redis = AsyncMock()
    mock_redis.ping = AsyncMock(return_value=True)
    mock_redis.close = AsyncMock()
    return mock_redis


@pytest.fixture
def mock_session_user(test_user):
    """Provide a mock session user for testing."""
    return test_user


class ContactFactory:
    """Factory for creating contacts in integration tests."""

    def __init__(self, client):
        self.client = client

    async def create_contact(
        self, first_name: str, last_name: str | None = None
    ) -> dict[str, Any]:
        """Create a contact via API and return the response data."""
        request_data = {
            "data": {
                "type": "contacts",
                "attributes": {
                    "first_name": first_name,
                    "last_name": last_name,
                    "contact_methods": [],
                    "addresses": [],
                    "notes": [],
                },
            }
        }

        response = await self.client.post("/api/contacts", json=request_data)
        assert response.status_code == 201
        return response.json()["data"]  # type: ignore[no-any-return]

    async def create_relationship(
        self,
        from_contact_id: int,
        to_contact_id: int | None,
        relationship_type: Any,
        *,
        to_user: bool = False,
    ) -> dict[str, Any]:
        """Create a relationship via API and return the response data."""
        from core_shared.models.contacts.entities import RelationshipType

        # Convert enum to string if needed
        if isinstance(relationship_type, RelationshipType):
            relationship_type_str = relationship_type.value
        else:
            relationship_type_str = relationship_type

        attributes: dict[str, Any] = {
            "relationship_type": relationship_type_str,
            "from_contact_id": from_contact_id,
            "to_user": to_user,
        }
        if to_contact_id is not None:
            attributes["to_contact_id"] = to_contact_id

        request_data = {
            "data": {
                "type": "contact_relationships",
                "attributes": attributes,
            }
        }

        response = await self.client.post(
            f"/api/contacts/{from_contact_id}/relationships", json=request_data
        )
        assert response.status_code == 201
        return response.json()["data"]  # type: ignore[no-any-return]


@pytest_asyncio.fixture
async def contact_factory(authenticated_client):
    """Provide a ContactFactory for integration tests."""
    return ContactFactory(authenticated_client)


# Journal integration test fixtures
@pytest_asyncio.fixture
async def db_connection(async_connection: AsyncConnection) -> AsyncConnection:
    """Alias for async_connection for journal integration tests."""
    return async_connection


@pytest_asyncio.fixture
async def sample_journal_id(async_connection: AsyncConnection) -> int:
    """Create a sample journal for testing and return its ID."""
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    query = text("""
        INSERT INTO journals (user_id, title, content, event_date_range_start, event_date_range_end)
        VALUES (:user_id, :title, :content, :start, :end)
        RETURNING id
    """)

    result = await async_connection.execute(
        query,
        {
            "user_id": "test-user-123",
            "title": "Test Journal",
            "content": "Test content",
            "start": now,
            "end": now + timedelta(hours=1),
        },
    )
    row = result.fetchone()
    assert row is not None
    return int(row[0])


@pytest_asyncio.fixture
async def journal_repository(async_connection: AsyncConnection) -> Any:
    """The journal repository on the test's single savepoint connection."""
    from app.core.journal.adapters.sql.journal_repository import SqlJournalRepository

    return SqlJournalRepository(async_connection)


@pytest_asyncio.fixture
async def user_settings_repository(async_connection: AsyncConnection) -> Any:
    """The settings repository, for tests that fix the acting user's timezone."""
    from app.core.settings.adapters.sql.user_settings_repository import (
        SqlUserSettingsRepository,
    )

    return SqlUserSettingsRepository(async_connection)


@pytest_asyncio.fixture
async def task_repository(async_connection: AsyncConnection) -> Any:
    """The task repository on the test's single savepoint connection.

    Here rather than in ``task_seeding`` for the reason ``task_anchors`` gives
    below: its consumers sit in ``tasks/``, ``api/`` and ``mcp/``, and the
    surface tests need it to *seed* a task in a given status — reaching
    ``cancelled`` through the surface under test would make the arrange step
    depend on the behaviour being asserted.
    """
    from app.core.tasks.adapters.sql.task_repository import SqlTaskRepository

    return SqlTaskRepository(async_connection)


@pytest_asyncio.fixture
async def task_anchors(journal_repository: Any) -> tuple[int, int]:
    """A creating journal and a future-dated due journal, as ``(creating, due)``.

    Every file exercising task *creation* — the service, the endpoint and the MCP
    tool — starts from this same position. It lives here rather than in
    ``task_seeding`` because those three files sit in different directories whose
    only shared conftest is this one, and pytest discovers fixtures by
    inheritance rather than by import (importing them instead trips ruff's F811
    at every test that names one).
    """
    from tests.integration.tasks.task_seeding import create_journal

    creating_id = await create_journal(journal_repository, title="Where it arose")
    due_id = await create_journal(
        journal_repository, title="Where it matters", days_offset=7
    )
    return creating_id, due_id


@pytest.fixture(scope="session")
def migration_templates(setup_test_database: None) -> Iterator[MigrationTemplates]:
    """The session's template databases, one per revision migration tests start at.

    Templates left by a crashed earlier session are dropped first; this
    session's are dropped when it ends.
    """
    from sqlalchemy.engine import make_url

    admin_url = make_url(get_test_database_url()).set(database="postgres")
    drop_stale_templates(admin_url)
    templates = MigrationTemplates(admin_url, prefix=f"tpl_{os.getpid()}")
    try:
        yield templates
    finally:
        templates.drop_all()


@pytest.fixture
def run_alembic(migration_templates: MigrationTemplates) -> RunAlembic:
    """Return a helper that runs ``alembic [-x k=v ...] <command> <target>``.

    Shared by migration round-trip tests so each does not re-implement the
    invocation; ``x_args`` become alembic ``-x`` arguments. Alembic runs
    in-process (see ``run_alembic_in_process``). Returns alembic's log output.

    The first ``upgrade`` of a fresh ``throwaway_database``, when it carries no
    ``x_args``, is served by cloning a template already migrated to that
    revision instead of migrating from base. Every other command — the
    migration under test included — runs alembic for real.
    """
    from sqlalchemy.engine import make_url

    def _run(
        database_url: str,
        command: str,
        target: str,
        *,
        x_args: Mapping[str, str] | None = None,
    ) -> str:
        db_name = make_url(database_url).database
        if db_name is not None and migration_templates.is_fresh(db_name):
            if command == "upgrade" and not x_args:
                migration_templates.clone_into(db_name, target)
                return f"cloned {db_name} from the template at {target}"
            migration_templates.forget(db_name)
        return run_alembic_in_process(database_url, command, target, x_args=x_args)

    return _run


@pytest_asyncio.fixture
async def throwaway_database(
    request: pytest.FixtureRequest,
    async_engine: AsyncEngine,
    migration_templates: MigrationTemplates,
) -> AsyncGenerator[Any]:
    """Create and drop an isolated database derived from the test engine URL.

    The database name is unique per test and process so migration round-trip
    tests can run in parallel without colliding with each other or the shared
    session database. It is registered as fresh, so ``run_alembic`` may serve
    its first upgrade from a template.
    """
    import re

    base_url = async_engine.url
    raw_name = f"tw_{os.getpid()}_{request.node.name}"
    db_name = re.sub(r"[^a-z0-9_]", "_", raw_name.lower())[:60]
    admin_url = base_url.set(database="postgres")
    target_url = base_url.set(database=db_name)

    admin_engine = create_async_engine(
        admin_url.render_as_string(hide_password=False),
        isolation_level="AUTOCOMMIT",
    )
    try:
        async with admin_engine.connect() as conn:
            await conn.execute(
                text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
            )
            await conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        migration_templates.register_fresh(db_name)
        yield target_url
    finally:
        migration_templates.forget(db_name)
        async with admin_engine.connect() as conn:
            await conn.execute(
                text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
            )
        await admin_engine.dispose()
