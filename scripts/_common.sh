# Shared helpers for the OpenAuction ops scripts. Sourced, not run.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SECRETS_FILE="${SECRETS_FILE:-$ROOT_DIR/secrets.env}"

die() { echo "ERROR: $*" >&2; exit 1; }
info() { echo "==> $*"; }

load_secrets() {
  [[ -f "$SECRETS_FILE" ]] || die "No $SECRETS_FILE. Run: cp secrets.env.example secrets.env && chmod 600 secrets.env, then fill it in."
  if [[ "$(uname)" != MINGW* ]]; then
    perms=$(stat -c %a "$SECRETS_FILE" 2>/dev/null || stat -f %Lp "$SECRETS_FILE")
    [[ "$perms" == "600" || "$perms" == "400" ]] || echo "WARNING: $SECRETS_FILE is mode $perms; run chmod 600 on it." >&2
  fi
  # Parse KEY=VALUE lines literally (no shell evaluation), so passwords may contain
  # any characters. Comments must be on their own lines. Optional surrounding quotes are removed.
  local line key value
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ "$line" =~ ^[[:space:]]*(#|$) ]] && continue
    [[ "$line" == *=* ]] || continue
    key="${line%%=*}"; key="${key//[[:space:]]/}"
    value="${line#*=}"
    if [[ "$value" =~ ^\"(.*)\"$ || "$value" =~ ^\'(.*)\'$ ]]; then value="${BASH_REMATCH[1]}"; fi
    [[ "$key" =~ ^[A-Z_][A-Z0-9_]*$ ]] || die "Bad line in secrets.env: $key"
    printf -v "$key" '%s' "$value"; export "$key"
  done < "$SECRETS_FILE"
  : "${VPS_SSH_PORT:=22}" "${VPS_ROOT_USER:=root}" "${DEPLOY_USER:=deploy}" "${GIT_BRANCH:=main}"
  DEPLOY_SSH_KEY="${DEPLOY_SSH_KEY/#\~/$HOME}"
  ADMIN_SSH_PUBKEY="${ADMIN_SSH_PUBKEY:-}"; ADMIN_SSH_PUBKEY="${ADMIN_SSH_PUBKEY/#\~/$HOME}"
  [[ -n "${VPS_HOST:-}" ]] || die "VPS_HOST is empty in $SECRETS_FILE"
}

# Set KEY=VALUE in secrets.env (used to save generated values like SECRET_KEY).
save_secret() {
  local key="$1" value="$2" tmp
  tmp="$(mktemp)"
  if grep -qE "^${key}=" "$SECRETS_FILE"; then
    awk -v k="$key" -v v="$value" 'BEGIN{FS=OFS="="} $1==k {print k "=" v; next} {print}' "$SECRETS_FILE" > "$tmp"
  else
    cat "$SECRETS_FILE" > "$tmp"; echo "${key}=${value}" >> "$tmp"
  fi
  cat "$tmp" > "$SECRETS_FILE"; rm -f "$tmp"
}

ssh_deploy() {
  ssh -i "$DEPLOY_SSH_KEY" -p "$VPS_SSH_PORT" -o IdentitiesOnly=yes "$DEPLOY_USER@$VPS_HOST" "$@"
}

ssh_root() {
  ssh -p "$VPS_SSH_PORT" "$VPS_ROOT_USER@$VPS_HOST" "$@"
}

# The app's runtime environment file, built from secrets.env.
render_app_env() {
  cat <<EOF
# Managed by scripts/push_secrets.sh – edit secrets.env locally and re-run it.
SECRET_KEY=${SECRET_KEY}
SITE_NAME=${SITE_NAME:-OpenAuction}
SITE_URL=${SITE_SCHEME:-https}://${DOMAIN:-$VPS_HOST}
TIMEZONE=${TIMEZONE:-America/Chicago}
DEFAULT_TAX_RATE=${DEFAULT_TAX_RATE:-8.25}
DATABASE_URL=sqlite:////var/lib/openauction/openauction.db
SESSION_COOKIE_SECURE=${COOKIE_SECURE:-false}
MAIL_HOST=${MAIL_HOST:-}
MAIL_PORT=${MAIL_PORT:-587}
MAIL_USE_TLS=${MAIL_USE_TLS:-true}
MAIL_USE_SSL=${MAIL_USE_SSL:-false}
MAIL_USERNAME=${MAIL_USERNAME:-}
MAIL_PASSWORD=${MAIL_PASSWORD:-}
MAIL_FROM=${MAIL_FROM:-receipts@${DOMAIN:-localhost}}
MAIL_TIMEOUT=${MAIL_TIMEOUT:-8}
OUTBOX_DIR=/var/lib/openauction/outbox
EOF
}
