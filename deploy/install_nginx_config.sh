#!/bin/bash
# ==============================================================================
# Royal Libas Production Nginx Configuration Guarded Installer & Validator
# ==============================================================================
# Safe, reviewable installation path for deploying Nginx domain configuration.
#
# Threat Model & Deployment Safety Invariants:
# 1. Isolated Candidate Validation:
#    - Validates candidate syntax via an isolated staging configuration tree
#      (nginx -t -c $STAGE_DIR/nginx.conf) BEFORE touching the live file.
#    - Does NOT rely on naive '.stage' filenames (ignored by Nginx's *.conf wildcard).
#    - Does NOT place duplicate '*.conf' files in live conf.d (avoids conflicting
#      server_name / port binding warnings during validation).
# 2. Idempotent Skip:
#    - If candidate and live files are identical (cmp -s), exits cleanly (status 0)
#      without creating redundant backups or reloading Nginx.
# 3. Exact Single Backup:
#    - Never uses wildcards (such as .bak-*). Generates and verifies an exact
#      timestamped backup file: royal-libas-domain.conf.bak-<YYYYMMDDHHMMSS>.
# 4. Fail-Closed Atomic Replacement:
#    - Replaces live configuration ONLY after isolated candidate validation passes.
# 5. Immediate Safe Rollback:
#    - If post-replacement validation or service reload fails, immediately
#      restores strictly from the exact recorded backup and exits status 1.
# ==============================================================================
set -euo pipefail

CANDIDATE_PATH="${1:-${CANDIDATE_PATH:-/var/www/royal-libas-releases/current/deploy/nginx/royal-libas-domain.conf}}"
LIVE_PATH="${2:-${LIVE_PATH:-/etc/nginx/conf.d/royal-libas-domain.conf}}"
NGINX_CONF_PATH="${3:-${NGINX_CONF_PATH:-/etc/nginx/nginx.conf}}"

BACKUP_DIR="${BACKUP_DIR:-$(dirname "$LIVE_PATH")}"
NGINX_BIN="${NGINX_BIN:-nginx}"
SYSTEMCTL_BIN="${SYSTEMCTL_BIN:-systemctl}"
ALLOW_NON_ROOT_TEST="${ALLOW_NON_ROOT_TEST:-0}"

echo "========================================================================"
echo "Royal Libas Nginx Guarded Configuration Installer"
echo "Timestamp: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
echo "Candidate: $CANDIDATE_PATH"
echo "Live Path: $LIVE_PATH"
echo "========================================================================"

# ------------------------------------------------------------------------------
# 1. Enforce Root Privileges (Skipped only in isolated test harness)
# ------------------------------------------------------------------------------
if [ "$ALLOW_NON_ROOT_TEST" -ne 1 ]; then
  if [ "$(id -u)" -ne 0 ]; then
    echo "CRITICAL: This installer must be executed as root (UID 0)." >&2
    exit 1
  fi
fi

# ------------------------------------------------------------------------------
# 2. Verify Candidate File Exists and is Non-Empty
# ------------------------------------------------------------------------------
if [ ! -f "$CANDIDATE_PATH" ] || [ ! -s "$CANDIDATE_PATH" ]; then
  echo "CRITICAL: Candidate configuration '$CANDIDATE_PATH' is missing or empty. Aborting." >&2
  exit 1
fi

# ------------------------------------------------------------------------------
# 3. Idempotent Check: Skip if Candidate and Live are Identical
# ------------------------------------------------------------------------------
if [ -f "$LIVE_PATH" ] && cmp -s "$CANDIDATE_PATH" "$LIVE_PATH"; then
  echo "Notice: Candidate configuration is byte-for-byte identical to active live configuration."
  echo "No changes needed. Skipping backup creation, file replacement, and Nginx reload."
  exit 0
fi

# ------------------------------------------------------------------------------
# 4. Isolated Candidate Validation Tree (nginx -t -c $STAGE_DIR/nginx.conf)
# ------------------------------------------------------------------------------
STAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/nginx-candidate-stage.XXXXXXXX")"
cleanup_stage() {
  rm -rf "$STAGE_DIR"
}
trap cleanup_stage EXIT INT TERM

mkdir -p "$STAGE_DIR/conf.d"
LIVE_CONF_DIR="$(dirname "$LIVE_PATH")"
TARGET_BASENAME="$(basename "$LIVE_PATH")"

# Place candidate as the active target in the staging conf.d
cp -p "$CANDIDATE_PATH" "$STAGE_DIR/conf.d/$TARGET_BASENAME"

