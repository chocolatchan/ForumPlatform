# Task 031.3.L — Category and Thread UAT Report

## Verdict

**PASS**

The failure was caused by stale running service images, not by the current
category or thread implementation. After rebuilding and recreating the Compose
services from the current working tree, the complete category-to-thread flow
worked through the public API Gateway.

## Root cause

Before the Compose rebuild, the User Service logs showed the old runtime image
behavior:

```text
Email delivery rejected by allowlist: recipient=testa@test.dev
```

The running service image did not match the current source/configuration. The
current source already contains the intended Content Service implementation:

- `src/services/content/app.py:199` — public `GET /categories`
- `src/services/content/app.py:230-267` — admin `POST /admin/categories`
- `src/services/content/app.py:326` — public `GET /threads`
- `src/services/content/app.py:386-495` — authenticated thread creation
- `src/services/content/auth.py:122-130` — role enforcement

The category endpoint requires `admin` and CSRF validation. Thread creation
requires an authenticated user and validates that the category exists and is
visible. No source or schema change was necessary.

## Components and contract verified

Gateway routing in `src/gateway/router.py` maps:

```text
/api/v1/categories       -> Content Service /categories
/api/v1/admin/categories  -> Content Service /admin/categories
/api/v1/threads           -> Content Service /threads
```

The request schema requires category creation fields `name` and `slug`.
Thread creation requires `category_id`, a title of at least 10 characters, and
a body of at least 20 characters.

The Content database contains `content.categories` and `content.threads`, with
`threads.category_id` referencing `categories.id` using `ON DELETE RESTRICT`.

## Runtime UAT evidence

The existing local UAT admin account was used through the Gateway. Credentials
are omitted from this report.

### Admin category creation

Sanitized request:

```http
POST /api/v1/admin/categories
Content-Type: application/json
Cookie: forum_session=<admin-session>
X-CSRF-Token: <csrf-token>
```

```json
{
  "name": "UAT General",
  "slug": "uat-general",
  "description": "UAT test category",
  "sort_order": 0
}
```

Response: **HTTP 201**

```json
{
  "id": "c22c9075-4aac-4025-82e3-1372011f6863",
  "name": "UAT General",
  "slug": "uat-general",
  "description": "UAT test category"
}
```

### Category listing

```http
GET /api/v1/categories
```

Response: **HTTP 200**, containing the created category ID
`c22c9075-4aac-4025-82e3-1372011f6863`.

### Thread creation

Sanitized request:

```http
POST /api/v1/threads
Content-Type: application/json
Cookie: forum_session=<authenticated-session>
X-CSRF-Token: <csrf-token>
```

```json
{
  "category_id": "c22c9075-4aac-4025-82e3-1372011f6863",
  "title": "UAT thread creation verification",
  "body": "This thread verifies category-backed creation through the public gateway.",
  "tags": ["uat"]
}
```

Response: **HTTP 201**, thread ID
`69f19f33-339b-48a8-b2b9-e0fa5feaf3f7`.

### Thread retrieval

```http
GET /api/v1/threads/69f19f33-339b-48a8-b2b9-e0fa5feaf3f7
```

Response: **HTTP 200**, with the expected category ID, title, body, tag, and
`published` status.

### Unauthorized category creation

Sanitized request without a session:

```http
POST /api/v1/admin/categories
Content-Type: application/json
```

Response: **HTTP 401**:

```json
{
  "error": {
    "code": "UNAUTHORIZED",
    "message": "Authentication required: session cookie missing."
  }
}
```

## Persistence evidence

Read-only PostgreSQL verification returned:

```text
content.categories:
c22c9075-4aac-4025-82e3-1372011f6863 | UAT General | uat-general | <admin-id>

content.threads:
69f19f33-339b-48a8-b2b9-e0fa5feaf3f7 | c22c9075-4aac-4025-82e3-1372011f6863 | UAT thread creation verification | <admin-id> | published
```

Content Service logs recorded:

```text
POST /admin/categories HTTP/1.1" 201 Created
POST /threads HTTP/1.1" 201 Created
```

Gateway logs recorded:

```text
POST /api/v1/admin/categories HTTP/1.1" 201 Created
GET /api/v1/categories HTTP/1.1" 200 OK
POST /api/v1/threads HTTP/1.1" 201 Created
GET /api/v1/threads/<thread-id> HTTP/1.1" 200 OK
POST /api/v1/admin/categories HTTP/1.1" 401 Unauthorized
```

## Tests

Executed:

```text
./venv/bin/pytest -q tests/test_gateway.py -s
```

Result: **15 passed in 0.23s**.

The repository already contains category CRUD and thread lifecycle tests in
`tests/test_content_service.py`, including admin permissions, category listing,
missing category handling, and thread creation. The combined content/CRUD test
invocation did not produce a reliable runner summary in this environment and is
not represented as passed. No test source changes were needed.

## Cleanup and limitations

The created UAT records were retained because they are the intended category
and thread needed for continued UAT, and no safe public delete workflow was
requested. They are explicitly identified above and can be removed later with
an approved targeted cleanup.

No database reset, schema migration, volume deletion, egress-guard change, or
unrelated service modification was performed for this task.
