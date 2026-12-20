"""The People API endpoint override sends real HTTP to the given server."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import AsyncMock

import pytest

from google_client import GoogleAPIClient


class _RecordingHandler(BaseHTTPRequestHandler):
    requests: list[tuple[str, str | None]] = []

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's hook name
        _RecordingHandler.requests.append(
            (self.path, self.headers.get("Authorization"))
        )
        body = json.dumps({"connections": [], "nextSyncToken": "1"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture
def people_server() -> Iterator[str]:
    _RecordingHandler.requests = []
    server = HTTPServer(("127.0.0.1", 0), _RecordingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def _client(people_api_endpoint: str | None) -> GoogleAPIClient:
    auth_service = AsyncMock()
    auth_service.get_access_token.return_value = "fake-access-token"
    return GoogleAPIClient(
        auth_service=auth_service,
        google_account_email="person@example.com",
        google_client_id="client-id",
        google_client_secret="client-secret",  # noqa: S106
        user_id=1,
        people_api_endpoint=people_api_endpoint,
    )


@pytest.mark.asyncio
async def test_people_calls_go_to_the_override_endpoint(people_server: str) -> None:
    result = await _client(people_server).list_connections()

    assert result == {"connections": [], "nextSyncToken": "1"}
    [(path, authorization)] = _RecordingHandler.requests
    assert path.startswith("/v1/people/me/connections?")
    assert authorization == "Bearer fake-access-token"


@pytest.mark.asyncio
async def test_calendar_service_ignores_the_people_override(people_server: str) -> None:
    calendar = await _client(people_server)._get_calendar_service()

    assert calendar._baseUrl.startswith("https://www.googleapis.com/")


@pytest.mark.asyncio
async def test_people_service_defaults_to_google() -> None:
    people = await _client(None)._get_people_service()

    assert people._baseUrl == "https://people.googleapis.com/"
