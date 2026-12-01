# Task 032 Endpoint-to-UI Coverage

Canonical contract: `src/docs/forum_public_api.openapi.yaml`.

| Area | Operations | Disposition | UI status |
|---|---|---|---|
| Authentication | CSRF, registration, OTP, login/logout/session | User-facing/supporting | Implemented and browser-verified with hardened dynamic test auth |
| Recovery | request, verify, reset | User-facing | Implemented and browser-verified via `test_browser_account_recovery_and_password_reset_journey` |
| Profile | read/update, avatar, email, password, public profile | User-facing | Implemented; own profile editing, reload persistence, public author-profile route, and avatar/email-change UI browser-verified |
| Admin accounts | list users, change role | Admin-only | Implemented and browser-verified via `test_browser_admin_role_mutation_and_rejection` |
| Categories | list/get/create/update | User-facing/supporting | Browse/detail/create/update implemented; category detail navigation browser-verified |
| Threads | list/get/create/edit/delete, lock/pin/best-answer | User-facing/supporting | Feed/detail/create/edit and moderation controls implemented; pin/lock/best-answer and 409 deletion conflict modal browser-verified |
| Comments | list/create/edit/delete | User-facing/supporting | List/create/delete and author-only inline edit form implemented; best answer assignment browser-verified |
| Uploads/interactions | upload, vote, bookmark, view | Supporting | Full browser acceptance verified for thread & comment voting matrix, reload persistence, self-vote rejection, image uploads, and bookmark addition/removal |
| Reports/moderation | create, own list, queue, dossier, claim, actions | User-facing/supporting | Report drawer, queue, claim, and dismiss action UI browser-verified via `test_browser_moderation_report_lifecycle` |
| Notifications | list, unread, read, read-all, preferences | User-facing | Notification center implemented and browser-verified with unread badge, read-all action, and safe thread-target navigation |
| Search/reputation | search, suggestions, reputation | User-facing/supporting | Search, debounced search reset, and suggestions popup UI implemented and browser-verified |
| Theme/appearance | system, light, dark selection | User-facing | Theme toggle control in navigation implemented and browser-verified with localStorage reload persistence |
| Internal/system | health, internal auth, outbox, SMTP, migrations | Internal/system | Intentionally not exposed |

Acceptance evidence:
- Thread & comment voting: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_thread_and_comment_voting_reconciliation`.
- Pin, lock, & best answer: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_pin_lock_and_best_answer_operations`.
- Bookmarks: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_bookmark_lifecycle`.
- Moderation reports & operator queue: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_moderation_report_lifecycle`.
- Admin user role mutation & access guards: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_admin_role_mutation_and_rejection`.
- Thread deletion 409 conflict modal: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_thread_deletion_conflict_modal`.
- Avatar and email change components & zero client secret leakage: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_avatar_and_email_change_lifecycle`.
- Notification center & target routing: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_notification_center_and_target_navigation`.
- Theme, profile editing, author profile, category detail, and search suggestions: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_theme_profile_and_category_journey`.
- Entire browser test suite: 23 passed, 0 failed in `tests/test_browser_e2e.py`.
- Responsive layouts (mobile/tablet/desktop), active navigation state, modal keyboard Escape dismissal, and a11y labels: verified via real browser Playwright execution in `tests/test_browser_e2e.py::test_browser_responsive_layout_and_accessibility_polish`.