# Copy any OTHER existing *.conf files from live conf.d (e.g. royal-libas-test.conf)
# so the validation checks the candidate alongside any real coexisting vhosts
if [ -d "$LIVE_CONF_DIR" ]; then
  for f in "$LIVE_CONF_DIR"/*.conf; do
    if [ -f "$f" ] && [ "$(basename "$f")" != "$TARGET_BASENAME" ]; then
      cp -p "$f" "$STAGE_DIR/conf.d/"
    fi
  done
fi

# Prepare staging nginx.conf pointing to $STAGE_DIR/conf.d/*.conf
if [ -f "$NGINX_CONF_PATH" ]; then
  sed -E "s|include[[:space:]]+.*/conf\.d/.*\.conf;|include $STAGE_DIR/conf.d/*.conf;|" "$NGINX_CONF_PATH" > "$STAGE_DIR/nginx.conf"
else
  # Synthetic root configuration for test harnesses without /etc/nginx/nginx.conf
  cat <<EOF > "$STAGE_DIR/nginx.conf"
events { worker_connections 1024; }
http {
    include $STAGE_DIR/conf.d/*.conf;
}
EOF
fi

echo ">>> [Phase 1/4] Validating candidate configuration syntax in isolated staging tree..."
if ! "$NGINX_BIN" -t -c "$STAGE_DIR/nginx.conf"; then
  echo "CRITICAL: Candidate Nginx configuration syntax validation failed." >&2
  echo "Live configuration '$LIVE_PATH' was NOT modified. Aborting without reload." >&2
  exit 1
fi
echo "Candidate configuration syntax verified successfully."

# ------------------------------------------------------------------------------
# 5. Create Exact Timestamped Backup (No Wildcards)
# ------------------------------------------------------------------------------
EXACT_TIMESTAMP="$(date -u +%Y%m%d%H%M%S)"
EXACT_BACKUP_PATH="$BACKUP_DIR/${TARGET_BASENAME}.bak-${EXACT_TIMESTAMP}"

if [ -f "$LIVE_PATH" ]; then
  echo ">>> [Phase 2/4] Creating exact verified backup: $EXACT_BACKUP_PATH"
  mkdir -p "$BACKUP_DIR"
  cp -p "$LIVE_PATH" "$EXACT_BACKUP_PATH"
  if ! cmp -s "$LIVE_PATH" "$EXACT_BACKUP_PATH"; then
    echo "CRITICAL: Backup byte-for-byte verification failed. Aborting without modifying live configuration." >&2
    exit 1
  fi
fi

# ------------------------------------------------------------------------------
# 6. Apply Validated Candidate to Live Location & Post-Replacement Sanity Check
# ------------------------------------------------------------------------------
echo ">>> [Phase 3/4] Applying validated configuration to live path: $LIVE_PATH"
cp -p "$CANDIDATE_PATH" "$LIVE_PATH"

if ! "$NGINX_BIN" -t; then
  echo "CRITICAL: Live Nginx validation failed after candidate replacement!" >&2
  if [ -f "$EXACT_BACKUP_PATH" ]; then
    echo ">>> [Rollback] Restoring strictly from exact recorded backup: $EXACT_BACKUP_PATH" >&2
    cp -p "$EXACT_BACKUP_PATH" "$LIVE_PATH"
    "$NGINX_BIN" -t || true
    echo ">>> [Rollback] Live configuration restored to pre-installation state." >&2
  fi
  exit 1
fi

# ------------------------------------------------------------------------------
# 7. Execute Graceful Zero-Downtime Reload with Safe Rollback
# ------------------------------------------------------------------------------
echo ">>> [Phase 4/4] Executing zero-downtime graceful Nginx reload..."
if ! "$SYSTEMCTL_BIN" reload nginx; then
  echo "CRITICAL: 'systemctl reload nginx' failed!" >&2
  if [ -f "$EXACT_BACKUP_PATH" ]; then
    echo ">>> [Rollback] Restoring strictly from exact recorded backup: $EXACT_BACKUP_PATH" >&2
    cp -p "$EXACT_BACKUP_PATH" "$LIVE_PATH"
    "$SYSTEMCTL_BIN" reload nginx || true
    echo ">>> [Rollback] Live configuration restored and reload re-attempted." >&2
  fi
  exit 1
fi

echo "========================================================================"
echo "SUCCESS: Royal Libas Nginx configuration successfully updated and reloaded."
echo "Active Live File:       $LIVE_PATH"
echo "Exact Rollback Target:  $EXACT_BACKUP_PATH"
echo "Exact Rollback Command: sudo cp -p \"$EXACT_BACKUP_PATH\" \"$LIVE_PATH\" && sudo nginx -t && sudo systemctl reload nginx"
echo "========================================================================"
