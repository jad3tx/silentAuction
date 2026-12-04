#!/usr/bin/env bash
# One-time server setup, run FROM YOUR OWN COMPUTER (macOS, Linux, or Git Bash/WSL on Windows).
#   ./scripts/bootstrap_server.sh
# Logs in as root (you type the root password, the last time you'll need it), then:
# creates the deploy user + keys, installs nginx/gunicorn/the app, gets HTTPS,
# then pushes your secrets and offers to turn off password logins.
source "$(dirname "$0")/_common.sh"
load_secrets

[[ -n "${GITHUB_REPO:-}" ]] || die "GITHUB_REPO is empty"
[[ -n "${DOMAIN:-}" ]] || die "DOMAIN is empty. Pick a subdomain (e.g. auction.yourdomain.com) and point its DNS A record at $VPS_HOST."

info "Checking that the server can download the code from github.com/$GITHUB_REPO ($GIT_BRANCH)"
GIT_TERMINAL_PROMPT=0 git ls-remote --exit-code --heads "https://github.com/$GITHUB_REPO.git" "$GIT_BRANCH" >/dev/null 2>&1 \
  || die "Can't read branch '$GIT_BRANCH' of https://github.com/$GITHUB_REPO anonymously. Push the code first, and make sure the repo is public (or see README: private repos)."

if command -v dig >/dev/null; then
  resolved="$(dig +short "$DOMAIN" A | tail -1)"
  [[ "$resolved" == "$VPS_HOST" ]] || echo "WARNING: $DOMAIN resolves to '${resolved:-nothing}', not $VPS_HOST. HTTPS setup will fail until DNS is right."
fi

if [[ ! -f "$DEPLOY_SSH_KEY" ]]; then
  info "Creating deploy key $DEPLOY_SSH_KEY"
  mkdir -p "$(dirname "$DEPLOY_SSH_KEY")"
  ssh-keygen -t ed25519 -N "" -C "openauction-deploy" -f "$DEPLOY_SSH_KEY" >/dev/null
fi
DEPLOY_PUBKEY="$(cat "$DEPLOY_SSH_KEY.pub")"
ADMIN_PUBKEY=""
if [[ -n "$ADMIN_SSH_PUBKEY" && -f "$ADMIN_SSH_PUBKEY" ]]; then
  ADMIN_PUBKEY="$(cat "$ADMIN_SSH_PUBKEY")"
else
  echo "WARNING: ADMIN_SSH_PUBKEY ($ADMIN_SSH_PUBKEY) not found. Create one with: ssh-keygen -t ed25519"
  echo "         Without it you won't be able to log in as root once passwords are disabled."
fi

info "Connecting to $VPS_ROOT_USER@$VPS_HOST (enter the root password if asked)"
env_args=""
for v in DEPLOY_USER DEPLOY_PUBKEY ADMIN_PUBKEY GITHUB_REPO GIT_BRANCH DOMAIN LETSENCRYPT_EMAIL APP_PORT; do
  env_args+=" $v=$(printf %q "${!v:-}")"
done
ssh -p "$VPS_SSH_PORT" -o StrictHostKeyChecking=accept-new "$VPS_ROOT_USER@$VPS_HOST" "env $env_args bash -s" \
  < "$ROOT_DIR/deploy/server_setup.sh"

info "Checking key login as $DEPLOY_USER"
ssh_deploy true || die "Key login as $DEPLOY_USER failed. Not continuing."
echo "    OK"

"$ROOT_DIR/scripts/push_secrets.sh"

echo
read -r -p "Turn off SSH password logins now (recommended)? [y/N] " yn
if [[ "$yn" =~ ^[Yy]$ ]]; then "$ROOT_DIR/scripts/harden_ssh.sh"; fi

echo
info "All done. Site: http${LETSENCRYPT_EMAIL:+s}://${DOMAIN:-$VPS_HOST}"
