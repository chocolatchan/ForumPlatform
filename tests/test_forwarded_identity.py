"""Security tests for trusted forwarded identity and proxy-aware client IPs."""

import uuid
from dataclasses import dataclass

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from src.common.config import BaseServiceSettings
from src.common.forwarded_identity import resolve_forwarded_identity
from src.common.rate_limit import get_client_ip

SECRET = "unit-test-internal-secret-at-least-32-chars"


@dataclass
class IdentitySettings:
    trust_forwarded_identity: bool = False
    internal_service_secret: str = SECRET
    internal_service_auth_bypass: bool = False


def make_request(headers: dict[str, str], client: tuple[str, int] = ("10.0.0.5", 50000)) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": b"",
            "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
            "client": client,
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )


def identity_headers(**overrides: str) -> dict[str, str]:
    headers = {
        "X-Forwarded-User-ID": str(uuid.uuid4()),
        "X-Forwarded-Role": "admin",
        "X-Forwarded-Username": "forwarded-admin",
        "X-Internal-Service-Key": SECRET,
    }
    headers.update(overrides)
    return headers


def test_forwarded_identity_is_ignored_by_default():
    request = make_request(identity_headers())
    assert resolve_forwarded_identity(request, IdentitySettings()) is None


def test_forwarded_identity_requires_internal_key_when_trusted():
    request = make_request(identity_headers(**{"X-Internal-Service-Key": "wrong"}))
    with pytest.raises(HTTPException) as exc:
        resolve_forwarded_identity(request, IdentitySettings(trust_forwarded_identity=True))
    assert exc.value.status_code == 401


def test_forwarded_identity_accepts_valid_internal_key():
    user_id = uuid.uuid4()
    request = make_request(identity_headers(**{"X-Forwarded-User-ID": str(user_id)}))
    identity = resolve_forwarded_identity(request, IdentitySettings(trust_forwarded_identity=True))
    assert identity is not None
    assert identity.user_id == user_id
    assert identity.role == "admin"
    assert identity.username == "forwarded-admin"


def test_forwarded_identity_rejects_incomplete_headers():
    request = make_request({"X-Forwarded-Role": "admin", "X-Internal-Service-Key": SECRET})
    with pytest.raises(HTTPException) as exc:
        resolve_forwarded_identity(request, IdentitySettings(trust_forwarded_identity=True))
    assert exc.value.status_code == 401


def test_forwarded_identity_rejects_malformed_uuid():
    request = make_request(identity_headers(**{"X-Forwarded-User-ID": "not-a-uuid"}))
    with pytest.raises(HTTPException) as exc:
        resolve_forwarded_identity(request, IdentitySettings(trust_forwarded_identity=True))
    assert exc.value.status_code == 401


def test_forwarded_identity_absent_headers_return_none():
    request = make_request({})
    assert (
        resolve_forwarded_identity(request, IdentitySettings(trust_forwarded_identity=True)) is None
    )


def test_forwarded_identity_setting_defaults_to_false():
    assert BaseServiceSettings.model_fields["trust_forwarded_identity"].default is False


@pytest.mark.asyncio
async def test_content_service_rejects_unkeyed_forwarded_admin_identity():
    """A direct service call cannot become admin by sending gateway headers alone."""
    from httpx import ASGITransport, AsyncClient

    from src.services.content.app import app as content_app

    transport = ASGITransport(app=content_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/admin/categories",
            headers={
                "X-Forwarded-User-ID": str(uuid.uuid4()),
                "X-Forwarded-Role": "admin",
                "X-Forwarded-Username": "spoofed-admin",
            },
            json={"name": "Spoofed", "slug": "spoofed", "description": "Spoofed category"},
        )
    assert response.status_code == 401


def test_client_ip_uses_xff_from_cidr_trusted_proxy():
    request = make_request({"X-Forwarded-For": "203.0.113.9"}, client=("10.1.2.3", 50000))
    assert get_client_ip(request, ["10.0.0.0/8"]) == "203.0.113.9"


def test_client_ip_ignores_xff_from_untrusted_peer():
    request = make_request({"X-Forwarded-For": "203.0.113.9"}, client=("192.168.1.20", 50000))
    assert get_client_ip(request, ["10.0.0.0/8"]) == "192.168.1.20"


def test_client_ip_ignores_malformed_trusted_proxy_entry():
    request = make_request({"X-Forwarded-For": "203.0.113.9"}, client=("10.1.2.3", 50000))
    assert get_client_ip(request, ["not-a-cidr"]) == "10.1.2.3"
