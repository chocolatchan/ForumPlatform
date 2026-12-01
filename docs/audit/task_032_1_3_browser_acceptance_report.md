# Task 032.1.3 Browser Acceptance Report

## Runtime

- Gateway: `http://localhost:8000`
- Mailpit: `http://localhost:8025`
- Gateway health returned HTTP 200.
- Served HTML was checked for the notification and profile controls.

## Browser commands

| Command | Result |
|---|---|
| `timeout 60s ./venv/bin/pytest -q tests/test_browser_e2e.py::test_browser_public_home_feed -s` | PASS; 1 passed |
| `timeout 90s ./venv/bin/pytest -q tests/test_browser_e2e.py::test_browser_invalid_credentials_error_handling -s` | FAIL initially because the existing assertion expected the old raw wording |
| Corrected error assertion plus RBAC scenario | PASS; 2 passed in 3.96s |
| Final public smoke test after gateway refresh | PASS; 1 passed in 1.41s |

The stale assertion was corrected to expect the centralized safe message and to reject the raw `INVALID_CREDENTIALS` code. No browser tests for notification interactions, profile persistence, category update, thread edit, comment edit, or own reports were added in this increment, so those scenarios remain NOT EXECUTED.

## Notification routing

The UI navigates only `target_type=thread` notifications with a UUID-shaped `target_id`, using the existing thread detail route. Comment/account targets are not navigated because the current contract does not provide a parent thread route for comments or a safe account route mapping. Unsupported or malformed targets remain non-clickable.

## Remaining gaps

- Full browser acceptance for the newly implemented workflows is not executed.
- Frontend pytest fixture remains blocked in SQLite initialization.
- Comment notification navigation needs a parent-thread reference or a new supported API route.

## Verdict

INCONCLUSIVE.
