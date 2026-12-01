# Task 032 Error Message Mapping

`frontend/src/api.js` now maps backend codes and HTTP statuses before callers receive them. `error.message` is safe for user display; `developerMessage` and `raw` are diagnostic-only.

| Code/status family | Display behavior |
|---|---|
| Invalid credentials/account/OTP | Specific sign-in or verification guidance |
| Missing category/thread/notification | Explains the item is unavailable and suggests recovery |
| Locked/self-vote/duplicate report | Explains why the action is not allowed |
| 401/403/404/409/429/5xx | Session, permission, missing item, conflict, rate-limit, or service guidance |
| Network failure | Connection/retry guidance without exposing exception text |

Raw server messages, stack traces, SQL details, and service addresses are not selected for normal UI rendering.
