# Task 033.0 Prioritized Implementation Backlog

## P0 (Completed)

| ID | Work | Status | Evidence |
|---|---|---|---|
| VOTE-READ | Define and implement authenticated vote-state read contract or enrich read responses | DONE | `GET /threads/{id}/vote` and `GET /comments/{id}/vote` added to OpenAPI, Interaction Service, and verified in browser e2e |
| MOD-CONTRACT | Reconcile `claimReport()` `/review` client path with canonical moderation contract | DONE | `PATCH /moderation/reports/{report_id}/review` added to OpenAPI as `claimModerationReport` and referenced in docs |

## P1 (Core Journeys & Browser Verification)

| ID | Work | Status | Evidence |
|---|---|---|---|
| FE-E2E-NOTIF | Browser acceptance for notification center, read-all, and thread navigation | DONE | Verified in `tests/test_browser_e2e.py::test_browser_notification_center_and_target_navigation` |
| FE-E2E-THEME | Browser acceptance for theme toggle, styling, and localStorage persistence | DONE | Verified in `tests/test_browser_e2e.py::test_browser_theme_profile_and_category_journey` |
| FE-E2E-PROFILE | Browser acceptance for profile display name/bio editing, persistence, and public profile view | DONE | Verified in `tests/test_browser_e2e.py::test_browser_theme_profile_and_category_journey` |
| FE-E2E-CATEGORY | Browser acceptance for category detail navigation from feed | DONE | Verified in `tests/test_browser_e2e.py::test_browser_theme_profile_and_category_journey` |
| FE-E2E-SEARCH | Browser acceptance for search suggestions popup and selection | DONE | Verified in `tests/test_browser_e2e.py::test_browser_theme_profile_and_category_journey` |
| HISTORICAL-AUTH-MIGRATION | Migrate remaining 6 historical browser tests using stale hardcoded `adm`/`devuser` credentials | PENDING | Documented in `task_033_6_frontend_gap_register.md` |
| REPORT-STATUS | Complete own-report status/detail presentation and moderation dossier flow verification | PENDING | UI exists, contract reconciled; browser verification pending |

## P2 (Audits & Polish)

| ID | Work | Dependencies | Acceptance |
|---|---|---|---|
| PAGINATION-AUDIT | Normalize cursor loading across feed, comments, notifications, reports, and users | Shared pagination component decision | No duplicate loads; clear next/empty/error states |
| A11Y-UX | Audit keyboard focus, labels, responsive forms, and raw operational labels | Browser test harness | Automated accessibility smoke checks and manual keyboard path |
| MOD-AUDIT-UI | Add dedicated audit log viewer table for `GET /moderation/actions` | Scope confirmation | Moderator/admin visible audit trail |

## P3

| ID | Work | Acceptance |
|---|---|---|
| COPY-POLISH | Replace remaining terminal-style labels and technical identifiers | No raw IDs/codes in ordinary UI |
| VISUAL-REGRESSION | Light/dark mode visual regression captures | Readable contrasting states |
