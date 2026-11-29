#!/bin/bash
# Auto-deploy: pulls latest main branch and restarts services if anything changed.
# Runs as the service user via a systemd timer (see install-autodeploy.sh).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

log() { echo "[auto-deploy] $(date -Iseconds) $*"; }

# Fetch without touching the working tree
if ! git fetch origin main --quiet 2>&1; then
    log "ERROR: git fetch failed (no network?). Skipping."
    exit 1
fi

LOCAL=$(git rev-parse HEAD)
REMOTE=$(git rev-parse origin/main)

if [ "$LOCAL" = "$REMOTE" ]; then
    log "Up to date ($(git rev-parse --short HEAD))"
    exit 0
fi

log "New commits: $(git rev-parse --short "$LOCAL") -> $(git rev-parse --short "$REMOTE")"
log "Changes:"
git log --oneline "$LOCAL..$REMOTE"

# Pull — ff-only keeps us safe; if someone force-pushed or branches diverged
# this exits non-zero and the timer retries next cycle instead of clobbering.
git pull --ff-only origin main

# Update Python dependencies only when pyproject.toml or uv.lock changed
if git diff --name-only "$LOCAL" HEAD | grep -qE "^(pyproject\.toml|uv\.lock)$"; then
    log "Dependencies changed — updating..."
    if command -v uv &>/dev/null; then
        uv sync
    elif [ -f "$PROJECT_DIR/.venv/bin/pip" ]; then
        "$PROJECT_DIR/.venv/bin/pip" install -e . --quiet
    else
        log "WARNING: Neither uv nor .venv/bin/pip found — skipping dependency update."
    fi
fi

# Restart only units that are actually installed. Restart them one at a time
# so each command matches the NOPASSWD rules in install-autodeploy.sh.
SERVICES=(keramik)
TO_RESTART=()
for service in "${SERVICES[@]}"; do
    if systemctl list-unit-files "${service}.service" --no-pager 2>/dev/null \
        | grep -Fq "${service}.service"; then
        TO_RESTART+=("$service")
    fi
done

if [ ${#TO_RESTART[@]} -eq 0 ]; then
    log "WARNING: no Keramik systemd services found — nothing restarted"
else
    log "Restarting services: ${TO_RESTART[*]}"
    for service in "${TO_RESTART[@]}"; do
        sudo systemctl restart "$service"
    done
fi

log "Deploy complete. Now running: $(git rev-parse --short HEAD)"
