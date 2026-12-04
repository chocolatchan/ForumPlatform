"""Shared request headers for tests that exercise trusted forwarded identity."""

import os

INTERNAL_SERVICE_KEY_HEADER = "X-Internal-Service-Key"


def internal_service_key_headers() -> dict[str, str]:
    """Return the internal credential required when forwarded identity is trusted."""
    return {INTERNAL_SERVICE_KEY_HEADER: os.environ["INTERNAL_SERVICE_SECRET"]}
