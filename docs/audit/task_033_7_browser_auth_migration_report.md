# Task 033.7: Browser Authentication Migration Report

## Executive Summary

Task 033.7 eliminated all legacy hardcoded test credentials (`adm` / `AdminPass123!` and `devuser` / `AdminPass123!`) from historical end-to-end tests in `tests/test_browser_e2e.py`. All targeted tests were migrated to dynamic, isolated test authentication using the application's supported registration, real Mailpit OTP retrieval, email verification, session cookie issuance, and guaranteed database cleanup in `finally` blocks.

With this migration completed, all six targeted scenarios pass cleanly and independently against the live Compose application, with zero remaining reliance on static seed credentials.

---

## Targeted Test Scenarios & Migration Details

### 1. `test_browser_pin_lock_and_best_answer_operations`
- **Previous Failure Mode**: Relied on static `adm` account which had invalid/unrecognized credentials in the test database (`Authentication failed`). Furthermore, `adm` was not the thread author, so the `.btn-mark-best` element was never actually visible or exercised in the historical test.
- **Migration Architecture**:
  - Dynamically provisions two separate isolated accounts: `author_op` (role `member`) and `admin_op` (elevated to role `admin`).
  - Author seeds a discussion thread and candidate comment via public API (`POST /api/v1/threads` and `POST /api/v1/threads/{id}/comments`).
  - Admin logs in via browser UI, navigates to the thread, toggles pin status (`#btn-detail-pin`, asserting `#global-alert` contains `pin status modified`), toggles lock status on then off (`#btn-detail-lock`, asserting alert).
  - Author logs into a distinct browser context, navigates to the thread, clicks `.btn-mark-best`, and asserts `#global-alert` contains `verified resolution`.
  - Guaranteed `finally` block deletes interactions ledger records, comments, threads, and both dynamic user accounts.
- **Result**: PASSED (3.40s)

### 2. `test_browser_bookmark_lifecycle`
- **Previous Failure Mode**: Relied on static `adm` login, which failed authentication.
- **Migration Architecture**:
  - Dynamically provisions `bm_usr` (role `member`) through registration and Mailpit OTP verification.
  - User logs in via browser UI, opens a discussion thread, clicks `#btn-detail-bookmark`, asserting `#global-alert` contains `saved to bookmarks`.
  - Navigates to user profile dossier (`window.navigateTo('view-profile')`), asserts bookmark item `#user-bookmarks-list .bm-link` is visible.
  - Clicks `.btn-rm-bm`, asserting bookmark removal and `#global-alert` contains `Bookmark removed`.
  - Guaranteed `finally` cleanup removes bookmark from `interactions.bookmarks` and deletes test account.
- **Result**: PASSED (2.30s)

### 3. `test_browser_moderation_report_lifecycle`
- **Previous Failure Mode**: Relied on static `adm` login for both reporting and moderation queue handling; blanket deleted all active reports in the database regardless of test ownership.
- **Migration Architecture**:
  - Dynamically provisions `mod_rep` (role `member`) and `mod_op` (role `moderator`).
  - Reporter seeds a dedicated target thread and submits a moderation flag through the UI drawer (`#btn-detail-flag`, `#report-reason-select` spam, `#form-submit-report`, asserting `transmitted to operator queue`).
  - Moderator logs into an isolated browser context, opens operator view via navbar `#navbar button:has-text('MODERATION')`, locates the specific report row for the target thread, and clicks `.btn-claim-report` (asserting `claimed for review`).
  - Moderator switches to `#mod-tab-claimed`, locates the claimed report, and clicks `.btn-resolve-dismiss` (asserting `marked resolved`).
  - Guaranteed `finally` cleanup deletes only the report created for the target thread, the target thread itself, and both test accounts.
- **Result**: PASSED (3.44s)

### 4. `test_browser_admin_role_mutation_and_rejection`
- **Previous Failure Mode**: Relied on `devuser` for restricted access verification and `adm` for admin dashboard role mutation. Both logins failed authentication.
- **Migration Architecture**:
  - Dynamically provisions `reg_member` (role `member`) and `sys_admin` (role `admin`).
  - Member logs in and attempts navigation to `view-admin`. Verifies `#global-alert` displays `access denied` and user is returned to home. Member logs out.
  - Admin logs in, clicks `#navbar button:has-text('OPERATOR // ADMIN')`, and views `#view-admin`.
  - Using Playwright dialog acceptance, admin locates `select.select-role-change` specifically for `reg_member` (`data-id` matched), changes role to `moderator` (asserting alert contains `privilege`), and restores role to `member` (asserting alert contains `privilege`).
  - Guaranteed `finally` cleanup deletes both test accounts.
- **Result**: PASSED (2.44s)

### 5. `test_browser_thread_deletion_conflict_modal`
- **Previous Failure Mode**: Relied on `devuser` login and expected a pre-existing thread named `Devuser Conflict Test Thread`. Authentication failed and thread was missing.
- **Migration Architecture**:
  - Dynamically provisions `del_author` (role `member`).
  - Author seeds a thread with an active comment via API to establish the 409 conflict condition under ADR-008.
  - Author logs in via browser UI, opens thread detail, clicks `#btn-detail-delete` and accepts browser confirm dialog.
  - Verifies `#conflict-modal` is displayed with message `Threads with active comments require moderator assistance to delete.`.
  - Clicks `#btn-conflict-open-flag`, verifying the modal closes and `#report-drawer` opens with `drawer open` class.
  - Added canonical friendly error mapping `THREAD_REQUIRES_MODERATION` to `ApiClient.errorMessages` in `frontend/src/api.js` to ensure the modal displays the exact human-friendly message.
  - Guaranteed `finally` cleanup removes comment, thread, and author account.
- **Result**: PASSED (2.11s)

### 6. `test_browser_avatar_and_email_change_lifecycle`
- **Previous Failure Mode**: Relied on `devuser` login to verify profile avatar upload and email change forms.
- **Migration Architecture**:
  - Dynamically provisions `profile_u` (role `member`).
  - User logs in via browser UI, opens profile view, verifies avatar preview box and upload button visibility.
  - Verifies email change request form and input controls.
  - Evaluates `localStorage` and `sessionStorage` in the live browser context to verify zero authentication tokens, passwords, or OTP secrets are leaked into client storage.
  - Guaranteed `finally` cleanup deletes the test user account.
- **Result**: PASSED (1.86s)

---

## Shared Modular Helpers

To eliminate duplicated setup logic, three standardized helpers were added at the module level in `tests/test_browser_e2e.py`:
1. `create_verified_user(prefix: str = "user", role: str = "member") -> dict[str, str]`: Resets rate limiters, registers unique username/email, polls OTP from Mailpit API, verifies registration, and optionally executes role elevation via direct PostgreSQL update (`UPDATE users.accounts SET role='{role}' WHERE id='{u_id}'`).
2. `login_user(page, username: str, password: str) -> None`: Resets rate limiters, fills `#login-identifier` and `#login-password`, submits form, and waits for `#view-home` visibility.
3. `delete_user(user_id: str, email: str | None = None) -> None`: Safely deletes the account from `users.accounts` and any remaining pending registration record.
