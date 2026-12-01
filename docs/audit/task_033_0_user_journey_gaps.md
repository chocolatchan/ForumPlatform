# Task 033.0 User Journey Gaps

| Journey | Entry point | Current state | Gap / evidence |
|---|---|---|---|
| Guest browsing | Discussions navigation | Partial | Feed works; fresh vote score/state is unavailable |
| Registration/OTP/login/logout | Auth navigation | Implemented, browser evidence partial | Full fixture suite blocked; browser coverage exists for core path |
| Password recovery | Login recovery link | Implemented by source | No current dedicated browser acceptance evidence |
| Thread creation | New Thread button | Implemented | Prior UAT/API evidence; new full frontend acceptance absent |
| Thread editing | Thread detail author/moderator action | UI exists | No dedicated browser persistence test |
| Thread deletion/lifecycle | Thread detail | Partial | Delete, pin, lock, best-answer controls exist; error/conflict paths need browser coverage |
| Comment creation/deletion | Thread detail | Partial | Create/delete present; no full browser edit/delete acceptance |
| Comment editing | Author-only inline form | UI exists | No dedicated browser persistence test |
| Voting | Feed/thread detail | Incomplete | Writes work and return state; reads do not provide state/score on reload |
| Profile | Profile navigation | Partial | Profile edit exists; browser persistence acceptance missing |
| Categories | Feed/admin panel | Partial | Browse/create/update UI exists; category update browser test missing |
| Reports | Flag action/profile reports | Partial | Create and own-report UI exist; report status/detail and moderation contract mismatch need verification |
| Notifications | Authenticated navigation | Partial | Inbox/read/preferences UI exists; browser tests missing; only thread target navigation is supported |
| Moderation | Moderator/admin navigation | Partial | Queue/actions/direct action UI exists; `claimReport` route differs from canonical contract |
| Search/pagination | Feed search and next page | Partial | Search and feed cursor UI exist; suggestions client method has no visible UI |
| Public profiles/reputation | No visible profile lookup entry | Incomplete | `GET /users/{id}` client method missing; reputation client exists but only own profile uses it |

Dead ends include search suggestions with no UI, public user profile lookup with no client method, notification comment/account targets without safe routes, and moderation claim behavior requiring contract reconciliation.
