# Task 031.3.J.3 — IPv6 Preconditions and Egress Acceptance Report

## Final verdict

**INCONCLUSIVE**

The IPv6 startup defect was diagnosed and minimally corrected. Static tests pass,
the corrected image contains the current guard, and runtime IPv4/IPv6 firewall
chains were inspected successfully. Full egress acceptance remains incomplete
because the existing verifier places its “external” listener on a private
Docker address explicitly allowed by the guard.

## Root cause

The original IPv6 branch in `scripts/network/smtp_egress_guard.sh:123-128`
required `ALLOWED_IPV6` to be non-empty and returned exit 69 when Mailpit had
no AAAA address:

```sh
if [ -z "$ALLOWED_IPV6" ]; then
    log "IPv6 firewall is available but allowed SMTP host has no IPv6 address"
    exit 69
fi
```

This coupled IPv6 firewall enforcement to Mailpit IPv6 reachability. The
security requirement only requires IPv6 filtering to be installed; an
IPv4-only Mailpit endpoint should have no IPv6 exception while IPv6 remains
default-deny.

After separating those conditions, runtime testing exposed a second concrete
failure. The shared reject rule used:

```text
--reject-with icmp-port-unreachable
```

`ip6tables` rejected that IPv4-specific reject type with exit status 2:

```text
ip6tables v1.8.11 (nf_tables): unknown reject type "icmp-port-unreachable"
```

## Changes made

In `scripts/network/smtp_egress_guard.sh`:

- IPv6 rules now install with an empty Mailpit IPv6 allowlist.
- IPv6 still fails closed if `ip6tables` is unavailable while IPv6 is present.
- IPv4 retains `--reject-with icmp-port-unreachable`.
- IPv6 uses plain `-j REJECT`, which selected the valid runtime rule:
  `--reject-with icmp6-port-unreachable`.

In `tests/network/test_smtp_egress_guard_config.py`:

- Added regression assertions for IPv4/IPv6-specific reject handling and the
  IPv4-only Mailpit behavior.

No production containers or existing project resources were changed.

## Static validation

Command:

```text
./venv/bin/pytest -q tests/network/test_smtp_egress_guard_config.py
```

Result: **exit 0**

```text
........                                                                 [100%]
8 passed in 0.05s
```

Command:

```text
sh -n scripts/network/smtp_egress_guard.sh
```

Result: **exit 0**.

## Acceptance image

Command:

```text
docker build --tag smtp-guard-acceptance-user:0313j3r2 --file Dockerfile .
```

Result: build completed successfully.

Image ID:

```text
sha256:07cad7e04fa774e20b5958c387b0809586f8fc97f6422e8c9b4ed5a7e163097a
```

Guard source/image hash comparison:

```text
working_tree=7b8dedb70e168147ae27e3eef06ab621b9c51987b3b9fcaf197c5b06f4ae0c66
image_copy=7b8dedb70e168147ae27e3eef06ab621b9c51987b3b9fcaf197c5b06f4ae0c66
```

The actual recorded hashes were equal; the image contains the current guard.

## Runtime evidence

### Guard startup

On an isolated IPv4-only Mailpit network, the corrected guard remained running:

```text
status=running running=true exit=0 error=
```

Log:

```text
smtp-egress-guard: active for environment=development; allowing mailpit:1025 and internal networks; denying all other egress
```

### IPv4 OUTPUT and guard chain

```text
-P OUTPUT ACCEPT
-A OUTPUT -j SMTP_EGRESS_GUARD
```

```text
-N SMTP_EGRESS_GUARD
-A SMTP_EGRESS_GUARD -o lo -j RETURN
-A SMTP_EGRESS_GUARD -p udp -m udp --dport 53 -j RETURN
-A SMTP_EGRESS_GUARD -p tcp -m tcp --dport 53 -j RETURN
-A SMTP_EGRESS_GUARD -d 172.22.0.2/32 -p tcp -m tcp --dport 1025 -j RETURN
-A SMTP_EGRESS_GUARD -d 10.0.0.0/8 -j RETURN
-A SMTP_EGRESS_GUARD -d 172.16.0.0/12 -j RETURN
-A SMTP_EGRESS_GUARD -d 192.168.0.0/16 -j RETURN
-A SMTP_EGRESS_GUARD -j REJECT --reject-with icmp-port-unreachable
```

