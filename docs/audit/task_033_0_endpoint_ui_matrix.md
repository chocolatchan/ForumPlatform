# Task 033.0 Endpoint-to-UI Matrix

Canonical source: `src/docs/forum_public_api.openapi.yaml`. `B` means backend handler/source exists; `C` client method exists; `U` visible UI entry exists; `T` meaningful automated/browser evidence is present. Classifications follow the task taxonomy.

| Method/path | Owner/auth | B/C/U/T | Classification and notes |
|---|---|---|---|
| GET /auth/csrf | User/public | B/C/U/T | 7: supporting client operation |
| POST /auth/register | User/public | B/C/U/T | 7 for existing browser path |
| POST /auth/register/verify | User/public | B/C/U/T | 7 for existing browser path |
| POST /auth/register/resend-otp | User/public | B/C/U/T | 5/7 partial browser evidence |
| POST /auth/login | User/public | B/C/U/T | 7 for core path; friendly error regression passed |
| POST /auth/logout | User/session | B/C/U/T | 7 in prior browser evidence |
| GET /auth/session | User/session | B/C/U | 5; auth bootstrap, browser not isolated |
| POST /auth/recovery/request | User/public | B/C/U | 5; UI exists, browser evidence missing |
| POST /auth/recovery/verify | User/public | B/C/U | 5; UI exists, browser evidence missing |
| POST /auth/recovery/reset | User/public | B/C/U | 5; UI exists, browser evidence missing |
| GET /users/{user_id} | User/public | B/—/—/— | 2: client and UI missing |
| GET /profile | User/session | B/C/U | 5; profile screen exists |
| PATCH /profile | User/session | B/C/U | 5; edit UI exists, browser persistence missing |
| PUT /profile/avatar | User/session | B/C/U | 5; integrated upload path |
| DELETE /profile/avatar | User/session | B/C/U | 5 |
| POST /profile/change-email/request | User/session | B/C/U | 5 |
| POST /profile/change-email/resend-otp | User/session | B/C/U | 5 |
| POST /profile/change-email/verify | User/session | B/C/U | 5 |
| POST /profile/change-password | User/session | B/C/U | 5 |
| GET /admin/users | User/admin | B/C/U | 5; admin table exists |
| PATCH /admin/users/{user_id}/role | User/admin | B/C/U | 5; prior browser role coverage partial |
| GET /categories | Content/public | B/C/U | 5; feed/admin use |
| GET /categories/{category_id} | Content/public | B/—/—/— | 2: no client/UI detail path |
| POST /admin/categories | Content/admin | B/C/U | 5; create form exists |
| PATCH /admin/categories/{category_id} | Content/admin | B/C/U | 5; update control exists, no browser evidence |
| GET /threads | Content/public | B/C/U | 5; feed and cursor UI |
| POST /threads | Content/member | B/C/U/T | 7 for prior UAT/browser evidence |
| GET /threads/{thread_id} | Content/public | B/C/U | 5; detail UI |
| PATCH /threads/{thread_id} | Content/owner/mod | B/C/U | 5; inline form, no browser evidence |
| DELETE /threads/{thread_id} | Content/owner/mod | B/C/U | 5; conflict path needs acceptance |
| PUT /threads/{thread_id}/lock | Content/mod/admin | B/C/U | 5 |
| PUT /threads/{thread_id}/pin | Content/mod/admin | B/C/U | 5 |
| PUT /threads/{thread_id}/best-answer | Content/owner/mod | B/C/U | 5 |
| GET /threads/{thread_id}/comments | Content/public | B/C/U | 5 |
| POST /threads/{thread_id}/comments | Content/member | B/C/U | 5 |
| PATCH /comments/{comment_id} | Content/owner/mod | B/C/U | 5; inline editor, no browser evidence |
| DELETE /comments/{comment_id} | Content/owner/mod | B/C/U | 5 |
| POST /uploads/images | User/session | B/C/U | 5; integrated forms |
| PUT /threads/{thread_id}/vote | Interaction/member | B/C/U | 5; write tested, read state absent |
| PUT /comments/{comment_id}/vote | Interaction/member | B/C/U | 5; write tested, read state absent |
| PUT /threads/{thread_id}/bookmark | Interaction/member | B/C/U | 5 |
| DELETE /threads/{thread_id}/bookmark | Interaction/member | B/C/U | 5 |
| GET /profile/bookmarks | Interaction/member | B/C/U | 5 |
| POST /threads/{thread_id}/view | Interaction/member | B/C/U | 5; supporting fire-and-forget |
| GET /users/{user_id}/reputation | Interaction/public | B/C/U | 5; profile-only use |
| POST /reports | Moderation/member | B/C/U | 5 |
| GET /reports/mine | Moderation/member | B/C/U | 5; own report UI exists |
| GET /moderation/reports | Moderation/mod/admin | B/C/U | 5 |
| GET /moderation/reports/{report_id} | Moderation/mod/admin | B/C/U | 5; dossier client exists, visible flow incomplete |
| POST /moderation/reports/{report_id}/actions | Moderation/mod/admin | B/C/U | 5 |
| GET /moderation/actions | Moderation/mod/admin | B/C/—/— | 3: audit log client exists, no visible UI |
| POST /moderation/actions | Moderation/mod/admin | B/C/U | 5; direct admin form, no browser evidence |
| GET /notifications | Notification/member | B/C/U | 5; inbox exists, browser missing |
| GET /notifications/unread-count | Notification/member | B/C/U | 5; badge exists |
| PATCH /notifications/{notification_id}/read | Notification/member | B/C/U | 5 |
| POST /notifications/read-all | Notification/member | B/C/U | 5 |
| GET /notifications/preferences | Notification/member | B/C/U | 5 |
| PATCH /notifications/preferences | Notification/member | B/C/U | 5 |
| GET /search | Search/public | B/C/U | 5; feed search |
| GET /search/suggestions | Search/public | B/C/U/— | 5: suggestion UI added; browser evidence missing |

The matrix deliberately does not mark client presence as workflow acceptance. Browser acceptance remains limited by the async SQLite fixture/runtime blocker and missing dedicated scenarios.
