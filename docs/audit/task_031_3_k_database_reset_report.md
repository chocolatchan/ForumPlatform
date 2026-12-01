# Task 031.3.K — Database Reset Report

## Final verdict

**PASS**

The active target was confirmed by the user as disposable local UAT data. The
running `forumplatform` Compose project had persistent database and upload
volumes, populated application data, and all
application services active. The repository does not provide sufficient
evidence that this is a disposable UAT-only environment rather than a shared or
persistent development environment. The user subsequently confirmed that this
was the intended disposable UAT target and authorized the destructive reset.

Task 031.3.J.4 remains paused.

## Pre-reset environment inventory

Read-only Docker inspection identified:

| Resource | Observed value |
|---|---|
| Compose project | `forumplatform` |
| Compose file | `/home/chocolat/Documents/Project/ForumPlatform/docker-compose.yml` |
| PostgreSQL container | `forum_postgres`, `postgres:16-alpine` |
| PostgreSQL volume | `forumplatform_postgres_data` |
| Application network | `forumplatform_forum_network` |
| Redis volume | `forumplatform_redis_data` |
| Upload volume | `forumplatform_content_uploads` |
| Application state | Persistent and populated |
| Services | All gateway, application, PostgreSQL, Redis, and Mailpit containers healthy |

The PostgreSQL container carries all six logical databases. The target is not
the isolated `test_network_t031_2_15` or `rehearsal_network_t031_2_16`
environment.

## Six-database inventory

All inventories below were obtained with read-only `psql` queries through
`docker exec forum_postgres`. Current migration heads are stored in
service-specific schemas rather than `public.alembic_version`.

### `forum_users`

- Schema: `users`
- Migration table/head: `users.alembic_version_users` / `users_0003`
- Tables: `accounts`, `pending_registrations`, `one_time_tokens`, `sessions`,
  `password_history`, `email_change_requests`, `outbox_events`
- Purpose: accounts, authentication state, registration state, OTP/password
  recovery/email-change challenges, sessions, and user outbox events
- Observed rows: accounts 115; pending registrations 22; one-time tokens 66;
  sessions 221; password history 16; email-change requests 1; outbox events
  155

### `forum_content`

- Schema: `content`
- Migration table/head: `content.alembic_version_content` / `content_0003`
- Tables: `categories`, `threads`, `comments`, `thread_tags`, `attachments`,
  `outbox_events`, `consumed_events`
- Purpose: user-generated forum content, attachments metadata, and event
  processing state
- Observed rows: categories 51; threads 33,121; comments 26; thread tags
  33,164; attachments 80; outbox events 33,891; consumed events 171
- Related infrastructure: `content_uploads` is a separate persistent volume
  containing uploaded objects and was not inspected destructively.

### `forum_interactions`

- Schema: `interactions`
- Migration table/head: `interactions.alembic_version_interactions` /
  `interactions_0002`
- Tables: `votes`, `bookmarks`, `thread_views`, `reputation_ledger`,
  `outbox_events`
- Purpose: votes, bookmarks, views, reputation, and interaction events
- Observed rows: votes 9; bookmarks 1; thread views 135; reputation ledger 4;
  outbox events 187

### `forum_moderation`

- Schema: `moderation`
- Migration table/head: `moderation.alembic_version_moderation` /
  `moderation_0003`
- Tables: `reports`, `actions`, `outbox_events`
- Purpose: reports, moderation actions, and moderation event processing
- Observed rows: reports 3; actions 2; outbox events 2

### `forum_notifications`

- Schema: `notifications`
- Migration table/head: `notifications.alembic_version_notifications` /
  `notifications_0004`
- Tables: `items`, `preferences`, `email_deliveries`, `consumed_events`
- Purpose: notifications, user preferences, email outbox/delivery state, and
  consumed event deduplication
- Observed rows: items 219; preferences 0; email deliveries 13; consumed
  events 219

### `forum_search`

- Schema: `search`
- Migration table/head: `search.alembic_version_search` / `search_0002`
- Tables: `documents`, `consumed_events`
- Purpose: search index documents and event deduplication state
- Observed rows: documents 33,205; consumed events 33,420

## Operational state and writer assessment

All application services were running and healthy during inspection:

- `forum_user_service`
- `forum_content_service`
- `forum_interaction_service`
- `forum_moderation_service`
- `forum_notification_service`
- `forum_search_service`
- `forum_api_gateway`
- `forum_postgres`
- `forum_redis`
- `forum_mailpit`

Outbox status inspection showed delivered and dead-lettered records, including
33,841 delivered and 3 dead-lettered content outbox records, and 219 consumed
notification events. Although no pending status was observed in the sampled
outbox queries, the services and workers were live, so concurrent writes or
repopulation could occur during a reset.

Before execution, the seven application writers were stopped while PostgreSQL,
Redis, and Mailpit remained running.

## Backup and recovery status

Existing artifacts:

- `backups/20261021_083119Z/`
- `backups/20261021_084751Z/`

Each contains six non-empty custom-format dumps and a completed-looking
manifest. Neither contains `SHA256SUMS`, and the manifests do not declare
`"checksum_algorithm": "sha256"`.

The repository’s hardened restore script intentionally rejects these artifacts.
The prior rehearsal report confirms that a separate isolated rehearsal backup
with checksums was successfully restored, but that does not establish a current
recovery point for the live data observed here.

Therefore:

- A usable current backup of the data about to be deleted was **not
  established**.
- No backup was created because doing so would be an operational action against
  the ambiguous live target and would not resolve the environment-identity
  blocker without explicit authorization.
- Existing backup artifacts were preserved unchanged.

## Reset boundary

