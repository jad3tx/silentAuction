#!/usr/bin/env bash
# Runs ON THE SERVER as the deploy user (GitHub Actions calls it over SSH).
set -euo pipefail
cd /opt/openauction
BRANCH="${1:-main}"
echo "==> Updating code ($BRANCH)"
git fetch -q origin "$BRANCH"
git reset -q --hard "origin/$BRANCH"
echo "==> Installing requirements"
.venv/bin/pip install -q -r requirements.txt
echo "==> Backing up database"
if [[ -f /var/lib/openauction/openauction.db ]]; then
  sqlite3 /var/lib/openauction/openauction.db ".backup /var/backups/openauction/pre-deploy-$(date +%Y%m%d-%H%M%S).db"
fi
echo "==> Migrating database"
OPENAUCTION_ENV_FILE=/etc/openauction/app.env FLASK_APP=wsgi.py .venv/bin/flask db upgrade
echo "==> Restarting"
sudo /usr/bin/systemctl restart openauction
sleep 2
sudo /usr/bin/systemctl is-active openauction
# Health check through nginx, the same path real visitors take.
SITE_URL="$(grep -m1 '^SITE_URL=' /etc/openauction/app.env | cut -d= -f2-)"
HOST="${SITE_URL#*://}"; SCHEME="${SITE_URL%%://*}"; PORT=$([[ "$SCHEME" == https ]] && echo 443 || echo 80)
curl -fsS --retry 3 --retry-delay 2 --resolve "$HOST:$PORT:127.0.0.1" "$SITE_URL/healthz" && echo
echo "==> Deployed $(git rev-parse --short HEAD)"
