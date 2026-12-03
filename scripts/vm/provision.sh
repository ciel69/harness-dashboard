#!/usr/bin/env bash
# harness-in-vm, task 11 (R11.2): prepare the VM for the harness stack.
#
# Run as root inside the VM, repeatedly: every step asks "is it already so?"
# before it acts, and the ingest token is created once and never printed.
# The script does not touch the resolver configuration, the hosts file or the
# routing table: network policy belongs to the owner, not to provisioning.
#
# usage: provision.sh <repo-root> [path-to-harness-watchdog.ps1]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${1:-}"
WATCHDOG_SCRIPT="${2:-}"

log() { printf 'provision: %s\n' "$*"; }
warn() { printf 'provision: WARN: %s\n' "$*" >&2; }
die() { printf 'provision: ERROR: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "must run as root: sudo bash scripts/vm/provision.sh <repo-root>"
[ -n "$REPO_ROOT" ] || die "usage: provision.sh <repo-root> [path-to-harness-watchdog.ps1]"
[ -d "$REPO_ROOT" ] || die "repository root not found: $REPO_ROOT"
REPO_ROOT="$(cd "$REPO_ROOT" && pwd)"
[ -f "$REPO_ROOT/ops/harness/compose.yaml" ] \
  || die "not the harness repository: $REPO_ROOT/ops/harness/compose.yaml is missing"

ORCA_HOME="${ORCA_HOME:-/home/orca}"
WATCHDOG_SCRIPT="${WATCHDOG_SCRIPT:-$ORCA_HOME/.config/opencode/scripts/harness-watchdog.ps1}"

UNITS=(harness-stack.service harness-stack.timer harness-presence.service harness-presence.timer)
for unit in "${UNITS[@]}"; do
  [ -f "$SCRIPT_DIR/$unit" ] || die "unit template missing: $SCRIPT_DIR/$unit"
done

if [ -f "$WATCHDOG_SCRIPT" ]; then
  log "presence tick command: pwsh -NoProfile -File $WATCHDOG_SCRIPT"
else
  warn "harness-watchdog.ps1 is not at $WATCHDOG_SCRIPT yet; copy it before the presence timer fires"
fi

# --- users and groups -----------------------------------------------------
# `ops` runs compose and is the only account in the `docker` group.
# `orca` runs the agents and the presence tick, and must never reach the daemon.
ensure_group() {
  local name="$1"
  if getent group "$name" >/dev/null 2>&1; then
    log "group $name exists"
  else
    groupadd "$name"
    log "group $name created"
  fi
}

ensure_user() {
  local name="$1"
  if id -u "$name" >/dev/null 2>&1; then
    log "user $name exists"
  else
    useradd --create-home --shell /bin/bash "$name"
    log "user $name created"
  fi
}

ensure_group ops
ensure_group orca
ensure_user ops
ensure_user orca

# --- Docker Engine (the VM's own daemon, never Docker Desktop) -------------
if command -v docker >/dev/null 2>&1; then
  log "docker already installed: $(docker --version)"
else
  log "installing Docker Engine with the official convenience script"
  curl -fsSL https://get.docker.com | sh
fi

have_systemd() {
  command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]
}

if have_systemd; then
  systemctl enable --now docker >/dev/null 2>&1 \
    || warn "could not enable docker.service; start it by hand and rerun"
else
  warn "systemd is not pid 1 here (WSL2 needs [boot] systemd=true): units are installed but not enabled"
fi

usermod -aG docker ops
if id -nG orca 2>/dev/null | tr ' ' '\n' | grep -qx docker; then
  gpasswd -d orca docker >/dev/null
  log "removed orca from the docker group"
fi

# --- source directories the mounts registry requires ----------------------
# The four non-optional read-only sources plus the repository root, owned by
# the user every reader runs as (ops/harness/mounts.json).
SOURCE_DIRS=(
  "$ORCA_HOME/.config/opencode/state"
  "$ORCA_HOME/.local/share/opencode"
  "$ORCA_HOME/.kiro/sessions"
  "$ORCA_HOME/.kiro/logs"
  "$ORCA_HOME/.claude/projects"
  "$ORCA_HOME/src"
)
for dir in "${SOURCE_DIRS[@]}"; do
  install -d -o orca -g orca -m 0755 "$dir"
done
log "source directories ready for the orca user: ${#SOURCE_DIRS[@]}"

# --- the ingest token file ------------------------------------------------
# 0640 root:orca, created once, value never printed. The value exists in this
# file and nowhere else; rerunning the script leaves an existing file alone.
ENV_FILE=/etc/harness/ingest.env
install -d -m 0750 -o root -g orca /etc/harness
if [ ! -f "$ENV_FILE" ]; then
  token="$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  [ -n "$token" ] || die "could not generate a token"
  (umask 0077; printf 'HARNESS_INGEST_TOKEN=%s\n' "$token" >"$ENV_FILE")
  unset token
  log "created $ENV_FILE (value not printed)"
else
  log "$ENV_FILE already exists; leaving it untouched"
fi
chown root:orca "$ENV_FILE"
chmod 0640 "$ENV_FILE"

# --- units ----------------------------------------------------------------
# The repository root and the watchdog path are baked in here, so the unit
# files in git stay machine-independent.
render_unit() {
  local name="$1" tmp
  tmp="$(mktemp)"
  sed -e "s|@REPO_ROOT@|$REPO_ROOT|g" \
      -e "s|@WATCHDOG_SCRIPT@|$WATCHDOG_SCRIPT|g" \
      "$SCRIPT_DIR/$name" >"$tmp"
  install -m 0644 -o root -g root "$tmp" "/etc/systemd/system/$name"
  rm -f "$tmp"
  log "installed /etc/systemd/system/$name"
}

for unit in "${UNITS[@]}"; do
  render_unit "$unit"
done

if have_systemd; then
  systemctl daemon-reload
  # Enabled, not started: the first start belongs to the next boot or to the
  # owner's `systemctl start harness-stack.timer harness-presence.timer`.
  systemctl enable harness-stack.service harness-stack.timer harness-presence.timer >/dev/null
  log "units enabled: harness-stack.service, harness-stack.timer, harness-presence.timer"
else
  warn "units are on disk but not enabled: rerun this script once systemd is pid 1"
fi

# --- self-check (R11.2) ---------------------------------------------------
# A non-zero exit here is the passing state. Run it again in the VM after
# docker is up, because a stopped daemon makes this check pass vacuously.
if sudo -u orca docker ps >/dev/null 2>&1; then
  die "orca can reach the docker daemon: it must not be in the docker group and the socket must stay closed to it"
fi
log "self-check passed: orca cannot reach the docker daemon"

log "done. Start the timers with: systemctl start harness-stack.timer harness-presence.timer"
