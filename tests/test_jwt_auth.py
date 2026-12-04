"""Unit tests for JWT signing, verification, and configuration safety."""

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from src.common.config import BaseServiceSettings
from src.common.jwt_auth import (
    AccessTokenClaims,
    JWTConfig,
    JWTConfigurationError,
    TokenExpiredError,
    TokenInvalidError,
    build_jwt_config,
    generate_ed25519_keypair,
    generate_rsa_keypair,
    sign_access_token,
    sign_internal_token,
    verify_access_token,
    verify_internal_token,
)

ISSUER = "forumplatform-test"
AUDIENCE = "forum-api"
KEY_ID = "test-key-1"


@pytest.fixture(scope="module")
def ed25519_keys() -> tuple[str, str]:
    return generate_ed25519_keypair()


@pytest.fixture()
def config(ed25519_keys: tuple[str, str]) -> JWTConfig:
    private_key, public_key = ed25519_keys
    return JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id=KEY_ID,
        private_key=private_key,
        public_key=public_key,
    )


@pytest.fixture()
def user_id() -> uuid.UUID:
    return uuid.uuid4()


def make_access(config: JWTConfig, user_id: uuid.UUID, now: datetime | None = None) -> str:
    return sign_access_token(
        user_id=user_id,
        username="alice",
        role="member",
        session_id="session-123",
        config=config,
        now=now,
    )


def test_access_token_round_trip(config: JWTConfig, user_id: uuid.UUID):
    token = make_access(config, user_id)
    claims = verify_access_token(token, config)

    assert isinstance(claims, AccessTokenClaims)
    assert claims.user_id == user_id
    assert claims.username == "alice"
    assert claims.role == "member"
    assert claims.session_id == "session-123"
    assert claims.expires_at - claims.issued_at == config.access_ttl_seconds


def test_internal_token_round_trip(config: JWTConfig, user_id: uuid.UUID):
    token = sign_internal_token(
        user_id=user_id,
        username="alice",
        role="member",
        session_id="session-123",
        audience="content-service",
        config=config,
    )
    claims = verify_internal_token(token, config, expected_audience="content-service")

    assert claims.user_id == user_id
    assert claims.audience == "content-service"
    assert claims.expires_at - claims.issued_at == config.internal_ttl_seconds


def test_internal_token_rejects_wrong_audience(config: JWTConfig, user_id: uuid.UUID):
    token = sign_internal_token(
        user_id=user_id,
        username="alice",
        role="member",
        session_id="session-123",
        audience="content-service",
        config=config,
    )
    with pytest.raises(TokenInvalidError):
        verify_internal_token(token, config, expected_audience="search-service")


def test_internal_token_rejected_by_access_verifier(config: JWTConfig, user_id: uuid.UUID):
    token = sign_internal_token(
        user_id=user_id,
        username="alice",
        role="member",
        session_id="session-123",
        audience=AUDIENCE,
        config=config,
    )
    with pytest.raises(TokenInvalidError):
        verify_access_token(token, config)


def test_expired_token_is_rejected(config: JWTConfig, user_id: uuid.UUID):
    past = datetime.now(UTC) - timedelta(
        seconds=config.access_ttl_seconds + config.leeway_seconds + 30
    )
    token = make_access(config, user_id, now=past)
    with pytest.raises(TokenExpiredError):
        verify_access_token(token, config)


def test_token_not_yet_valid_is_rejected(config: JWTConfig, user_id: uuid.UUID):
    future = datetime.now(UTC) + timedelta(seconds=config.leeway_seconds + 60)
    token = make_access(config, user_id, now=future)
    with pytest.raises(TokenInvalidError):
        verify_access_token(token, config)


def test_wrong_issuer_is_rejected(ed25519_keys: tuple[str, str], user_id: uuid.UUID):
    private_key, public_key = ed25519_keys
    signer = JWTConfig(
        algorithm="EdDSA",
        issuer="attacker-issuer",
        audience=AUDIENCE,
        key_id=KEY_ID,
        private_key=private_key,
        public_key=public_key,
    )
    verifier = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id=KEY_ID,
        private_key=private_key,
        public_key=public_key,
    )
    with pytest.raises(TokenInvalidError):
        verify_access_token(make_access(signer, user_id), verifier)


def test_wrong_audience_is_rejected(ed25519_keys: tuple[str, str], user_id: uuid.UUID):
    private_key, public_key = ed25519_keys
    signer = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience="other-api",
        key_id=KEY_ID,
        private_key=private_key,
        public_key=public_key,
    )
    verifier = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id=KEY_ID,
        private_key=private_key,
        public_key=public_key,
    )
    with pytest.raises(TokenInvalidError):
        verify_access_token(make_access(signer, user_id), verifier)


def test_wrong_signature_is_rejected(config: JWTConfig, user_id: uuid.UUID):
    other_private, other_public = generate_ed25519_keypair()
    attacker = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id=KEY_ID,
        private_key=other_private,
        public_key=other_public,
    )
    token = make_access(attacker, user_id)
    with pytest.raises(TokenInvalidError):
        verify_access_token(token, config)


