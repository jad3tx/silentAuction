#!/usr/bin/env bash
# Sync secrets.env to where they're needed. Run from your computer whenever you change secrets.env.
#   1. /etc/openauction/app.env on the server (then restarts the app)
#   2. GitHub Actions secrets used by .github/workflows/deploy.yml (needs the `gh` CLI, logged in)
source "$(dirname "$0")/_common.sh"
load_secrets

if [[ -z "${SECRET_KEY:-}" ]]; then
  # openssl ships with Git Bash, WSL, macOS and Linux (python3 may not exist on Windows).
  SECRET_KEY="$(openssl rand -base64 48 | tr -d '\n/+=' | cut -c1-64)"
  save_secret SECRET_KEY "$SECRET_KEY"
  info "Generated SECRET_KEY and saved it to secrets.env"
fi

# Only mark cookies Secure if HTTPS actually works, otherwise logins would silently break.
if curl -fsS --max-time 10 "https://$DOMAIN/healthz" >/dev/null 2>&1; then
  export COOKIE_SECURE=true SITE_SCHEME=https
else
  export COOKIE_SECURE=false SITE_SCHEME=http
  echo "NOTE: https://$DOMAIN isn't reachable yet; configuring for plain HTTP. Re-run this script once HTTPS works."
fi

info "Writing /etc/openauction/app.env on $VPS_HOST"
render_app_env | ssh_deploy 'umask 077 && cat > /etc/openauction/app.env.new && mv /etc/openauction/app.env.new /etc/openauction/app.env'
ssh_deploy 'sudo /usr/bin/systemctl restart openauction && sleep 1 && sudo /usr/bin/systemctl is-active openauction'

if command -v gh >/dev/null; then
  info "Setting GitHub Actions secrets on ${GITHUB_REPO}"
  gh secret set VPS_HOST -R "$GITHUB_REPO" -b "$VPS_HOST"
  gh secret set VPS_SSH_PORT -R "$GITHUB_REPO" -b "$VPS_SSH_PORT"
  gh secret set DEPLOY_USER -R "$GITHUB_REPO" -b "$DEPLOY_USER"
  gh secret set DEPLOY_SSH_KEY -R "$GITHUB_REPO" < "$DEPLOY_SSH_KEY"
  ssh-keyscan -p "$VPS_SSH_PORT" -H "$VPS_HOST" 2>/dev/null | gh secret set VPS_KNOWN_HOSTS -R "$GITHUB_REPO"
  echo "    Done. Pushes to $GIT_BRANCH will now deploy automatically."
else
  echo "WARNING: GitHub CLI (gh) not found. Install it (https://cli.github.com), run 'gh auth login', then re-run this script."
  echo "         Or add these repository secrets by hand: VPS_HOST, VPS_SSH_PORT, DEPLOY_USER,"
  echo "         DEPLOY_SSH_KEY (contents of $DEPLOY_SSH_KEY), VPS_KNOWN_HOSTS (output of ssh-keyscan -H $VPS_HOST)."
fi
