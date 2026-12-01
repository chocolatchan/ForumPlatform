#!/bin/sh
# Per-container outbound SMTP guard.
#
# Installs narrow iptables/ip6tables OUTPUT rules inside the container's own
# network namespace, then drops CAP_NET_ADMIN before executing the application.
# No host-wide firewall configuration is changed.
#
# Protected environments: development, test
# Unprotected environments: staging, production (guard is skipped)
#
# Protected mode is a destination allowlist, not an SMTP-port blocklist. The
# constants below are intentionally not configurable through the environment.
set -eu

SMTP_GUARD_ALLOWED_HOST="mailpit"
SMTP_GUARD_ALLOWED_PORT="1025"
SMTP_GUARD_CHAIN="SMTP_EGRESS_GUARD"

log() {
    printf '%s\n' "smtp-egress-guard: $*" >&2
}

if [ "$#" -eq 0 ]; then
    log "refusing to start without an application command"
    exit 64
fi

drop_capability_and_exec() {
    # The rules persist after the capability is dropped. This prevents the
    # application process from modifying or removing its own egress guard.
    exec setpriv \
        --bounding-set=-net_admin \
        --inh-caps=-net_admin \
        --ambient-caps=-net_admin \
        -- "$@"
}

ENVIRONMENT="${ENVIRONMENT:-development}"

case "$ENVIRONMENT" in
    development|test)
        ;;
    staging|production)
        log "environment=$ENVIRONMENT is not protected; skipping SMTP egress rules"
        drop_capability_and_exec "$@"
        ;;
    *)
        log "unsupported ENVIRONMENT='$ENVIRONMENT'; refusing to guess a network policy"
        exit 78
        ;;
esac

if ! command -v iptables >/dev/null 2>&1; then
    log "iptables is not available; refusing to start unprotected"
    exit 69
fi

resolve_ipv4() {
    getent ahostsv4 "$1" 2>/dev/null | awk '{print $1}' | sort -u
}

resolve_ipv6() {
    getent ahostsv6 "$1" 2>/dev/null | awk '{print $1}' | sort -u
}

ALLOWED_IPV4="$(resolve_ipv4 "$SMTP_GUARD_ALLOWED_HOST" || true)"
ALLOWED_IPV6="$(resolve_ipv6 "$SMTP_GUARD_ALLOWED_HOST" || true)"

if [ -z "$ALLOWED_IPV4" ] && [ -z "$ALLOWED_IPV6" ]; then
    log "could not resolve allowed SMTP host '$SMTP_GUARD_ALLOWED_HOST'; refusing to start"
    exit 69
fi

install_rules() {
    ipt_bin="$1"
    allowed_ips="$2"
    family="$3"

    "$ipt_bin" -N "$SMTP_GUARD_CHAIN" 2>/dev/null || true
    "$ipt_bin" -F "$SMTP_GUARD_CHAIN"

    # Never interfere with loopback or DNS. Established traffic is not
    # blanket-allowed: an existing external SMTP connection must not survive
    # installation of this policy.
    "$ipt_bin" -A "$SMTP_GUARD_CHAIN" -o lo -j RETURN
    "$ipt_bin" -A "$SMTP_GUARD_CHAIN" -p udp --dport 53 -j RETURN
    "$ipt_bin" -A "$SMTP_GUARD_CHAIN" -p tcp --dport 53 -j RETURN

    # The only allowed SMTP route is the fixed Mailpit destination.
    for ip in $allowed_ips; do
        "$ipt_bin" -A "$SMTP_GUARD_CHAIN" \
            -p tcp -d "$ip" --dport "$SMTP_GUARD_ALLOWED_PORT" -j RETURN
    done

    # Preserve Docker bridge, service, database, and other private/internal
    # traffic. Established traffic is allowed only to internal destinations.
    if [ "$family" = "ipv4" ]; then
        networks="10.0.0.0/8 172.16.0.0/12 192.168.0.0/16"
    else
        # Docker IPv6 networks commonly use ULA; link-local is needed for
        # container-local gateways and neighbor-related traffic.
        networks="fc00::/7 fe80::/10"
    fi
    for network in $networks; do
        "$ipt_bin" -A "$SMTP_GUARD_CHAIN" -d "$network" -j RETURN
    done

    # Default deny: no external protocol can leave a protected sender. This
    # blocks SMTP on arbitrary ports and also blocks established external flows.
    # ip6tables does not accept the IPv4 reject type name, so let each family
    # select its native reject response.
    if [ "$family" = "ipv4" ]; then
        "$ipt_bin" -A "$SMTP_GUARD_CHAIN" -j REJECT --reject-with icmp-port-unreachable
    else
        "$ipt_bin" -A "$SMTP_GUARD_CHAIN" -j REJECT
    fi

    if ! "$ipt_bin" -C OUTPUT -j "$SMTP_GUARD_CHAIN" 2>/dev/null; then
        "$ipt_bin" -I OUTPUT 1 -j "$SMTP_GUARD_CHAIN"
    fi

    # Verify the private chain and its OUTPUT hook before application startup.
    "$ipt_bin" -L "$SMTP_GUARD_CHAIN" >/dev/null
    "$ipt_bin" -C OUTPUT -j "$SMTP_GUARD_CHAIN"
}

install_rules iptables "$ALLOWED_IPV4" ipv4

if command -v ip6tables >/dev/null 2>&1 && ip6tables -L OUTPUT >/dev/null 2>&1; then
    # An IPv4-only Mailpit endpoint is valid: install IPv6 default-deny with
    # no IPv6 SMTP exception. IPv6 firewall availability, not Mailpit AAAA
    # resolution, is the security precondition.
    install_rules ip6tables "$ALLOWED_IPV6" ipv6
elif [ -s /proc/net/if_inet6 ]; then
    log "IPv6 is present but ip6tables is unavailable; refusing to start"
    exit 69
else
    log "no IPv6 interface addresses detected; IPv6 SMTP blocking is not applicable"
fi

log "active for environment=$ENVIRONMENT; allowing ${SMTP_GUARD_ALLOWED_HOST}:${SMTP_GUARD_ALLOWED_PORT} and internal networks; denying all other egress"
drop_capability_and_exec "$@"
