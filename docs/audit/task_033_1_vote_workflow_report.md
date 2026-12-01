# Task 033.1 Vote Workflow Report

## Design decision

Content Service owns thread/comment reads and Interaction Service owns vote data. Extending Content responses would require a cross-service read or Gateway aggregation. The smallest isolation-preserving design is authenticated read endpoints in Interaction Service:

- `GET /threads/{thread_id}/vote`
- `GET /comments/{comment_id}/vote`

Both return `target_type`, `target_id`, aggregate `score`, and only the requesting user's `my_vote` (`1`, `-1`, or `null`). Existing PUT write semantics are unchanged.

## Changes

- Added read handlers and a shared Interaction query helper.
- Added OpenAPI `VoteStateResponse` and GET operations.
- Added frontend client methods `getThreadVote` and `getCommentVote`.
- Feed and comment UI now load server state, render active direction, show aggregate score, disable controls while pending, and apply the server response after writes.
- Comment voting now exposes both up and down controls.
- Updated API endpoint reference and Interaction Service tests.

## Authorization and isolation

Read endpoints require the existing Interaction session dependency. No cross-database query was introduced. Vote writes retain CSRF, self-vote, uniqueness, toggle, replacement, and transactional behavior.

## Limitations

The frontend test fixture remains blocked by the independently reproduced async SQLite runtime hang. Browser acceptance for the new vote read/reload flows has not been completed.

## Verdict

INCONCLUSIVE: implementation is present and statically validated, but critical end-to-end acceptance remains unavailable.
