"""Test-only Google connect for the E2E stack.

The E2E stack has no Google OAuth to complete, and its Google worker calls a
fake People API that accepts any bearer token. This stores tokens for an
account as the OAuth callback would, with an expiry far enough ahead that the
worker never tries to refresh them against Google.
"""

from __future__ import annotations

from datetime import timedelta

from dishka import AsyncContainer
from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.infrastructure.auth.google_token_service import GoogleTokenService
from app.infrastructure.auth.models import SessionUser
from app.infrastructure.auth.oauth_service import GOOGLE_SCOPE
from app.infrastructure.config import Settings
from app.infrastructure.di.auth import AdminAccess

router = APIRouter(prefix="/integrations/google/contacts", tags=["integrations"])

_TOKEN_LIFETIME = timedelta(days=3650)


class GoogleTestConnectRequest(BaseModel):
    google_account_email: str


@router.post("/test-connect", status_code=status.HTTP_201_CREATED)
@inject
async def test_connect_google(
    request: GoogleTestConnectRequest,
    container: FromDishka[AsyncContainer],
    user: FromDishka[SessionUser],
    settings: FromDishka[Settings],
    _admin: FromDishka[AdminAccess],
) -> dict[str, str]:
    """Connect a Google account without OAuth (test-only endpoint).

    Gated behind ``ENABLE_TEST_INTEGRATION_SEEDING``. The token service is
    resolved only past the gate: building it needs a Google encryption key,
    which a deployment without Google has not configured.
    """
    if not settings.enable_test_integration_seeding:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    token_service = await container.get(GoogleTokenService)
    await token_service.store_tokens(
        user_id=user.id,
        google_email=request.google_account_email,
        access_token="e2e-fake-access-token",  # noqa: S106
        refresh_token="e2e-fake-refresh-token",  # noqa: S106
        expires_in=int(_TOKEN_LIFETIME.total_seconds()),
        granted_scopes=GOOGLE_SCOPE,
    )
    return {"google_account_email": request.google_account_email}
