#!/bin/sh
set -eu

# Docker Compose file-backed secrets preserve host permissions. Read the
# root-only source once, stage it in container tmpfs for the app user, then
# drop privileges before starting the Gateway process.
install -o forum -g forum -m 0400 \
  /run/secrets/jwt_private_key \
  /run/gateway/jwt_private_key

export JWT_PRIVATE_KEY_FILE=/run/gateway/jwt_private_key
exec setpriv --reuid=forum --regid=forum --init-groups "$@"
