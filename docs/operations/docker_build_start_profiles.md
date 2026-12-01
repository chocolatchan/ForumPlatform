# ForumPlatform Docker Build and Start Guide

This guide covers the repository's current Docker Compose workflow.

The checked-in `docker-compose.yml` is the development/test/staging Mailpit
stack. It is not a complete production deployment definition. Production must
use a separate Compose or orchestration configuration that supplies external
SMTP settings and production secrets.

## Prerequisites

- Docker Engine and Docker Compose v2
- A shell with `openssl`
- A local copy of this repository
- Do not use `docker compose down -v` unless you intentionally want to delete
  named data volumes.

## Development profile

The development stack uses Mailpit and the development SMTP egress guard.
Application email is delivered to Mailpit, not to external recipients.

### Configure

From the repository root:

```bash
cp .env.example .env
```

Set a local internal service secret. Do not commit `.env`:

```bash
export INTERNAL_SERVICE_SECRET="$(openssl rand -hex 32)"
```

Alternatively, put the value in `.env` and do not export it in the shell.

The development defaults are:

```text
ENVIRONMENT=development
EMAIL_DELIVERY_BACKEND=smtp
DEV_SMTP_HOST=mailpit
DEV_SMTP_PORT=1025
DEV_SMTP_USE_TLS=false
DEV_SMTP_STARTTLS=false
```

Do not set production `SMTP_*` credentials in the development Compose stack.

### Build and start

```bash
docker compose build
docker compose up -d
```

To force containers to use newly built images while preserving volumes:

```bash
docker compose up -d --force-recreate
```

This does not remove named volumes. Do not add `--volumes`.

### Verify

```bash
docker compose ps
curl http://127.0.0.1:8000/health/live
curl http://127.0.0.1:8001/health/live
curl http://127.0.0.1:8005/health/live
curl 'http://127.0.0.1:8025/api/v1/messages?limit=20'
```

Mailpit UI: `http://127.0.0.1:8025`

In development/test, User and Notification containers start
`/app/scripts/network/smtp_egress_guard.sh`. The guard permits Mailpit SMTP
`mailpit:1025`, required internal traffic, and DNS; it denies other outbound
traffic.

### Stop without deleting data

```bash
docker compose stop
```

Restart existing containers:

```bash
docker compose start
```

## Production profile

There is currently no checked-in production Compose profile. Do not start
production by merely setting `ENVIRONMENT=production` against the development
`docker-compose.yml`:

- The checked-in Compose anchor maps `DEV_SMTP_*` variables into `SMTP_*`.
- Production requires an explicitly configured external SMTP host.
- Production rejects Mailpit and loopback SMTP endpoints.
- Production credentials must not be passed through the development stack.
- Production should not use development/test Mailpit routing or assumptions.

A production deployment requires a separate deployment configuration that
defines, at minimum:

```text
ENVIRONMENT=production
EMAIL_DELIVERY_BACKEND=smtp
SMTP_HOST=<approved-external-smtp-host>
SMTP_PORT=<approved-provider-port>
SMTP_USER=<secret-managed-provider-user>
SMTP_PASSWORD=<secret-managed-provider-password>
SMTP_USE_TLS=<provider-specific-value>
SMTP_STARTTLS=<provider-specific-value>
EMAIL_FROM=<approved-sender>
INTERNAL_SERVICE_SECRET=<secret-managed-random-value>
```

The production configuration must also:

- Keep secrets in the deployment secret manager, not Git or images.
- Exclude Mailpit from the production service graph.
- Use production database credentials and approved persistent storage.
- Apply production network egress controls appropriate to the infrastructure.
- Run migrations through the approved deployment process.
- Verify health endpoints and SMTP provider connectivity without sending to
  unintended recipients.

Once an approved production Compose file exists, the generic workflow is:

```bash
docker compose -f docker-compose.production.yml config
docker compose -f docker-compose.production.yml build
docker compose -f docker-compose.production.yml up -d
docker compose -f docker-compose.production.yml ps
```

Do not substitute `docker-compose.yml` for the production file until that
production configuration has been reviewed and approved.

## Database and data safety

The standard Compose stack uses persistent named volumes for PostgreSQL,
Redis, and content uploads. Rebuilding images does not reset application data.

Before destructive database operations, follow the database reset and backup
procedures. In particular, never use:

```bash
docker compose down -v
```

unless deletion of all named volumes is explicitly intended and approved.
