#!/usr/bin/env bash
# Turn off SSH password logins on the VPS (key logins only). Run from your computer.
# Refuses to continue unless key login already works, so you can't lock yourself out.
source "$(dirname "$0")/_common.sh"
load_secrets

info "Checking that key logins work before turning passwords off"
ssh_deploy true || die "Deploy key login doesn't work. Not changing anything."
ssh -p "$VPS_SSH_PORT" -o BatchMode=yes -o PasswordAuthentication=no "$VPS_ROOT_USER@$VPS_HOST" true \
  || die "Can't log in as $VPS_ROOT_USER with your key (ADMIN_SSH_PUBKEY). Fix that first, or you could lose root access."

info "Disabling password authentication"
ssh -p "$VPS_SSH_PORT" -o BatchMode=yes "$VPS_ROOT_USER@$VPS_HOST" 'bash -s' <<'REMOTE'
set -euo pipefail
cat > /etc/ssh/sshd_config.d/00-openauction-hardening.conf <<CONF
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
CONF
sshd -t
systemctl reload ssh 2>/dev/null || systemctl reload sshd
echo "    sshd reloaded: key-only logins"
REMOTE

info "Re-checking key login"
ssh_deploy true && echo "    OK"
