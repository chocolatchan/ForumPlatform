# Task 033.5 Browser Vote Acceptance Report

## Overview

Real browser execution for thread and comment voting transitions was executed and validated through Playwright in `tests/test_browser_e2e.py::test_browser_thread_and_comment_voting_reconciliation` against the live running API Gateway at `http://localhost:8000`.

## Test Authentication Setup

- Dynamic test accounts (`author_*` and `voter_*`) were generated at runtime using the supported registration API, live Mailpit OTP retrieval (`/api/v1/messages`), and registration verification.
- Test login established valid HttpOnly `forum_session` cookies without hardcoded credentials.
- Separate browser contexts (`ctx_unauth`, `ctx_author`, `ctx_voter`) were used to isolate sessions and prevent test state leakage.

## Executed Browser Scenarios & Transitions

| Target | Scenario / Transition | Result | Verification & Evidence |
|---|---|---|---|
| Thread | Unauthenticated vote attempt | PASS | UI displays friendly alert `Sign in required to record vote.`; request blocked |
| Comment | Unauthenticated vote attempt | PASS | UI displays friendly alert `Sign in required to vote.`; request blocked |
| Thread | Self-vote rejection | PASS | Friendly error `You cannot vote on your own content` rendered; HTTP 400 `SELF_VOTE_NOT_ALLOWED` |
| Thread | Neutral → Upvote | PASS | Score `0 → 1`, `.vote-up-btn` receives `.vote-active`; GET `/threads/{id}/vote` verified: `my_vote=1, score=1` |
| Thread | Upvote → Downvote | PASS | Score `1 → -1`, `.vote-down-btn` receives `.vote-active`; GET `/threads/{id}/vote` verified: `my_vote=-1, score=-1` |
| Thread | Downvote → Upvote | PASS | Score `-1 → 1`, `.vote-up-btn` receives `.vote-active`; GET `/threads/{id}/vote` verified: `my_vote=1, score=1` |
| Thread | Upvote → Neutral (toggle off) | PASS | Score `1 → 0`, buttons neutral; GET `/threads/{id}/vote` verified: `my_vote=null, score=0` |
| Thread | Neutral → Downvote | PASS | Score `0 → -1`, `.vote-down-btn` receives `.vote-active`; GET `/threads/{id}/vote` verified: `my_vote=-1, score=-1` |
| Thread | Downvote → Neutral (toggle off) | PASS | Score `-1 → 0`, buttons neutral; GET `/threads/{id}/vote` verified: `my_vote=null, score=0` |
| Thread | Page reload persistence | PASS | After upvote, browser page reloaded; score remained `1` and upvote button remained active |
| Comment | Neutral → Upvote | PASS | Score `0 → 1`, `.vote-c-up-btn` receives `.vote-active`; GET `/comments/{id}/vote` verified: `my_vote=1, score=1` |
| Comment | Upvote → Downvote | PASS | Score `1 → -1`, `.vote-c-down-btn` receives `.vote-active`; GET `/comments/{id}/vote` verified: `my_vote=-1, score=-1` |
| Comment | Downvote → Upvote | PASS | Score `-1 → 1`, `.vote-c-up-btn` receives `.vote-active`; GET `/comments/{id}/vote` verified: `my_vote=1, score=1` |
| Comment | Upvote → Neutral (toggle off) | PASS | Score `1 → 0`, buttons neutral; GET `/comments/{id}/vote` verified: `my_vote=null, score=0` |
| Comment | Neutral → Downvote | PASS | Score `0 → -1`, `.vote-c-down-btn` receives `.vote-active`; GET `/comments/{id}/vote` verified: `my_vote=-1, score=-1` |
| Comment | Downvote → Neutral (toggle off) | PASS | Score `-1 → 0`, buttons neutral; GET `/comments/{id}/vote` verified: `my_vote=null, score=0` |
| Comment | Page reload persistence | PASS | After downvote, browser page reloaded; navigated to thread detail; score remained `-1` and downvote button remained active |
| Error Handling | Failed write recovery | PASS | Network route simulated HTTP 500; friendly error banner displayed; UI score and active button remained unchanged |

## Safe Cleanup

- All transient records created during the test run (`test_thread_id`, `test_comment_id`, author and voter accounts in `users.accounts`, and votes in `interactions.votes`) were safely deleted in the `finally` block via isolated SQL queries.
- Existing UAT categories, threads, and accounts were untouched and preserved.

## Verdict

**PASS**: All required browser vote transitions, score reconciliations, reload persistence checks, unauthenticated guards, self-vote rejections, and error recovery scenarios passed against the live running application.
