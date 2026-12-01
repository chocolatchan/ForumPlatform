# Task 033.0 Frontend Completeness Audit

## Scope and evidence

Canonical contract: `src/docs/forum_public_api.openapi.yaml`, documented as 60 method/path operations. The frontend is a vanilla HTML/CSS/ES-module client in `frontend/index.html`, `frontend/src/app.js`, `frontend/src/api.js`, and `frontend/src/auth.js`. Gateway routing is prefix-based in `src/gateway/` and routes content, interaction, moderation, notification, search, and user paths to their owning services.

Static checks pass for the current JavaScript. Existing browser evidence is limited to public loading, normalized login error handling, and RBAC navigation. The frontend pytest fixture remains blocked before its first async SQLite connection; therefore no workflow is classified as browser-accepted solely from source inspection.

## Principal findings

1. Voting has write semantics but no read endpoint for the current user's vote. `PUT /threads/{thread_id}/vote` and `PUT /comments/{comment_id}/vote` return `my_vote` and aggregate `score` for that mutation, but `GET /threads`, `GET /threads/{id}`, and comment listing serialize no vote state or score. The feed renders `t.score ?? t.upvotes ?? 0`, so a fresh load cannot reliably show current vote state or aggregate score.
2. The client exposes many core operations, but some public operations remain client-only with no visible entry point or have only partial UI states. Search suggestions were subsequently added as a small independent increment, but browser acceptance is still pending.
3. The client `claimReport()` calls `/moderation/reports/{id}/review`, while the canonical OpenAPI lists dossier and `/actions` operations, not `/review`; this requires contract/source verification before calling the moderation workflow complete.
4. Notification navigation is safe only for thread targets. Comment targets lack a parent-thread reference, and account targets lack an approved public-profile navigation contract in the current UI.
5. The existing browser suite does not cover the newly added notification, theme, profile-edit, category-update, thread-edit, comment-edit, and own-report workflows.

## Vote contract audit

The Interaction Service validates values `1` and `-1`, rejects self-votes for threads, stores one vote per voter/target, toggles the same value to `null`, and switches values transactionally under uniqueness constraints. Both write handlers return `{target_type,target_id,my_vote,score,reputation_delta}`. Tests cover new votes, toggle-to-null, replacement, invalid values, self-voting, and comment voting.

There is no authenticated read operation for a user's vote. Aggregate scores are also absent from Content Service read serializers. Minimal proposed contract: extend thread and comment read representations with public `score` and authenticated `my_vote: 1 | -1 | null`, or add authenticated `GET /threads/{id}/vote` and `GET /comments/{id}/vote` plus a public aggregate-score field. The implementation must return `my_vote=null` when no vote exists and never expose another user's state. Gateway routing, Interaction queries, OpenAPI schemas, client methods, UI selected-state rendering, and concurrency/API tests would all be required. This audit does not implement it.

## Overall verdict

INCONCLUSIVE: the audit is complete, but the frontend is not feature-complete and vote read state is not contractually available on normal reads.
