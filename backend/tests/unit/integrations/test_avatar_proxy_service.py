"""Unit tests for the AvatarProxyService.

Tests are structured around the refactored service that uses
``IntegrationLinkRepository`` for person-ID lookups and
``ImmichTokenService`` for credential resolution.
"""

from collections.abc import Callable
from functools import partial
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.core.integrations.immich.avatar_proxy_service import (
    AvatarNotFoundError,
    AvatarProxyService,
)
from tests.integration.contact_seeding import TEST_USER_ID


@pytest.fixture
def mock_ext_ref_repo() -> AsyncMock:
    """Provide a mock IntegrationLinkRepository."""
    return AsyncMock()


@pytest.fixture
def mock_token_service() -> AsyncMock:
    """Provide a mock ImmichTokenService."""
    return AsyncMock()


@pytest.fixture
def service(
    mock_ext_ref_repo: AsyncMock,
    mock_token_service: AsyncMock,
) -> AvatarProxyService:
    """Provide an AvatarProxyService instance with mocked dependencies."""
    return AvatarProxyService(
        ext_ref_repo=mock_ext_ref_repo,
        immich_token_service=mock_token_service,
    )


class TestGetImmichCredentials:
    """Tests for credential retrieval via ImmichTokenService."""

    async def test_returns_none_when_no_credentials(
        self,
        service: AvatarProxyService,
        mock_token_service: AsyncMock,
    ) -> None:
        """Should return (None, None) when credentials are not configured."""
        mock_token_service.get_credentials.side_effect = Exception("Not found")

        server_url, api_key = await service._get_immich_credentials("user1")

        assert server_url is None
        assert api_key is None

    async def test_returns_decrypted_credentials(
        self,
        service: AvatarProxyService,
        mock_token_service: AsyncMock,
    ) -> None:
        """Should return decrypted server URL and API key."""
        mock_token_service.get_credentials.return_value = (
            "https://immich.example.com",
            "test-api-key",
        )

        server_url, api_key = await service._get_immich_credentials("user1")

        assert server_url == "https://immich.example.com"
        assert api_key == "test-api-key"


class TestFetchThumbnail:
    """Tests for _fetch_thumbnail."""

    async def test_fetches_thumbnail_bytes_and_content_type(self) -> None:
        """Should return thumbnail bytes and content-type from Immich."""
        fake_image = b"\xff\xd8\xff\xe0fake-jpeg-data"

        with patch(
            "app.core.integrations.immich.avatar_proxy_service.httpx.AsyncClient"
        ) as mock_client_class:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.content = fake_image
            mock_response.headers = {"content-type": "image/webp"}
            mock_response.raise_for_status = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            image_bytes, content_type = await AvatarProxyService._fetch_thumbnail(
                "https://immich.example.com",
                "test-api-key",
                "person-uuid",
            )

            assert image_bytes == fake_image
            assert content_type == "image/webp"
            mock_client.get.assert_called_once()
            call_args = mock_client.get.call_args
            assert "people/person-uuid/thumbnail" in call_args[0][0]

    async def test_defaults_to_jpeg_content_type(self) -> None:
        """Should default to image/jpeg when Immich doesn't send content-type."""
        fake_image = b"\xff\xd8\xff\xe0fake-jpeg-data"

        with patch(
            "app.core.integrations.immich.avatar_proxy_service.httpx.AsyncClient"
        ) as mock_client_class:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.content = fake_image
            mock_response.headers = {}  # No content-type header
            mock_response.raise_for_status = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            _, content_type = await AvatarProxyService._fetch_thumbnail(
                "https://immich.example.com",
                "test-api-key",
                "person-uuid",
            )

            assert content_type == "image/jpeg"

    async def test_raises_on_http_error(self) -> None:
        """Should raise AvatarNotFoundError on HTTP errors."""
        with patch(
            "app.core.integrations.immich.avatar_proxy_service.httpx.AsyncClient"
        ) as mock_client_class:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 404
            mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
                "Not found",
                request=httpx.Request("GET", "http://test"),
                response=mock_response,
            )
            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            with pytest.raises(AvatarNotFoundError):
                await AvatarProxyService._fetch_thumbnail(
                    "https://immich.example.com",
                    "test-api-key",
                    "person-uuid",
                )

    async def test_rejects_non_http_url_scheme(self) -> None:
        """Should reject URLs with non-HTTP(S) schemes to prevent SSRF."""
        with pytest.raises(AvatarNotFoundError, match="Invalid.*scheme"):
            await AvatarProxyService._fetch_thumbnail(
                "file:///etc/passwd",
                "test-api-key",
                "person-uuid",
            )


