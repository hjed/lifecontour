"""
Application configuration using Pydantic Settings.

Handles environment variables, defaults, and validation for all
application settings including database, security, and external services.
"""

import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

from core_shared.product import PRODUCT_NAME, PRODUCT_URL
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Default on-disk cache location for outdoor-logbook basemap tiles. Resolved
# once at import; overridable via LOGBOOK_TILE_CACHE_DIR.
_DEFAULT_TILE_CACHE_DIR = str(Path(tempfile.gettempdir()) / "pms-logbook-tiles")


def _origin_from_url(url: str) -> str:
    """Return the bare ``scheme://host[:port]`` origin of a URL, or "".

    Used to derive trusted browser origins from configured app URLs. Any URL
    missing a scheme or host (including the empty string) yields "".
    """
    if not url:
        return ""
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}"


class Settings(BaseSettings):
    """Application settings with environment variable support."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # Prevent automatic JSON parsing for list fields
        env_parse_none_str="",
    )

    # Application settings
    debug: bool = Field(default=False, description="Enable debug mode")
    log_level: str = Field(default="INFO", description="Logging level")
    secret_key: str = Field(
        default="dev-secret-key-change-in-production",
        description="Secret key for JWT tokens",
    )

    # Server settings
    host: str = Field(default="127.0.0.1", description="Server host")
    port: int = Field(default=8000, description="Server port")
    allowed_hosts: str | list[str] = Field(
        default=["localhost", "127.0.0.1", "0.0.0.0"],
        description="Allowed hosts for security",
    )

    # CORS settings
    cors_origins: str | list[str] = Field(
        default=["http://localhost:3000", "http://127.0.0.1:3000"],
        description="Allowed CORS origins",
    )

    # Frontend settings
    frontend_url: str = Field(
        default="http://localhost:3000",
        description="Frontend application URL for OAuth callbacks and redirects",
    )

    # Database settings
    database_url: str = Field(
        default="postgresql://postgres:postgres@localhost:5432/personal_management",
        description="PostgreSQL database URL",
    )
    database_echo: bool = Field(
        default=False, description="Enable SQLAlchemy query logging"
    )

    # Security settings
    access_token_expire_minutes: int = Field(
        default=30, description="JWT access token expiration in minutes"
    )
    refresh_token_expire_days: int = Field(
        default=7, description="JWT refresh token expiration in days"
    )

    # Search settings
    meilisearch_url: str = Field(
        default="http://localhost:7700", description="MeiliSearch server URL"
    )

    # Task queue settings
    redis_url: str = Field(
        default="redis://localhost:6379", description="Redis server URL for task queue"
    )
    task_queue_job_timeout_seconds: int = Field(
        default=300, description="Default timeout for task queue jobs in seconds"
    )
    task_queue_user_job_expiry_hours: int = Field(
        default=24, description="Hours to keep user-job associations in Redis"
    )

    # Redis Streams event bus settings
    stream_name: str = Field(
        default="pms:domain-events",
        description="Redis Stream name for domain events",
    )
    stream_relay_batch_size: int = Field(
        default=50, description="Number of events to relay per batch"
    )
    stream_relay_poll_interval: float = Field(
        default=5.0, description="Relay poll interval in seconds"
    )

    # Buffered (debounced) AI summary generation settings
    summary_refresh_buffer_seconds: int = Field(
        default=300,
        description="Rolling-debounce quiet period before a buffered contact "
        "summary refresh is dispatched to Gemini. Each automated refresh "
        "request resets the timer, so a burst of contact activity costs a "
        "single generation.",
    )
    summary_refresh_sweep_interval: float = Field(
        default=30.0, description="Summary refresh sweeper poll interval in seconds"
    )
    summary_refresh_sweep_batch_size: int = Field(
        default=50,
        description="Maximum buffered summary refreshes to dispatch per sweep",
    )

    # MCP settings
    mcp_enabled: bool = Field(default=True, description="Enable MCP server")
    mcp_mount_path: str = Field(
        default="/mcp-server", description="MCP server mount path"
    )
    meilisearch_api_key: str = Field(default="", description="MeiliSearch API key")
    search_index_prefix: str = Field(
        default="pms_", description="Prefix for search indices"
    )
    search_backfill_interval_seconds: float = Field(
        default=3600.0,
        description="Seconds between automatic contact search backfill cycles",
    )
    enable_reindex_endpoint: bool = Field(
        default=False,
        description="Enable the /api/search/reindex and /api/search/backfill admin "
        "endpoints. "
        "Disabled by default for safety — set ENABLE_REINDEX_ENDPOINT=true "
        "when performing MeiliSearch upgrades or index rebuilds.",
    )
    enable_test_review_items: bool = Field(
        default=False,
        description="Enable the POST /api/journals/review-items test endpoint. "
        "Disabled by default — set ENABLE_TEST_REVIEW_ITEMS=true "
        "only in test/CI environments for E2E review queue testing.",
    )
    enable_test_import_issues: bool = Field(
        default=False,
        description="Enable the POST /api/integrations/import-issues test "
        "endpoint, which records a skipped import address. Disabled by default "
        "- set ENABLE_TEST_IMPORT_ISSUES=true only in test/CI environments for "
        "E2E review testing.",
    )
    enable_test_integration_seeding: bool = Field(
        default=False,
        description="Enable the POST /api/integrations/google/contacts/"
        "test-connect test endpoint, which connects a Google account without "
        "OAuth so the E2E stack can sync against a fake People API. Disabled "
        "by default - set ENABLE_TEST_INTEGRATION_SEEDING=true only in "
        "test/CI environments.",
    )
    enable_test_daily_summary_stub: bool = Field(
        default=False,
        description="Answer daily summary generation with a fixed stub response "
        "instead of calling Gemini, so the E2E stack can produce a generated "
        "summary without a model. Daily summaries only — contact summaries and "
        "similarity assessment still need GEMINI_API_KEY. Refused beside a "
        "configured GEMINI_API_KEY, which it would otherwise silently replace. "
        "Disabled by default — set ENABLE_TEST_DAILY_SUMMARY_STUB=true only in "
        "test/CI environments; the backend logs a warning at startup when it is on.",
    )

    # Outdoor-logbook PDF basemap-tile settings (ITER16-004)
    logbook_tile_base_url: str = Field(
        default="https://tile.openstreetmap.org",
        description="Basemap tile server root for outdoor-logbook PDF GPX maps. "
        "Defaults to OpenStreetMap standard tiles; swappable for a keyed topo "
        "provider. Use the single-host endpoint (not the deprecated {s}. "
        "subdomains) for server-side batch fetching.",
    )
    logbook_tile_user_agent: str = Field(
        default=f"{PRODUCT_NAME} (+{PRODUCT_URL}; outdoor-logbook-pdf)",
        description="User-Agent sent with every basemap tile request. OSM's "
        "tile-usage policy requires a valid, identifying User-Agent.",
    )
    logbook_tile_cache_dir: str = Field(
        default=_DEFAULT_TILE_CACHE_DIR,
        description="On-disk cache directory for fetched basemap tiles "
        "(deduplicates tiles shared across entries/zoom levels).",
    )
    logbook_tile_throttle_per_second: float = Field(
        default=2.0,
        gt=0,
        description="Maximum basemap tiles fetched per second, pacing the "
        "batch export to respect OSM's tile-usage policy. Must be > 0 — a "
        "zero/negative value would silently disable pacing, so it fails fast "
        "at startup instead.",
    )

    # Session settings
    session_secret_key: str = Field(
        default="dev-session-secret-change-in-production",
        description="Secret key for session encryption",
    )

    # OAuth Provider Configuration
    github_client_id: str = Field(default="", description="GitHub OAuth client ID")
    github_client_secret: str = Field(
        default="", description="GitHub OAuth client secret"
    )
    microsoft_client_id: str = Field(
        default="", description="Microsoft OAuth client ID"
    )
    microsoft_client_secret: str = Field(
        default="", description="Microsoft OAuth client secret"
    )
    microsoft_tenant_id: str = Field(
        default="common", description="Microsoft/Azure AD tenant ID"
    )
    discord_client_id: str = Field(default="", description="Discord OAuth client ID")
    discord_client_secret: str = Field(
        default="", description="Discord OAuth client secret"
    )

    # Generic OAuth2 Provider (optional)
    oauth_provider_name: str = Field(
        default="", description="Generic OAuth provider name"
    )
    oauth_client_id: str = Field(default="", description="Generic OAuth client ID")
    oauth_client_secret: str = Field(
        default="", description="Generic OAuth client secret"
    )
    oauth_authorization_url: str = Field(
        default="", description="Generic OAuth authorization URL"
    )
    oauth_token_url: str = Field(default="", description="Generic OAuth token URL")
    oauth_userinfo_url: str = Field(
        default="", description="Generic OAuth user info URL"
    )
    oauth_scopes: str = Field(
        default="openid profile email",
        description="Generic OAuth scopes (space-separated)",
    )
    oauth_token_refresh_threshold_seconds: int = Field(
        default=60,
        description="Seconds before MCP token expiry to proactively refresh "
        "upstream tokens. This is an absolute lead time, so it must stay well "
        "below the upstream access-token lifetime to avoid refreshing on every "
        "request",
    )
    mcp_jwt_signing_key: str = Field(
        default="",
        description="Stable secret for signing MCP OAuth-proxy JWTs and "
        "encrypting persisted OAuth state; survives restarts independent of "
        "the OAuth client secret. Empty falls back to FastMCP's default "
        "(HKDF-from-client-secret) behaviour.",
    )
    mcp_oauth_use_redis_storage: bool = Field(
        default=True,
        description="Store MCP OAuth-proxy state (client registrations and "
        "refresh tokens) in Redis instead of the on-disk file store, so it "
        "survives restarts/redeploys and is shared across replicas",
    )

    # Direct bearer-token (API client) authentication.
    # When ``oauth_issuer`` is set, REST endpoints additionally accept an
    # ``Authorization: Bearer <jwt>`` access token issued by the IdP, validated
    # locally against the IdP's JWKS (resolved via OIDC discovery).
    oauth_issuer: str = Field(
        default="",
        description="OAuth/OIDC issuer URL. Enables direct bearer-token API "
        "auth and is the base for OIDC discovery "
        "({issuer}/.well-known/openid-configuration).",
    )
    oauth_discovery_url: str = Field(
        default="",
        description="Optional explicit OIDC discovery document URL. Defaults to "
        "{oauth_issuer}/.well-known/openid-configuration when empty.",
    )
    oauth_audience: str = Field(
        default="",
        description="Expected 'aud' claim for bearer access tokens "
        "(this API's resource identifier). SECURITY: when empty, audience "
        "validation is skipped and any valid token from the same issuer is "
        "accepted — set this in production.",
    )

    # External services
    google_client_id: str = Field(default="", description="Google OAuth client ID")
    google_client_secret: str = Field(
        default="", description="Google OAuth client secret"
    )
    google_encryption_key: str = Field(
        default="", description="Fernet encryption key for Google OAuth tokens"
    )

    # Strava integration settings
    strava_client_id: str = Field(default="", description="Strava OAuth client ID")
    strava_client_secret: str = Field(
        default="", description="Strava OAuth client secret"
    )
    strava_encryption_key: str = Field(
        default="", description="Fernet encryption key for Strava OAuth tokens"
    )

    # Snipe-IT integration settings
    snipeit_encryption_key: str = Field(
        default="", description="Fernet encryption key for Snipe-IT API key storage"
    )

    immich_encryption_key: str = Field(
        default="", description="Fernet encryption key for Immich API key storage"
    )

    # Gemini AI settings
    gemini_api_key: str = Field(
        default="",
        description="Google Gemini API key for AI-assisted features",
    )
    gemini_model: str = Field(
        default="gemini-decision-1",
        description="Gemini Decisions model that scores same-day journals as possible duplicates",
    )
    gemini_summary_model: str = Field(
        default="gemini-3.6-flash",
        description="Gemini model for AI summary generation (daily + contact summaries)",
    )

    # Observability
    enable_telemetry: bool = Field(
        default=False, description="Enable OpenTelemetry instrumentation"
    )
    otel_exporter_otlp_endpoint: str = Field(
        default="", description="OpenTelemetry OTLP exporter endpoint"
    )
    otel_service_name: str = Field(
        default="personal-management-backend", description="OpenTelemetry service name"
    )

    # Development settings
    disable_auth: bool = Field(
        default=False, description="Disable authentication for development/testing"
    )
    otel_resource_attributes: str = Field(
        default="", description="OpenTelemetry resource attributes"
    )

    # Webhook settings
    webhook_base_url: str = Field(
        default="",
        description="Public HTTPS base URL for receiving webhook callbacks (e.g. https://example.com)",
    )

    @model_validator(mode="after")
    def refuse_the_summary_stub_beside_a_real_model(self) -> Self:
        """Refuse the daily-summary test stub on a backend configured for Gemini.

        ``enable_test_daily_summary_stub`` answers every daily summary with a
        fixed sentence and takes precedence over ``gemini_api_key``. Settings
        carry no notion of the environment they run in, so "outside test/CI"
        cannot be checked directly; but a configured Gemini key is the one
        signal that a backend is meant to call a real model — the e2e stack has
        none — so the two together can only be a misconfiguration, and it is
        refused at startup rather than served to a user as their summary.
        """
        if self.enable_test_daily_summary_stub and self.gemini_api_key:
            raise ValueError(
                "ENABLE_TEST_DAILY_SUMMARY_STUB cannot be combined with "
                "GEMINI_API_KEY: the stub would replace every real daily summary. "
                "Unset it outside test/CI."
            )
        return self

    @property
    def enabled_test_only_switches(self) -> list[str]:
        """The test-only switches that are on, by their environment names.

        Each exists for the e2e stack and changes what real users would see —
        a create endpoint for review items, a stubbed AI summary — so startup
        logs them loudly rather than leaving a stray one to be discovered.
        """
        switches = (
            ("ENABLE_TEST_REVIEW_ITEMS", self.enable_test_review_items),
            ("ENABLE_TEST_DAILY_SUMMARY_STUB", self.enable_test_daily_summary_stub),
            ("ENABLE_TEST_IMPORT_ISSUES", self.enable_test_import_issues),
            (
                "ENABLE_TEST_INTEGRATION_SEEDING",
                self.enable_test_integration_seeding,
            ),
        )
        return [name for name, enabled in switches if enabled]

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """Validate log level is supported."""
        valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        if v.upper() not in valid_levels:
            raise ValueError(f"Log level must be one of: {valid_levels}")
        return v.upper()

    @property
    def cors_allow_origins(self) -> list[str]:
        """Browser origins trusted for cross-origin requests.

        Combines the explicitly configured ``cors_origins`` with the app's own
        public origins derived from ``frontend_url`` and ``webhook_base_url``.

        The deployed frontend calls the MCP server and OAuth ``.well-known``
        discovery routes cross-origin because those endpoints sit outside the
        same-origin Next.js ``/api`` proxy. Deriving the origin here guarantees
        the site is always permitted even if ``CORS_ORIGINS`` wasn't updated to
        include it, so the MCP OAuth flow works behind the reverse proxy.
        """
        origins = (
            list(self.cors_origins)
            if isinstance(self.cors_origins, list)
            else [self.cors_origins]
        )
        for url in (self.frontend_url, self.webhook_base_url):
            origin = _origin_from_url(url)
            if origin and origin not in origins:
                origins.append(origin)
        return origins

    @field_validator("cors_origins")
    @classmethod
    def parse_cors_origins(cls, v: str | list[str]) -> list[str]:
        """Parse CORS origins from string or list."""
        if isinstance(v, str):
            # Handle comma-separated string
            origins = [origin.strip() for origin in v.split(",") if origin.strip()]
            return origins
        elif isinstance(v, list):
            # Handle list input
            return [str(origin).strip() for origin in v if str(origin).strip()]
        else:
            # Handle other types by converting to string first
            return [str(v).strip()] if str(v).strip() else []

    @field_validator("allowed_hosts")
    @classmethod
    def parse_allowed_hosts(cls, v: str | list[str]) -> list[str]:
        """Parse allowed hosts from string or list."""
        if isinstance(v, str):
            # Handle comma-separated string
            hosts = [host.strip() for host in v.split(",") if host.strip()]
            return hosts
        elif isinstance(v, list):
            # Handle list input
            return [str(host).strip() for host in v if str(host).strip()]
        else:
            # Handle other types by converting to string first
            return [str(v).strip()] if str(v).strip() else []


@lru_cache
def get_settings() -> Settings:
    """Get cached application settings."""
    return Settings()
