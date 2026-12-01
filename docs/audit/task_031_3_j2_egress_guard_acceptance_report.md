# Task 031.3.J.2 — SMTP Egress Guard Acceptance Report

## Verdict

**INCONCLUSIVE**

The corrected static tests pass and the acceptance image contains the current
working-tree guard. Runtime acceptance did not complete because the guard
correctly failed closed when the isolated Mailpit endpoint had no IPv6 address.
No packet-filtering acceptance evidence was obtained for the current image.

## Static test

Command:

```text
./venv/bin/pytest -q tests/network/test_smtp_egress_guard_config.py
```

Result: **exit 0**

```text
........                                                                 [100%]
8 passed in 0.05s
```

The false-positive assertion was corrected to inspect anchored assignments:
environment-expanded assignments are rejected, while safe interpolation of
fixed constants in the informational log is allowed. Checks remain for the
fixed Mailpit target, absence of `SMTP_GUARD_PORTS`, default deny, no blanket
established-flow bypass, IPv6 handling, and OUTPUT-hook verification.

## Acceptance image

Build command:

```text
docker build --tag smtp-guard-acceptance-user:0313j2 --file Dockerfile .
```

Result: **exit 0**. The build used only the disposable tag and did not retag
`forumplatform-user-service:latest`.

Image ID:

```text
sha256:9904f5885e0881be23c395d1b4c033d0ac2dcae486551752f2447e7e71e00ff6
```

Source/image consistency:

```text
working_tree=2d2f4957f2d3fdb2696cbdbdfe56232745f11323021bdd455d64785db9a07a83
image_copy=2d2f4957f2d3fdb2696cbdbdfe56232745f11323021bdd455d64785db9a07a83
```

The hashes match exactly.

## Runtime setup

The verifier was inspected before execution. It creates names based on its own
PID, installs an EXIT trap scoped to those names, and removes only its listener,
guarded probe, temporary network, and temporary directory. It does not target
ForumPlatform project resource names.

An isolated network and disposable Mailpit container were created using the
locally cached `axllent/mailpit:latest` image. No production credentials or
public SMTP endpoints were used.

Command:

```text
timeout 60s env \
  SMTP_GUARD_TEST_IMAGE=smtp-guard-acceptance-user:0313j2 \
  SMTP_GUARD_MAILPIT_NETWORK=<isolated-network> \
  sh scripts/network/verify_smtp_egress_guard.sh
```

The verifier did not produce its log/rule/probe section. Direct bounded
diagnostics established the reason.

## Direct startup evidence

Disposable guarded container command used the acceptance image and a dedicated
network:

```text
docker run -d --name <unique-guard> --cap-add NET_ADMIN \
  --network <unique-network> \
  -e ENVIRONMENT=development \
  --entrypoint /app/scripts/network/smtp_egress_guard.sh \
  smtp-guard-acceptance-user:0313j2 sleep 30
```

Container state:

```text
status=exited running=false exit=69 error=
entrypoint=["/app/scripts/network/smtp_egress_guard.sh"]
cmd=["sleep","30"]
```

Container log:

```text
smtp-egress-guard: IPv6 firewall is available but allowed SMTP host has no IPv6 address
```

The guard therefore failed closed before installing the OUTPUT hook. The
verifier then attempted `docker network connect` against the stopped guarded
container. Because the verifier uses `set -e`, that failure caused immediate
cleanup before its log and probe commands.

This is intentional fail-closed behavior, not evidence that external egress
was blocked.

## Scenario results

| Scenario | Result | Evidence / limitation |
|---|---|---|
| Guard starts with current policy | NOT TESTED | Guard exited 69 before startup because IPv6 enforcement could not be initialized for the Mailpit endpoint. |
| OUTPUT hook installed | NOT TESTED | Container exited before rule installation. |
| `mailpit:1025` reachable | NOT TESTED | Mailpit was created, but guarded process did not start. |
| External IPv4 ports blocked | NOT TESTED | No guarded container remained running for probes. |
| External IPv6 ports blocked | NOT TESTED | Fail-closed startup was observed, but packet filtering was not exercised. |
| Established external connection blocked | NOT TESTED | No controlled pre-existing connection experiment was implemented by the verifier. |
| Guard-variable tampering | NOT TESTED at runtime | Verifier passes former override variables, but the guard exits before effective rules can be inspected. Static checks pass. |
| Internal/private connectivity | NOT TESTED | No running guarded container. |
| Missing firewall/rule/DNS/IPv6 failure modes | PARTIAL | IPv6 failure mode was verified: exit 69 with explicit error. Other failure modes were not executed. |

## Important verifier limitation

The verifier's controlled listener is placed on a Docker private address. The
current guard explicitly allows `10.0.0.0/8`, `172.16.0.0/12`, and
`192.168.0.0/16`. Therefore, once the guard starts, the verifier's “external”
listener would be an allowed private destination rather than an external
destination. It cannot validly prove external blocking without a separately
controlled destination outside those allowlisted ranges, or a deliberate
network-topology test demonstrating that the private range cannot route to
external SMTP infrastructure.

The verifier also does not implement the established-connection scenario or
failure-injection tests for firewall commands and DNS resolution.

## Cleanup

Read-only Docker inspection after each run found no remaining resources with
the disposable `smtp_guard_j2_*` or `smtp_guard_verify_*` names. Existing
ForumPlatform containers and networks were not restarted, rebuilt, removed, or
modified.

## Additional changes needed before acceptance

1. Provide an isolated Mailpit network with IPv6 enabled and a resolvable
   Mailpit IPv6 address, or explicitly disable IPv6 in the disposable runtime
   so the guard's documented fail-closed branch is not triggered.
2. Update the verifier so it captures container state/logs before attempting
   `docker network connect`, and uses bounded commands with explicit status
   reporting.
3. Place controlled external test endpoints outside the private ranges allowed
   by the guard.
4. Add dedicated established-connection and failure-injection scenarios.

Until those conditions are met, runtime egress isolation remains unverified.
