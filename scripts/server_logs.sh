#!/usr/bin/env bash
# Tail the app's logs on the server.
source "$(dirname "$0")/_common.sh"
load_secrets
ssh -t -i "$DEPLOY_SSH_KEY" -p "$VPS_SSH_PORT" -o IdentitiesOnly=yes "$DEPLOY_USER@$VPS_HOST" \
  'journalctl -u openauction -n 100 -f'
