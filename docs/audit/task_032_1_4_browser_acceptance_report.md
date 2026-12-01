# Task 032.1.4 Browser Acceptance Report

## Runtime endpoints

- Gateway: `http://localhost:8000`
- Mailpit: `http://localhost:8025`
- Gateway health: HTTP 200
- Frontend delivery: HTTP 200

## Executed scenarios

| Scenario | Result | Evidence |
|---|---|---|
| Public page load and guest navigation | PASS | Existing Playwright test: 1 passed |
| Friendly invalid-login error | PASS | Existing Playwright assertion updated for normalized message |
| Role-based navigation restriction | PASS | Existing Playwright test passed with friendly error regression |
| Notification list/read/read-all/preferences | NOT EXECUTED | No dedicated browser test exists |
| Notification thread navigation | NOT EXECUTED | No dedicated browser test exists; implementation allowlists UUID-shaped thread targets |
| Theme persistence | NOT EXECUTED | No dedicated browser test exists |
| Profile persistence | NOT EXECUTED | No dedicated browser test exists |
| Category create/update | NOT EXECUTED | No dedicated browser test exists |
| Thread/comment edit | NOT EXECUTED | No dedicated browser test exists |
| Own reports and proactive moderation | NOT EXECUTED | No dedicated browser test exists |

Commands:

```bash
timeout 60s ./venv/bin/pytest -q tests/test_browser_e2e.py::test_browser_public_home_feed -s
```

Result: exit 0, 1 passed.

```bash
timeout 120s ./venv/bin/pytest -q tests/test_browser_e2e.py::test_browser_invalid_credentials_error_handling tests/test_browser_e2e.py::test_browser_rbac_and_restricted_navigation -s
```

Result: exit 0, 2 passed.

No browser console/request capture was added for the unexecuted workflows. No external recipients were contacted and no data reset was performed.

## Notification routing limitation

Only `target_type=thread` with a UUID-shaped `target_id` maps to the existing thread detail route. Comment targets lack a parent-thread route in the response, account targets lack a defined public profile route in the current UI, and malformed/unsupported targets remain non-clickable.

## Verdict

INCONCLUSIVE.