class TestGetAvatarBytes:
    """Integration-style tests for get_avatar_bytes."""

    async def test_raises_when_no_immich_link(
        self,
        service: AvatarProxyService,
        mock_ext_ref_repo: AsyncMock,
    ) -> None:
        """Should raise AvatarNotFoundError when contact has no Immich link."""
        mock_ext_ref_repo.contact_external_ids.return_value = []

        with pytest.raises(AvatarNotFoundError, match="not linked"):
            await service.get_avatar_bytes(contact_id=42, user_id="user1")

    async def test_looks_up_the_person_as_the_acting_user(
        self,
        service: AvatarProxyService,
        mock_ext_ref_repo: AsyncMock,
    ) -> None:
        """Another user's link must not resolve: the thumbnail is fetched with
        the caller's own Immich key, whatever person the lookup returns."""
        mock_ext_ref_repo.contact_external_ids.return_value = []

        with pytest.raises(AvatarNotFoundError):
            await service.get_avatar_bytes(contact_id=42, user_id="user1")

        mock_ext_ref_repo.contact_external_ids.assert_awaited_once_with(
            42, "immich", user_id="user1"
        )

    async def test_raises_when_no_immich_credentials(
        self,
        service: AvatarProxyService,
        mock_ext_ref_repo: AsyncMock,
        mock_token_service: AsyncMock,
    ) -> None:
        """Should raise AvatarNotFoundError when user has no Immich creds."""
        mock_ext_ref_repo.contact_external_ids.return_value = ["person-uuid"]
        mock_token_service.get_credentials.side_effect = Exception("Not found")

        with pytest.raises(AvatarNotFoundError, match="not configured"):
            await service.get_avatar_bytes(contact_id=42, user_id="user1")

    async def test_returns_bytes_and_content_type(
        self,
        service: AvatarProxyService,
        mock_ext_ref_repo: AsyncMock,
        mock_token_service: AsyncMock,
    ) -> None:
        """Should return image bytes and content-type on success."""
        mock_ext_ref_repo.contact_external_ids.return_value = ["person-uuid"]
        mock_token_service.get_credentials.return_value = (
            "https://immich.example.com",
            "test-api-key",
        )

        fake_image = b"\xff\xd8\xff\xe0fake-jpeg-data"
        with patch(
            "app.core.integrations.immich.avatar_proxy_service.httpx.AsyncClient"
        ) as mock_client_class:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.content = fake_image
            mock_response.headers = {"content-type": "image/png"}
            mock_response.raise_for_status = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            image_bytes, content_type = await service.get_avatar_bytes(
                contact_id=42, user_id="user1"
            )

            assert image_bytes == fake_image
            assert content_type == "image/png"


