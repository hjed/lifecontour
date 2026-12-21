"""The test-only Google connect the e2e stack uses in place of OAuth."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.infrastructure.config import Settings

pytestmark = pytest.mark.integration

_TEST_CONNECT = "/api/integrations/google/contacts/test-connect"
_ACCOUNT = "fake-google@example.com"
_KEY = Fernet.generate_key().decode()


@pytest.fixture
def seeding_settings(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Settings:
    monkeypatch.setattr(test_settings, "google_encryption_key", _KEY)
    monkeypatch.setattr(test_settings, "enable_test_integration_seeding", True)
    return test_settings


async def test_is_off_by_default_even_without_a_google_key(
    authenticated_client: AsyncClient,
    async_connection: AsyncConnection,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(test_settings, "google_encryption_key", "")
    monkeypatch.setattr(test_settings, "enable_test_integration_seeding", False)

    response = await authenticated_client.post(
        _TEST_CONNECT, json={"google_account_email": _ACCOUNT}
    )

    assert response.status_code == 404
    rows = await async_connection.execute(text("SELECT 1 FROM user_google_auth"))
    assert rows.fetchall() == []


async def test_connects_an_account_whose_token_never_needs_refreshing(
    authenticated_client: AsyncClient,
    async_connection: AsyncConnection,
    seeding_settings: Settings,
) -> None:
    response = await authenticated_client.post(
        _TEST_CONNECT, json={"google_account_email": _ACCOUNT}
    )

    assert response.status_code == 201
    row = (
        await async_connection.execute(
            text(
                "SELECT google_account_email, encrypted_access_token, expires_at,"
                " needs_reauth FROM user_google_auth"
            )
        )
    ).one()
    assert row.google_account_email == _ACCOUNT
    assert row.needs_reauth is False
    assert row.expires_at > datetime.now(UTC) + timedelta(days=365)
    assert Fernet(_KEY.encode()).decrypt(bytes(row.encrypted_access_token))


async def test_connecting_again_keeps_one_account(
    authenticated_client: AsyncClient,
    async_connection: AsyncConnection,
    seeding_settings: Settings,
) -> None:
    for _ in range(2):
        response = await authenticated_client.post(
            _TEST_CONNECT, json={"google_account_email": _ACCOUNT}
        )
        assert response.status_code == 201

    count = await async_connection.execute(
        text("SELECT count(*) FROM user_google_auth")
    )
    assert count.scalar_one() == 1
