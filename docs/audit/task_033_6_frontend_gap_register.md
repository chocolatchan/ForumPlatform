# Task 033.6 / 033.7 Frontend Gap Register

## Audit Overview & Status

Every relevant public API operation from `src/docs/forum_public_api.openapi.yaml` and `docs/api/forum_api_endpoint_reference.md` was reconciled against client implementation, UI entry point presence, and automated browser acceptance in `tests/test_browser_e2e.py`.

### Classification Taxonomy
- **Complete and browser-verified**: UI exists, client method exists, and end-to-end real browser acceptance test executes and passes.
- **Implemented but not browser-verified**: Full UI and backend functionality exists, but dedicated browser-level test was either omitted or blocked by historical credentials.
- **Partially implemented**: UI or routing partially supported.
- **Missing**: No UI or client route exists.
- **Intentionally out of MVP scope**: Internal/operational system endpoints.

---

## Detailed Gap Register

| Operation / Workflow | Public API Route | Client / UI Status | Automated Browser Test Status | Gap Classification |
|---|---|---|---|---|
| Discussion Feed | `GET /threads`, `GET /categories` | Implemented | `test_browser_public_home_feed` (PASS) | **Complete and browser-verified** |
| User Registration | `POST /auth/register`, `POST /auth/register/verify` | Implemented | `test_browser_registration_mailpit_otp_and_login` (PASS) | **Complete and browser-verified** |
| Login / Logout | `POST /auth/login`, `POST /auth/logout` | Implemented | Core browser paths passing; invalid credentials friendly error verified | **Complete and browser-verified** |
| RBAC Navigation Guard | Role enforcement | Implemented | `test_browser_rbac_and_restricted_navigation` (PASS) | **Complete and browser-verified** |
| Stored XSS Protection | Content rendering | Implemented | `test_browser_stored_xss_thread_rendering_safety` (PASS) | **Complete and browser-verified** |
| Voting Reconciliation | `PUT /threads/{id}/vote`, `PUT /comments/{id}/vote`, `GET .../vote` | Implemented | `test_browser_thread_and_comment_voting_reconciliation` (PASS, full transition matrix) | **Complete and browser-verified** |
| Notification Inbox & Target Nav | `GET /notifications`, `POST /notifications/read-all` | Implemented | `test_browser_notification_center_and_target_navigation` (PASS) | **Complete and browser-verified** |
| Theme Selection & Persistence | Client theme toggle & localStorage | Implemented | `test_browser_theme_profile_and_category_journey` (PASS) | **Complete and browser-verified** |
| Profile Editing & Persistence | `PATCH /profile`, `GET /profile` | Implemented | `test_browser_theme_profile_and_category_journey` (PASS) | **Complete and browser-verified** |
| Public User Profile View | `GET /users/{user_id}` | Implemented | `test_browser_theme_profile_and_category_journey` (PASS) | **Complete and browser-verified** |
| Category Detail Navigation | `GET /categories/{category_id}` | Implemented | `test_browser_theme_profile_and_category_journey` (PASS) | **Complete and browser-verified** |
| Search Suggestions UI | `GET /search/suggestions` | Implemented | `test_browser_theme_profile_and_category_journey` (PASS) | **Complete and browser-verified** |
| Thread & Comment Creation | `POST /threads`, `POST /threads/{id}/comments` | Implemented | `test_browser_thread_creation_lifecycle` (PASS) | **Complete and browser-verified** |
| Thread Deletion Conflict Modal | `DELETE /threads/{thread_id}` | Implemented in UI | `test_browser_thread_deletion_conflict_modal` (PASS; migrated in Task 033.7) | **Complete and browser-verified** |
| Pin / Lock / Best Answer | `PUT /threads/{id}/lock`, `PUT /threads/{id}/pin`, `PUT /threads/{id}/best-answer` | Implemented in UI | `test_browser_pin_lock_and_best_answer_operations` (PASS; migrated in Task 033.7) | **Complete and browser-verified** |
| Bookmarking | `PUT /threads/{id}/bookmark`, `GET /profile/bookmarks` | Implemented in UI | `test_browser_bookmark_lifecycle` (PASS; migrated in Task 033.7) | **Complete and browser-verified** |
| Moderation Reports & Queue | `POST /reports`, `GET /reports/mine`, `GET /moderation/reports`, `PATCH .../review`, `POST .../actions` | Implemented in UI; contract reconciled | `test_browser_moderation_report_lifecycle` (PASS; migrated in Task 033.7) | **Complete and browser-verified** |
| Admin User Role Management | `GET /admin/users`, `PATCH /admin/users/{id}/role` | Implemented in UI | `test_browser_admin_role_mutation_and_rejection` (PASS; migrated in Task 033.7) | **Complete and browser-verified** |
| Avatar & Email Change | `PUT /profile/avatar`, `POST /profile/change-email/*` | Implemented in UI | `test_browser_avatar_and_email_change_lifecycle` (PASS; migrated in Task 033.7) | **Complete and browser-verified** |
| Password Recovery Journey | `POST /auth/recovery/*` | Implemented in UI | `test_browser_account_recovery_and_password_reset_journey` (PASS) | **Complete and browser-verified** |
| Moderation Audit Trail | `GET /moderation/actions` | Backend & Client exist | No dedicated UI entry table | **Partially implemented** |
| Internal/System Operations | `/metrics`, `/health`, outbox, SMTP guard | Internal | Intentionally not exposed to frontend UI | **Intentionally out of MVP scope** |

---

## Migration Closure Status (Task 033.7 & 033.8)

All historical browser tests previously blocked by legacy credentials have been migrated to dynamic, isolated authentication helpers. In Task 033.8, full frontend UX polish, active view indicators, mobile and tablet responsive layouts, keyboard escape dismissal, and accessible labels were implemented and verified with a dedicated acceptance test. The complete browser acceptance test suite (`tests/test_browser_e2e.py`) now achieves a 100% pass rate (23 passed out of 23 tests).