If the environment is explicitly confirmed as disposable UAT, the narrow reset
would target application-owned rows in the six service schemas while retaining
schemas, migration tables, configuration, Docker networks, volumes, Mailpit,
and source/report artifacts.

The expected application-data boundary is:

- Users: accounts, pending registrations, OTPs, sessions, password history,
  email-change requests, and user outbox events
- Content: categories, threads, comments, tags, attachment metadata, outbox,
  and consumed events; uploaded files require a separate explicit decision
- Interactions: votes, bookmarks, views, reputation ledger, and outbox
- Moderation: reports, actions, and outbox
- Notifications: items, preferences, email deliveries, and consumed events
- Search: documents and consumed events

Foreign-key ordering and cross-service event dependencies must be reviewed
before execution. Search documents and consumed-event tables should be cleared
only as part of the coordinated reset, otherwise stale indexes or deduplication
state could survive.

No administrator, moderator, password, token, or other privileged bootstrap
record should be invented. If UAT requires one, credentials must be supplied
through the supported explicit bootstrap process.

## Commands executed

Read-only commands included:

```text
git status --short
docker ps --format ...
docker volume ls --format ...
docker inspect forum_postgres --format ...
docker exec forum_postgres psql -U forum_admin -d <database> -Atc <read-only inventory query>
```

The following targeted commands were executed after preflight:

```text
docker stop forum_api_gateway forum_user_service forum_content_service \
  forum_interaction_service forum_moderation_service \
  forum_notification_service forum_search_service

docker exec forum_postgres psql -v ON_ERROR_STOP=1 -U forum_admin \
  -d <database> -c "BEGIN; TRUNCATE <explicit application tables> \
  RESTART IDENTITY; COMMIT;"

docker start forum_user_service forum_content_service forum_interaction_service \
  forum_moderation_service forum_notification_service forum_search_service \
  forum_api_gateway
```

No database was dropped. No schema, extension, migration/version table,
volume, backup, source file, report, network, or unrelated container was
removed or rewritten.

## Validation status

| Check | Result |
|---|---|
| Six databases reachable | PASS, read-only `psql` queries succeeded |
| Schemas and migration heads | PASS; heads recorded above |
| Application data inventory | PASS; non-empty data confirmed |
| Current recovery point | NOT ESTABLISHED |
| Writers stopped/coordinated | PASS; seven application writers stopped before wipe |
| Clean application state | PASS; all listed application tables are empty |
| Mailpit availability | PASS; container healthy by Docker status |
| Egress guard unchanged | No files or Docker networking changed |
| UAT readiness | PASS for infrastructure; no privileged user was seeded |

## Preserved infrastructure and artifacts

Preserved without modification:

- All database and Redis volumes
- Content upload volume
- PostgreSQL container and all application containers
- Docker networks
- Mailpit and its test-only configuration
- Egress guard implementation and tests
- Existing backups
- Existing task reports and source files

## Execution and validation addendum

The user explicitly confirmed that the active database contains no important
data and may be rebuilt clean at any time. The active Compose labels identified
the target as project `forumplatform`, using `/home/chocolat/Documents/Project/ForumPlatform/docker-compose.yml`,
with PostgreSQL container `forum_postgres` and role `forum_admin`.

Pre-reset migration heads were:

```text
users_0003
content_0003
interactions_0002
moderation_0003
notifications_0004
search_0002
```

The explicit wipe table sets were:

```text
users: users.email_change_requests, users.one_time_tokens,
       users.password_history, users.sessions, users.pending_registrations,
       users.outbox_events, users.accounts
content: content.attachments, content.thread_tags, content.comments,
         content.threads, content.categories, content.outbox_events,
         content.consumed_events
interactions: interactions.votes, interactions.bookmarks,
              interactions.thread_views, interactions.reputation_ledger,
              interactions.outbox_events
moderation: moderation.actions, moderation.reports, moderation.outbox_events
notifications: notifications.items, notifications.preferences,
               notifications.email_deliveries, notifications.consumed_events
search: search.documents, search.consumed_events
```

All six transactions returned `TRUNCATE TABLE` and `COMMIT` with exit code 0.
The commands used `RESTART IDENTITY` only for the explicitly listed application
tables and did not use `CASCADE`.

Post-reset counts were zero for every listed application table. Migration heads
remained unchanged:

```text
forum_users:         users_0003
forum_content:       content_0003
forum_interactions:  interactions_0002
forum_moderation:    moderation_0003
forum_notifications: notifications_0004
forum_search:        search_0002
```

The `plpgsql` extension remained present. PostgreSQL, Redis, and Mailpit
remained running. The seven stopped application containers restarted with exit
code 0 and were reported healthy.

HTTP validation returned 200 with `{"status":"ok"}` from:

```text
http://127.0.0.1:8000/health/live
http://127.0.0.1:8001/health/live
http://127.0.0.1:8002/health/live
http://127.0.0.1:8003/health/live
http://127.0.0.1:8004/health/live
http://127.0.0.1:8005/health/live
http://127.0.0.1:8006/health/live
```

Mailpit API validation returned HTTP 200 with zero messages:

```text
http://127.0.0.1:8025/api/v1/messages?limit=1
{"total":0,"unread":0,"count":0,"messages_count":0,"messages_unread":0}
```

The application services were restarted after the wipe; a subsequent count
verification still found all application tables empty. No stale outbox or
consumed-event records remained to replay.

Existing backup directories and files remained unchanged. The egress guard
files, tests, reports, Docker network, persistent volumes, and unrelated test
PostgreSQL container remained present. No registration or privileged bootstrap
account was created, so a fresh UAT registration/OTP workflow can be initiated
through the normal application path when desired.
