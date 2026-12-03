#!/usr/bin/env bash
# harness-in-vm task 11 (R11.4), hypothesis H1: does this VM reach the AI, git
# and npm endpoints, or does the host resolver sinkhole them?
#
# Read-only by construction: the probe resolves, connects and prints. It never
# edits the resolver configuration, the hosts file or the routing table, and it
# always exits 0 so its output can be pasted into the measurement document.
#
# Output, one line per host:
#   <host> <resolved|unresolved|sinkholed> <ip|-> <http-code|none>

set -u

TIMEOUT=5
HOSTS=(api.anthropic.com api.openai.com github.com registry.npmjs.org)

resolve_ip() {
  local host="$1"
  if command -v getent >/dev/null 2>&1; then
    getent ahosts "$host" 2>/dev/null | awk 'NR == 1 { print $1 }'
    return 0
  fi
  # No getent (e.g. Git Bash): curl's own resolver answers the same question,
  # and `%{remote_ip}` is filled even when the connection itself fails.
  curl -s -o /dev/null -m "$TIMEOUT" -w '%{remote_ip}' "https://$host/" 2>/dev/null
}

http_code() {
  local host="$1" code
  code="$(curl -sS -I -o /dev/null -m "$TIMEOUT" -w '%{http_code}' "https://$host/" 2>/dev/null || true)"
  case "$code" in
    ''|000) printf 'none' ;;
    *) printf '%s' "$code" ;;
  esac
}

is_sinkhole() {
  case "$1" in
    0.0.0.0|127.*|::1|::ffff:127.*|::ffff:0.0.0.0) return 0 ;;
    *) return 1 ;;
  esac
}

for host in "${HOSTS[@]}"; do
  ip="$(resolve_ip "$host")"
  if [ -z "$ip" ]; then
    state=unresolved
    shown=-
  else
    shown="$ip"
    if is_sinkhole "$ip"; then
      state=sinkholed
    else
      state=resolved
    fi
  fi
  printf '%s %s %s %s\n' "$host" "$state" "$shown" "$(http_code "$host")"
done

exit 0