class TestSeveralLinkedPeople:
    """A merge can leave a contact linked to several Immich people."""

    @staticmethod
    async def _fetch(
        service: AvatarProxyService,
        repo: AsyncMock,
        tokens: AsyncMock,
        respond: Callable[[httpx.Request], httpx.Response],
    ) -> tuple[bytes, str]:
        repo.contact_external_ids.return_value = ["own", "moved"]
        tokens.get_credentials.return_value = ("https://immich.example.com", "key")
        open_client = partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
        with patch(
            "app.core.integrations.immich.avatar_proxy_service.httpx.AsyncClient",
            side_effect=open_client,
        ):
            return await service.get_avatar_bytes(contact_id=42, user_id="user1")

    @pytest.mark.parametrize("gone", [400, 404])
    async def test_the_next_person_is_used_when_one_is_gone_from_immich(
        self,
        gone: int,
        service: AvatarProxyService,
        mock_ext_ref_repo: AsyncMock,
        mock_token_service: AsyncMock,
    ) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            if "/own/" in request.url.path:
                return httpx.Response(gone)
            return httpx.Response(200, content=b"moved-face")

        image, _ = await self._fetch(
            service, mock_ext_ref_repo, mock_token_service, respond
        )

        assert image == b"moved-face"

    @pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
    async def test_an_error_about_more_than_the_person_is_tried_once(
        self,
        status: int,
        service: AvatarProxyService,
        mock_ext_ref_repo: AsyncMock,
        mock_token_service: AsyncMock,
    ) -> None:
        attempts: list[str] = []

        def respond(request: httpx.Request) -> httpx.Response:
            attempts.append(request.url.path)
            return httpx.Response(status)

        with pytest.raises(AvatarNotFoundError, match=str(status)):
            await self._fetch(service, mock_ext_ref_repo, mock_token_service, respond)

        assert len(attempts) == 1

    async def test_an_unreachable_immich_is_tried_once(
        self,
        service: AvatarProxyService,
        mock_ext_ref_repo: AsyncMock,
        mock_token_service: AsyncMock,
    ) -> None:
        """Each try can wait 15 seconds, and the next person is no likelier."""
        attempts: list[str] = []

        def respond(request: httpx.Request) -> httpx.Response:
            attempts.append(request.url.path)
            raise httpx.ConnectError("down")

        with pytest.raises(AvatarNotFoundError, match="connect"):
            await self._fetch(service, mock_ext_ref_repo, mock_token_service, respond)

        assert len(attempts) == 1


class TestPhotoUrlInSchemas:
    """Tests for photo_url field in API schemas."""

    def test_contact_attributes_includes_photo_url(self) -> None:
        """ContactAttributes schema should accept photo_url field."""
        from app.api.contacts.schemas import ContactAttributes

        attrs = ContactAttributes(
            first_name="Test",
            photo_url="/api/contacts/1/avatar",
        )
        assert attrs.photo_url == "/api/contacts/1/avatar"

    def test_contact_attributes_photo_url_defaults_to_none(self) -> None:
        """photo_url should default to None when not provided."""
        from app.api.contacts.schemas import ContactAttributes

        attrs = ContactAttributes(first_name="Test")
        assert attrs.photo_url is None

    def test_contact_entity_includes_photo_url(self) -> None:
        """Contact entity should support photo_url field."""
        from core_shared.models.contacts.entities import Contact

        contact = Contact(
            user_id=TEST_USER_ID,
            first_name="Test",
            photo_url="/api/contacts/1/avatar",
        )
        assert contact.photo_url == "/api/contacts/1/avatar"

    def test_contact_entity_photo_url_defaults_to_none(self) -> None:
        """Contact entity photo_url should default to None."""
        from core_shared.models.contacts.entities import Contact

        contact = Contact(user_id=TEST_USER_ID, first_name="Test")
        assert contact.photo_url is None

    def test_mcp_contact_response_includes_photo_url(self) -> None:
        """MCP ContactResponse should include photo_url field."""
        from app.mcp.domains.contacts.schemas import ContactResponse

        response = ContactResponse(
            id="1",
            name="Test User",
            photo_url="/api/contacts/1/avatar",
            summary="Test summary",
        )
        assert response.photo_url == "/api/contacts/1/avatar"

    def test_mcp_contact_response_photo_url_defaults_to_none(self) -> None:
        """MCP ContactResponse photo_url should default to None."""
        from app.mcp.domains.contacts.schemas import ContactResponse

        response = ContactResponse(
            id="1",
            name="Test User",
            summary="Test summary",
        )
        assert response.photo_url is None