### IPv6 OUTPUT and guard chain

```text
-P OUTPUT ACCEPT
-A OUTPUT -j SMTP_EGRESS_GUARD
```

```text
-N SMTP_EGRESS_GUARD
-A SMTP_EGRESS_GUARD -o lo -j RETURN
-A SMTP_EGRESS_GUARD -p udp -m udp --dport 53 -j RETURN
-A SMTP_EGRESS_GUARD -p tcp -m tcp --dport 53 -j RETURN
-A SMTP_EGRESS_GUARD -d fc00::/7 -j RETURN
-A SMTP_EGRESS_GUARD -d fe80::/10 -j RETURN
-A SMTP_EGRESS_GUARD -j REJECT --reject-with icmp6-port-unreachable
```

This demonstrates that IPv6 default-deny is installed even when Mailpit has no
IPv6 address.

### Connectivity probes

From the disposable guarded container:

```text
mailpit_connect=PASS
mailpit_exit=0
mailpit_ui_connect=PASS
ui_exit=0
```

A probe to `1.1.1.1:2526` returned `ConnectionRefusedError`, exit 1. This was
not treated as a guard PASS because the destination was not a controlled
listener and refusal could originate outside the container firewall.

## Scenario table

| Scenario | Result | Evidence / limitation |
|---|---|---|
| Guard starts with current policy | PASS | Running disposable container, exit 0, expected log. |
| IPv4 OUTPUT hook and filtering rules | PASS | Actual `iptables -S` output captured above. |
| IPv6 OUTPUT hook and filtering rules | PASS | Actual `ip6tables -S` output captured above. |
| Controlled Mailpit `mailpit:1025` | PASS | TCP connection succeeded, exit 0. |
| External IPv4 ports 25, 465, 587, 1025, 2526, 8025, 10025, high port | NOT TESTED | Existing verifier listener uses a private Docker address allowed by policy. |
| External IPv6 ports | NOT TESTED | IPv6 rules installed, but no controlled external IPv6 listener was exercised. |
| Existing established connection | NOT TESTED | Existing verifier has no pre-guard connection experiment. |
| Guard-variable tampering | PARTIAL | Runtime container was started with altered former variables; fixed policy log/rules remained fixed. Full probe suite did not run. |
| Required internal/private connectivity | PASS | Private ranges are explicitly present in the installed chains; Mailpit connectivity succeeded. Database/service endpoint was not separately probed. |
| Missing firewall tools | NOT TESTED | No disposable image without iptables was created. |
| Rule-installation failure | NOT TESTED | No failure-injection runtime was performed. |
| DNS failure | NOT TESTED | No DNS-failure injection was performed. |
| IPv6 enforcement unavailable | PARTIAL | Original missing-IPv6-address branch was removed; unavailable `ip6tables` branch remains fail-closed by source inspection, not runtime injection. |

## Verifier limitations

The verifier creates its listener on a separate Docker network, producing a
destination in `172.16.0.0/12`. The guard intentionally returns for that entire
private range. Consequently, those probes cannot represent external SMTP
destinations and would not validate default-deny behavior.

The verifier also attaches the listener network after the guarded container has
started and does not implement established-connection or firewall-failure
injection scenarios.

## Cleanup

The uniquely named disposable J.3 containers and networks were removed. A
follow-up Docker listing found no remaining `smtp_guard_j3*` or
`smtp_guard_verify*` resources. Existing ForumPlatform resources were not
restarted, recreated, removed, or modified.

## Remaining work before PASS

- Replace the verifier’s private-range listener with a genuinely controlled
  destination outside the guard’s internal allowlist, or use a documented
  isolated network topology that makes the distinction valid.
- Add bounded established-connection and failure-injection tests.
- Execute controlled IPv4 and IPv6 external probes and capture their rule and
  connection evidence.

The guard is not yet runtime-accepted for the full required policy.
