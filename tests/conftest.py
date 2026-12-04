"""Shared deterministic environment for the isolated test suite."""

import os

TEST_INTERNAL_SERVICE_SECRET = "test-internal-service-secret-key-at-least-32-chars"

os.environ["ENVIRONMENT"] = "test"
os.environ["INTERNAL_SERVICE_SECRET"] = TEST_INTERNAL_SERVICE_SECRET
os.environ["INTERNAL_SERVICE_AUTH_BYPASS"] = "false"
# Test-only: exercise the gateway trust path. Requests still need the internal key.
os.environ["TRUST_FORWARDED_IDENTITY"] = "true"
# Test-only: keep the deterministic rate-limiter reset hook reachable.
os.environ["ENABLE_TEST_ENDPOINTS"] = "true"
