# React UI API coverage

Coverage map for `frontend-app/` against `src/docs/forum_public_api.openapi.yaml`.

| API area | UI entry point |
|---|---|
| CSRF, refresh, session | Connected in app bootstrap and shared API client |
| Register, verify/resend OTP, login, recovery request/verify/reset, logout | Connected in authentication dialog |
| Own profile, profile update, avatar upload/set/delete, email change request/resend/verify, password change | Connected in Member workspace → Profile/Security |
| Categories/list/detail; threads list/detail/search/view/create/upload/edit/delete/lock/pin/best-answer; comments list/create/edit/delete | Connected across feed, composer, and thread detail |
| Thread/comment vote; bookmark/list bookmarks; reputation | Thread/comment voting, saved list, and public profile reputation are connected. |
| Reports create/list own | Thread/comment/author report dialog and Member workspace → Reports |
| Notification list/count/read/read-all/preferences | Connected in Member workspace → Notifications |

Moderator/admin queues, direct actions, audit log, role management, category
management, search suggestions, cursor pagination, profile reputation, and
category detail view are connected in the React UI.