def test_alg_none_is_rejected(config: JWTConfig):
    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    header = b64(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    payload = b64(json.dumps({"sub": str(uuid.uuid4()), "type": "access"}).encode())
    token = f"{header}.{payload}."

    with pytest.raises(TokenInvalidError):
        verify_access_token(token, config)


def test_malformed_tokens_are_rejected(config: JWTConfig):
    for token in ("", "not-a-jwt", "a.b", "a.b.c.d", "...."):
        with pytest.raises(TokenInvalidError):
            verify_access_token(token, config)


def test_missing_required_claim_is_rejected(config: JWTConfig):
    claims = {
        "sub": str(uuid.uuid4()),
        "username": "alice",
        "role": "member",
        "sid": "session-123",
        "type": "access",
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": int(datetime.now(UTC).timestamp()),
        "nbf": int(datetime.now(UTC).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(claims, config.private_key, algorithm="EdDSA", headers={"kid": KEY_ID})
    with pytest.raises(TokenInvalidError):
        verify_access_token(token, config)


def test_unknown_key_id_is_rejected(ed25519_keys: tuple[str, str], user_id: uuid.UUID):
    private_key, public_key = ed25519_keys
    signer = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id="unknown-key",
        private_key=private_key,
        public_key=public_key,
    )
    verifier = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id=KEY_ID,
        private_key=private_key,
        public_key=public_key,
    )
    with pytest.raises(TokenInvalidError):
        verify_access_token(make_access(signer, user_id), verifier)


def test_key_rotation_accepts_previous_public_key(user_id: uuid.UUID):
    old_private, old_public = generate_ed25519_keypair()
    new_private, new_public = generate_ed25519_keypair()
    old_config = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id="old-key",
        private_key=old_private,
        public_key=old_public,
    )
    rotated_config = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id="new-key",
        private_key=new_private,
        public_key=new_public,
        verification_keys={"old-key": old_public},
    )

    claims = verify_access_token(make_access(old_config, user_id), rotated_config)
    assert claims.user_id == user_id

    # Once the old key is removed from the keyring, old tokens fail.
    without_old = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id="new-key",
        private_key=new_private,
        public_key=new_public,
    )
    with pytest.raises(TokenInvalidError):
        verify_access_token(make_access(old_config, user_id), without_old)


def test_rs256_round_trip(user_id: uuid.UUID):
    private_key, public_key = generate_rsa_keypair(bits=2048)
    config = JWTConfig(
        algorithm="RS256",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id="rsa-key",
        private_key=private_key,
        public_key=public_key,
    )
    claims = verify_access_token(make_access(config, user_id), config)
    assert claims.user_id == user_id


def test_hs256_is_rejected_by_validation():
    config = JWTConfig(
        algorithm="HS256",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id=KEY_ID,
        private_key="shared-secret",
        public_key="shared-secret",
    )
    with pytest.raises(JWTConfigurationError):
        config.validate("development")


def test_signing_requires_private_key(ed25519_keys: tuple[str, str], user_id: uuid.UUID):
    _, public_key = ed25519_keys
    config = JWTConfig(
        algorithm="EdDSA",
        issuer=ISSUER,
        audience=AUDIENCE,
        key_id=KEY_ID,
        public_key=public_key,
    )
    with pytest.raises(JWTConfigurationError):
        make_access(config, user_id)


def test_build_jwt_config_reads_service_settings():
    settings = BaseServiceSettings(
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        internal_service_secret="unit-test-internal-secret-at-least-32-chars",
        jwt_private_key="private",
        jwt_public_key="public",
        jwt_key_id="cfg-key",
        _env_file=None,
    )
    config = build_jwt_config(settings)
    assert config.key_id == "cfg-key"
    assert config.access_ttl_seconds == 600


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_build_jwt_config_fails_without_keys(environment: str):
    settings = BaseServiceSettings(
        environment=environment,
        database_url=(
            "postgresql+asyncpg://strong_user:strong_password_12345@localhost:5432/forum_test"
        ),
        internal_service_secret="a-secure-internal-secret-value-that-is-at-least-32-chars",
        jwt_private_key="",
        jwt_public_key="",
        _env_file=None,
    )
    with pytest.raises(JWTConfigurationError, match="JWT_PRIVATE_KEY"):
        build_jwt_config(settings)


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_build_jwt_config_rejects_example_keys(environment: str):
    settings = BaseServiceSettings(
        environment=environment,
        database_url=(
            "postgresql+asyncpg://strong_user:strong_password_12345@localhost:5432/forum_test"
        ),
        internal_service_secret="a-secure-internal-secret-value-that-is-at-least-32-chars",
        jwt_private_key="replace-with-a-real-private-key",
        jwt_public_key="replace-with-a-real-public-key",
        _env_file=None,
    )
    with pytest.raises(JWTConfigurationError, match="must not use"):
        build_jwt_config(settings)
