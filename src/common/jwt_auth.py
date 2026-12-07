"""JWT signing and verification primitives.

The platform uses two token kinds:

* **access token** — short-lived (default 10 minutes), sent by the browser to
  the API Gateway and carrying the public session/user context.
* **internal token** — very short-lived (default 60 seconds), minted by the
  API Gateway after it has verified an access token, and scoped to a single
  downstream service through ``aud``.

Only asymmetric algorithms are accepted.  ``HS256`` is deliberately rejected
because it would require sharing one signing secret across every service.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, cast

import jwt
from jwt.exceptions import (
    DecodeError,
    ExpiredSignatureError,
    InvalidAudienceError,
    InvalidIssuerError,
    InvalidTokenError,
)

ALLOWED_ALGORITHMS = frozenset({"EdDSA", "RS256"})
ACCESS_TOKEN_TYPE = "access"
INTERNAL_TOKEN_TYPE = "internal"

# Claims every token must carry. Missing claims are treated as invalid.
REQUIRED_CLAIMS = ("exp", "iat", "nbf", "iss", "aud", "sub", "jti", "type")

_INSECURE_KEY_MARKERS = (
    "replace-with",
    "default-dev",
    "changeme",
    "example-key",
)


class JWTConfigurationError(RuntimeError):
    """Raised when JWT settings are missing or unsafe for the environment."""


class JWTError(Exception):
    """Base class for token verification failures."""

    code = "TOKEN_INVALID"


class TokenExpiredError(JWTError):
    """The token is well-formed but outside its validity window."""

    code = "TOKEN_EXPIRED"


class TokenInvalidError(JWTError):
    """The token failed signature, claim, algorithm, or shape validation."""

    code = "TOKEN_INVALID"


class TokenRevokedError(JWTError):
    """The token was explicitly revoked (session denylist)."""

    code = "TOKEN_REVOKED"


@dataclass(frozen=True)
class JWTConfig:
    """Configuration needed to sign and verify platform tokens."""

    algorithm: str
    issuer: str
    audience: str
    key_id: str
    private_key: str = ""
    public_key: str = ""
    access_ttl_seconds: int = 600
    internal_ttl_seconds: int = 60
    leeway_seconds: int = 30
    # Additional public keys kept during key rotation, keyed by ``kid``.
    verification_keys: Mapping[str, str] = field(default_factory=dict)

    def validate(self, environment: str, *, require_private_key: bool = True) -> None:
        """Fail fast on unsafe or incomplete configuration.

        Verification-only services (for example Content or Search) only need the
        public key.  ``require_private_key`` is set by the two token issuers:
        the User Service (access tokens) and the Gateway (internal tokens).
        """
        if self.algorithm not in ALLOWED_ALGORITHMS:
            raise JWTConfigurationError(
                f"JWT_ALGORITHM must be one of {sorted(ALLOWED_ALGORITHMS)}; "
                f"received {self.algorithm!r}."
            )
        if not self.issuer.strip():
            raise JWTConfigurationError("JWT_ISSUER must not be empty.")
        if not self.audience.strip():
            raise JWTConfigurationError("JWT_AUDIENCE must not be empty.")
        if not self.key_id.strip():
            raise JWTConfigurationError("JWT_KEY_ID must not be empty.")
        if not 30 <= self.access_ttl_seconds <= 3600:
            raise JWTConfigurationError("JWT_ACCESS_TTL_SECONDS must be between 30 and 3600.")
        if not 5 <= self.internal_ttl_seconds <= 600:
            raise JWTConfigurationError("JWT_INTERNAL_TTL_SECONDS must be between 5 and 600.")
        if not 0 <= self.leeway_seconds <= 300:
            raise JWTConfigurationError("JWT_LEEWAY_SECONDS must be between 0 and 300.")

        if environment in ("staging", "production"):
            required_keys = [("JWT_PUBLIC_KEY", self.public_key)]
            if require_private_key:
                required_keys.insert(0, ("JWT_PRIVATE_KEY", self.private_key))
            for name, value in required_keys:
                if not value.strip():
                    raise JWTConfigurationError(
                        f"{environment.capitalize()} requires {name} to be configured."
                    )
                if any(marker in value for marker in _INSECURE_KEY_MARKERS):
                    raise JWTConfigurationError(
                        f"{name} must not use a development/example key in {environment}."
                    )
        if require_private_key and not self.private_key.strip():
            raise JWTConfigurationError(
                "A JWT private key is required to issue tokens; configure "
                "JWT_PRIVATE_KEY or JWT_PRIVATE_KEY_FILE."
            )

    def verification_key_for(self, token_key_id: str) -> str:
        """Return the public key matching a token ``kid``."""
        if token_key_id == self.key_id and self.public_key:
            return self.public_key
        rotated = self.verification_keys.get(token_key_id)
        if rotated:
            return rotated
        raise TokenInvalidError("Unknown JWT key id.")


class _JWTSettings(Protocol):
    jwt_algorithm: str
    jwt_issuer: str
    jwt_audience: str
    jwt_access_ttl_seconds: int
    jwt_internal_ttl_seconds: int
    jwt_leeway_seconds: int
    jwt_private_key: str
    jwt_public_key: str
    jwt_private_key_file: str
    jwt_public_key_file: str
    jwt_key_id: str
    environment: str


@dataclass(frozen=True)
class AccessTokenClaims:
    """Verified access-token payload."""

    user_id: uuid.UUID
    username: str
    role: str
    session_id: str
    issued_at: int
    expires_at: int
    token_id: str


@dataclass(frozen=True)
class InternalTokenClaims:
    """Verified internal-token payload."""

    user_id: uuid.UUID
    username: str
    role: str
    session_id: str
    audience: str
    issued_at: int
    expires_at: int
    token_id: str


_EPHEMERAL_KEYS: tuple[str, str] | None = None


def _ephemeral_ed25519_keys() -> tuple[str, str]:
    """Return a process-local keypair for development/test only.

    This keeps local runs and unit tests working without provisioning keys.
    Staging/production never reach this path because validation rejects empty
    keys for those environments.  All services in one process share the pair.
    """
    global _EPHEMERAL_KEYS
    if _EPHEMERAL_KEYS is None:
        _EPHEMERAL_KEYS = generate_ed25519_keypair()
    return _EPHEMERAL_KEYS


def _read_key_file(path: str) -> str:
    """Read a PEM key from disk, raising a configuration error on failure."""
    if not path.strip():
        return ""
    try:
        return Path(path).read_text(encoding="ascii")
    except OSError as exc:
        raise JWTConfigurationError(f"Unable to read JWT key file {path!r}: {exc}") from exc


def build_jwt_config(settings: _JWTSettings, *, require_private_key: bool = True) -> JWTConfig:
    """Build and validate a :class:`JWTConfig` from service settings.

    The default requires a private key because the two token issuers (User
    Service and Gateway) are the common case.  Verification-only services pass
    ``require_private_key=False`` and need only the public key.
    """
    private_key = settings.jwt_private_key or _read_key_file(settings.jwt_private_key_file)
    public_key = settings.jwt_public_key or _read_key_file(settings.jwt_public_key_file)
    if settings.environment in ("development", "test") and not private_key and not public_key:
        private_key, public_key = _ephemeral_ed25519_keys()

    config = JWTConfig(
        algorithm=settings.jwt_algorithm,
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        key_id=settings.jwt_key_id,
        private_key=private_key,
        public_key=public_key,
        access_ttl_seconds=settings.jwt_access_ttl_seconds,
        internal_ttl_seconds=settings.jwt_internal_ttl_seconds,
        leeway_seconds=settings.jwt_leeway_seconds,
    )
    config.validate(settings.environment, require_private_key=require_private_key)
    return config


def _now(now: datetime | None) -> datetime:
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.astimezone(UTC)


def _encode(claims: dict[str, Any], config: JWTConfig) -> str:
    if not config.private_key.strip():
        raise JWTConfigurationError("A JWT private key is required to sign tokens.")
    try:
        return jwt.encode(
            claims,
            config.private_key,
            algorithm=config.algorithm,
            headers={"kid": config.key_id, "typ": "JWT"},
        )
    except (ValueError, TypeError) as exc:  # pragma: no cover - configuration error
        raise JWTConfigurationError(f"Unable to sign JWT: {exc}") from exc


def _base_claims(
    *,
    token_type: str,
    user_id: uuid.UUID,
    username: str,
    role: str,
    session_id: str,
    audience: str,
    issuer: str,
    ttl_seconds: int,
    now: datetime | None,
) -> dict[str, Any]:
    issued = _now(now)
    expires = issued + timedelta(seconds=ttl_seconds)
    return {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "sid": session_id,
        "type": token_type,
        "iss": issuer,
        "aud": audience,
        "iat": int(issued.timestamp()),
        "nbf": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": str(uuid.uuid4()),
    }


def sign_access_token(
    *,
    user_id: uuid.UUID,
    username: str,
    role: str,
    session_id: str,
    config: JWTConfig,
    now: datetime | None = None,
) -> str:
    """Sign a short-lived browser access token."""
    claims = _base_claims(
        token_type=ACCESS_TOKEN_TYPE,
        user_id=user_id,
        username=username,
        role=role,
        session_id=session_id,
        audience=config.audience,
        issuer=config.issuer,
        ttl_seconds=config.access_ttl_seconds,
        now=now,
    )
    return _encode(claims, config)


def sign_internal_token(
    *,
    user_id: uuid.UUID,
    username: str,
    role: str,
    session_id: str,
    audience: str,
    config: JWTConfig,
    now: datetime | None = None,
) -> str:
    """Sign a very short-lived Gateway-to-service token."""
    claims = _base_claims(
        token_type=INTERNAL_TOKEN_TYPE,
        user_id=user_id,
        username=username,
        role=role,
        session_id=session_id,
        audience=audience,
        issuer=config.issuer,
        ttl_seconds=config.internal_ttl_seconds,
        now=now,
    )
    return _encode(claims, config)


def _decode(
    token: str,
    *,
    config: JWTConfig,
    expected_audience: str,
    expected_type: str,
) -> dict[str, Any]:
    if not token or token.count(".") != 2:
        raise TokenInvalidError("Malformed JWT.")

    try:
        header = jwt.get_unverified_header(token)
    except (DecodeError, InvalidTokenError) as exc:
        raise TokenInvalidError("Malformed JWT header.") from exc

    if header.get("alg") not in ALLOWED_ALGORITHMS:
        raise TokenInvalidError("Unsupported JWT algorithm.")
    if header.get("alg") != config.algorithm:
        raise TokenInvalidError("JWT algorithm does not match configuration.")

    token_key_id = header.get("kid")
    if not isinstance(token_key_id, str) or not token_key_id:
        raise TokenInvalidError("JWT is missing a key id.")
    public_key = config.verification_key_for(token_key_id)

    try:
        claims = jwt.decode(
            token,
            public_key,
            algorithms=[config.algorithm],
            audience=expected_audience,
            issuer=config.issuer,
            leeway=config.leeway_seconds,
            options={"require": list(REQUIRED_CLAIMS)},
        )
    except ExpiredSignatureError as exc:
        raise TokenExpiredError("JWT has expired.") from exc
    except (InvalidAudienceError, InvalidIssuerError) as exc:
        raise TokenInvalidError("JWT audience or issuer is invalid.") from exc
    except (DecodeError, InvalidTokenError) as exc:
        raise TokenInvalidError("JWT signature or claims are invalid.") from exc

    if claims.get("type") != expected_type:
        raise TokenInvalidError("Unexpected JWT type.")
    return cast(dict[str, Any], claims)


def _uuid_subject(claims: Mapping[str, Any]) -> uuid.UUID:
    try:
        return uuid.UUID(str(claims["sub"]))
    except (KeyError, ValueError) as exc:
        raise TokenInvalidError("JWT subject is invalid.") from exc


def _claims_string(claims: Mapping[str, Any], key: str) -> str:
    value = claims.get(key)
    if not isinstance(value, str) or not value:
        raise TokenInvalidError(f"JWT claim {key!r} is invalid.")
    return value


def verify_access_token(token: str, config: JWTConfig) -> AccessTokenClaims:
    """Verify a browser access token and return its claims."""
    claims = _decode(
        token,
        config=config,
        expected_audience=config.audience,
        expected_type=ACCESS_TOKEN_TYPE,
    )
    return AccessTokenClaims(
        user_id=_uuid_subject(claims),
        username=_claims_string(claims, "username"),
        role=_claims_string(claims, "role"),
        session_id=_claims_string(claims, "sid"),
        issued_at=int(claims["iat"]),
        expires_at=int(claims["exp"]),
        token_id=_claims_string(claims, "jti"),
    )


def verify_internal_token(
    token: str,
    config: JWTConfig,
    *,
    expected_audience: str,
) -> InternalTokenClaims:
    """Verify a Gateway-issued internal token for one service audience."""
    if not expected_audience.strip():
        raise JWTConfigurationError("An expected internal-token audience is required.")
    claims = _decode(
        token,
        config=config,
        expected_audience=expected_audience,
        expected_type=INTERNAL_TOKEN_TYPE,
    )
    return InternalTokenClaims(
        user_id=_uuid_subject(claims),
        username=_claims_string(claims, "username"),
        role=_claims_string(claims, "role"),
        session_id=_claims_string(claims, "sid"),
        audience=expected_audience,
        issued_at=int(claims["iat"]),
        expires_at=int(claims["exp"]),
        token_id=_claims_string(claims, "jti"),
    )


def generate_ed25519_keypair() -> tuple[str, str]:
    """Return ``(private_pem, public_pem)`` for an Ed25519 (EdDSA) key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    return private_pem, public_pem


def generate_rsa_keypair(*, bits: int = 2048) -> tuple[str, str]:
    """Return ``(private_pem, public_pem)`` for an RS256 fallback key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    return private_pem, public_pem
