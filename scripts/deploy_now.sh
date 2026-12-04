#!/usr/bin/env bash
# Deploy the latest pushed code right now, without waiting for GitHub Actions.
source "$(dirname "$0")/_common.sh"
load_secrets
ssh_deploy "/opt/openauction/deploy/deploy.sh $GIT_BRANCH"
