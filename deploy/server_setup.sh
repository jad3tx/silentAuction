#!/usr/bin/env bash
# First-time provisioning of a VPS for OpenAuction. Runs ON THE SERVER as root.
# Supports AlmaLinux / Rocky / RHEL 9+ and Ubuntu / Debian. Safe to re-run.
#
# Run it straight on the server (simplest):
#   curl -fsSLo setup.sh https://raw.githubusercontent.com/jad3tx/silentAuction/main/deploy/server_setup.sh
#   DOMAIN=auction.example.com LETSENCRYPT_EMAIL=you@example.com bash setup.sh
# It creates its own deploy key and prints the GitHub Actions secrets to add at the end.
#
# Optional variables: GITHUB_REPO GIT_BRANCH DEPLOY_USER APP_PORT DEPLOY_PUBKEY ADMIN_PUBKEY
# (scripts/bootstrap_server.sh passes these when run from a laptop instead.)
set -euo pipefail

APP=openauction
APP_DIR=/opt/$APP
DATA_DIR=/var/lib/$APP
ETC_DIR=/etc/$APP
: "${DEPLOY_USER:=deploy}" "${GIT_BRANCH:=main}" "${APP_PORT:=8017}" "${GITHUB_REPO:=jad3tx/silentAuction}"
KEY_DIR=/root/openauction-deploy-key
[[ $EUID -eq 0 ]] || { echo "Run as root (or with sudo)"; exit 1; }
[[ -n "${DOMAIN:-}" ]] || { echo "DOMAIN missing: OpenAuction needs its own (sub)domain so it never takes over other sites on this server."; exit 1; }
[[ "$APP_PORT" =~ ^[0-9]+$ ]] || { echo "APP_PORT must be a number"; exit 1; }

# ---------------------------------------------------------------- OS detection
. /etc/os-release
case " ${ID:-} ${ID_LIKE:-} " in
  *" rhel "*|*" fedora "*|*" centos "*|*" almalinux "*|*" rocky "*) OS_FAMILY=rhel ;;
  *" debian "*|*" ubuntu "*) OS_FAMILY=debian ;;
  *) echo "Unsupported OS: ${PRETTY_NAME:-unknown}. Use AlmaLinux/Rocky/RHEL 9+ or Ubuntu/Debian."; exit 1 ;;
esac
echo "==> Detected ${PRETTY_NAME} (${OS_FAMILY} family)"

if [[ "$OS_FAMILY" == rhel ]]; then
  NGINX_CONF=/etc/nginx/conf.d/$APP.conf
  PYTHON=python3.12
else
  NGINX_CONF=/etc/nginx/sites-available/$APP
  PYTHON=python3
fi

# Refuse to grab a port something else (e.g. another app on this VPS) already uses.
if ss -ltnH "sport = :$APP_PORT" 2>/dev/null | grep -q . && ! systemctl is-active --quiet $APP; then
  echo "Port $APP_PORT is already in use by another program. Set APP_PORT to a free port in secrets.env."; exit 1
fi

# ---------------------------------------------------------------- packages
echo "==> Installing packages (this can take a few minutes)"
if [[ "$OS_FAMILY" == rhel ]]; then
  dnf -y -q install epel-release
  dnf -y -q install python3.12 git nginx sqlite curl policycoreutils-python-utils tar iproute
  if [[ -n "${LETSENCRYPT_EMAIL:-}" ]]; then dnf -y -q install certbot python3-certbot-nginx; fi
else
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq python3 python3-venv python3-pip git nginx sqlite3 curl >/dev/null
  if [[ -n "${LETSENCRYPT_EMAIL:-}" ]]; then apt-get install -y -qq certbot python3-certbot-nginx >/dev/null; fi
fi
"$PYTHON" -c 'import sys; assert sys.version_info >= (3, 10), sys.version' \
  || { echo "$PYTHON is older than 3.10"; exit 1; }

# ---------------------------------------------------------------- users & keys
GENERATED_KEY=""
if [[ -z "${DEPLOY_PUBKEY:-}" ]]; then
  # Standalone mode: make the key GitHub Actions will use to log in as $DEPLOY_USER.
  if [[ ! -f "$KEY_DIR/id_ed25519" ]]; then
    install -d -m 700 "$KEY_DIR"
    ssh-keygen -q -t ed25519 -N "" -C "openauction-github-actions" -f "$KEY_DIR/id_ed25519"
  fi
  DEPLOY_PUBKEY="$(cat "$KEY_DIR/id_ed25519.pub")"
  GENERATED_KEY=1
fi
echo "==> Creating user '$DEPLOY_USER'"
id "$DEPLOY_USER" &>/dev/null || useradd --create-home --shell /bin/bash "$DEPLOY_USER"
install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "/home/$DEPLOY_USER/.ssh"
AK="/home/$DEPLOY_USER/.ssh/authorized_keys"
touch "$AK"
for key in "$DEPLOY_PUBKEY" "${ADMIN_PUBKEY:-}"; do
  if [[ -n "$key" ]] && ! grep -qxF "$key" "$AK"; then echo "$key" >> "$AK"; fi
done
chown "$DEPLOY_USER:$DEPLOY_USER" "$AK"; chmod 600 "$AK"
if [[ -n "${ADMIN_PUBKEY:-}" ]]; then
  install -d -m 700 /root/.ssh; touch /root/.ssh/authorized_keys; chmod 600 /root/.ssh/authorized_keys
  grep -qxF "$ADMIN_PUBKEY" /root/.ssh/authorized_keys || echo "$ADMIN_PUBKEY" >> /root/.ssh/authorized_keys
fi
# SELinux: make sure sshd may read the freshly created key files.
if command -v restorecon >/dev/null; then restorecon -R "/home/$DEPLOY_USER/.ssh" /root/.ssh 2>/dev/null || true; fi

# deploy may only restart/inspect this one service as root.
SYSTEMCTL="$(command -v systemctl)"
cat > /etc/sudoers.d/$APP <<EOF
$DEPLOY_USER ALL=(root) NOPASSWD: $SYSTEMCTL restart $APP, $SYSTEMCTL status $APP, $SYSTEMCTL is-active $APP
EOF
chmod 440 /etc/sudoers.d/$APP
visudo -cf /etc/sudoers.d/$APP >/dev/null

# ---------------------------------------------------------------- directories & config
echo "==> Directories"
install -d -m 750 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "$DATA_DIR" "$DATA_DIR/outbox" /var/backups/$APP "$ETC_DIR"
ENV_FILE="$ETC_DIR/app.env"
touch "$ENV_FILE"
chown "$DEPLOY_USER:$DEPLOY_USER" "$ENV_FILE"; chmod 600 "$ENV_FILE"

# Add KEY=VALUE only if the key isn't set yet (never overwrites your edits).
env_default() { grep -q "^$1=" "$ENV_FILE" || printf '%s=%s\n' "$1" "$2" >> "$ENV_FILE"; }
# Set KEY=VALUE, replacing any existing value.
env_set() {
  local tmp; tmp="$(mktemp)"
  grep -v "^$1=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$1" "$2" >> "$tmp"
  cat "$tmp" > "$ENV_FILE"; rm -f "$tmp"
}
env_default SECRET_KEY "$("$PYTHON" -c 'import secrets;print(secrets.token_urlsafe(48))')"
env_default DATABASE_URL "sqlite:///$DATA_DIR/$APP.db"
env_default SITE_NAME OpenAuction
env_default TIMEZONE America/Chicago
env_default DEFAULT_TAX_RATE 8.25
env_default OUTBOX_DIR "$DATA_DIR/outbox"
env_default MAIL_HOST ""
env_default MAIL_PORT 587
env_default MAIL_USE_TLS true
env_default MAIL_USE_SSL false
env_default MAIL_USERNAME ""
env_default MAIL_PASSWORD ""
env_default MAIL_FROM "receipts@$DOMAIN"
env_default MAIL_TIMEOUT 8
env_set SITE_URL "http://$DOMAIN"
env_default SESSION_COOKIE_SECURE false

# ---------------------------------------------------------------- code
echo "==> Code"
if [[ ! -d "$APP_DIR/.git" ]]; then
  install -d -o "$DEPLOY_USER" -g "$DEPLOY_USER" "$APP_DIR"
  sudo -u "$DEPLOY_USER" git clone -q --branch "$GIT_BRANCH" "https://github.com/$GITHUB_REPO.git" "$APP_DIR"
fi
sudo -u "$DEPLOY_USER" bash -c "cd $APP_DIR && git fetch -q origin $GIT_BRANCH && git reset -q --hard origin/$GIT_BRANCH"
sudo -u "$DEPLOY_USER" bash -c "cd $APP_DIR && { [[ -d .venv ]] || $PYTHON -m venv .venv; } && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements.txt"
sudo -u "$DEPLOY_USER" bash -c "cd $APP_DIR && OPENAUCTION_ENV_FILE=$ETC_DIR/app.env FLASK_APP=wsgi.py .venv/bin/flask db upgrade"

# ---------------------------------------------------------------- systemd
echo "==> systemd"
sed -e "s/__USER__/$DEPLOY_USER/g" -e "s/__PORT__/$APP_PORT/g" "$APP_DIR/deploy/openauction.service" > /etc/systemd/system/$APP.service
sed -e "s/__USER__/$DEPLOY_USER/g" "$APP_DIR/deploy/openauction-backup.service" > /etc/systemd/system/$APP-backup.service
cp "$APP_DIR/deploy/openauction-backup.timer" /etc/systemd/system/
if command -v restorecon >/dev/null; then restorecon /etc/systemd/system/$APP* 2>/dev/null || true; fi
systemctl daemon-reload
systemctl enable -q --now $APP-backup.timer
systemctl enable -q $APP
systemctl restart $APP

# ---------------------------------------------------------------- SELinux (Alma/RHEL)
if command -v getenforce >/dev/null && [[ "$(getenforce)" != "Disabled" ]]; then
  echo "==> SELinux: allowing nginx to proxy to the app"
  setsebool -P httpd_can_network_connect 1
fi

# ---------------------------------------------------------------- nginx
echo "==> nginx"
if [[ -f "$NGINX_CONF" ]] && grep -q "managed by Certbot" "$NGINX_CONF"; then
  echo "    Existing site config already has HTTPS from certbot; leaving it in place."
else
  sed -e "s/__SERVER_NAME__/$DOMAIN/g" -e "s/__PORT__/$APP_PORT/g" "$APP_DIR/deploy/nginx.conf" > "$NGINX_CONF"
fi
if [[ "$OS_FAMILY" == debian ]]; then ln -sf "$NGINX_CONF" /etc/nginx/sites-enabled/$APP; fi
if command -v restorecon >/dev/null; then restorecon "$NGINX_CONF" 2>/dev/null || true; fi
nginx -t
systemctl enable -q nginx
if systemctl is-active --quiet nginx; then systemctl reload nginx; else systemctl start nginx; fi

# ---------------------------------------------------------------- firewall
# Only ever ADDS http/https; never enables a firewall or removes existing rules.
if systemctl is-active --quiet firewalld; then
  echo "==> firewalld: opening http/https"
  firewall-cmd -q --permanent --add-service=http --add-service=https
  firewall-cmd -q --reload
elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  echo "==> ufw: opening http/https"
  ufw allow 'Nginx Full' >/dev/null
fi

# ---------------------------------------------------------------- HTTPS
if [[ -n "${LETSENCRYPT_EMAIL:-}" ]]; then
  echo "==> HTTPS certificate for $DOMAIN"
  if certbot --nginx --non-interactive --agree-tos --redirect -m "$LETSENCRYPT_EMAIL" -d "$DOMAIN"; then
    systemctl enable -q --now certbot-renew.timer 2>/dev/null || true   # RHEL; Debian's certbot.timer is automatic
  else
    echo "    certbot failed. Check that $DOMAIN's DNS A record points here and ports 80/443 are open"
    echo "    (also in the IONOS Cloud Panel firewall), then re-run bootstrap."
  fi
fi

# Secure cookies and https:// links only once HTTPS really works.
if [[ -d /etc/letsencrypt/live/$DOMAIN ]]; then
  env_set SITE_URL "https://$DOMAIN"; env_set SESSION_COOKIE_SECURE true
else
  env_set SITE_URL "http://$DOMAIN"; env_set SESSION_COOKIE_SECURE false
fi
systemctl restart $APP

# ---------------------------------------------------------------- check
echo "==> Health check through nginx:"
sleep 2
if [[ -d /etc/letsencrypt/live/$DOMAIN ]]; then
  curl -fsS --retry 3 --retry-delay 2 --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/healthz" && echo
else
  curl -fsS --retry 3 --retry-delay 2 -H "Host: $DOMAIN" http://127.0.0.1/healthz && echo
fi || echo "    Health check failed. See: journalctl -u $APP -n 50"

echo
echo "================================================================"
echo " OpenAuction is installed: $(grep -m1 '^SITE_URL=' "$ENV_FILE" | cut -d= -f2-)"
echo " Settings (email etc.): $ENV_FILE   then: systemctl restart $APP"
echo "================================================================"
if [[ -n "$GENERATED_KEY" ]]; then
  IP="$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}' || true)"
  # (|| true: under pipefail, awk exiting early makes sshd -T "fail" and set -e would abort here)
  PORT="$(sshd -T 2>/dev/null | awk '/^port /{print $2}' | head -1 || true)"; PORT="${PORT:-22}"
  cat <<SECRETS

To turn on automatic deploys, add these 5 secrets in GitHub:
  github.com/$GITHUB_REPO -> Settings -> Secrets and variables -> Actions -> New repository secret

  Name: VPS_HOST         Value: $IP
  Name: VPS_SSH_PORT     Value: $PORT
  Name: DEPLOY_USER      Value: $DEPLOY_USER
  Name: VPS_KNOWN_HOSTS  Value: everything between the dashed lines below
------------------------------------------------------------------
$(ssh-keyscan -p "$PORT" 127.0.0.1 2>/dev/null | sed "s/127\.0\.0\.1/$IP/")
------------------------------------------------------------------
  Name: DEPLOY_SSH_KEY   Value: everything between the dashed lines below, including BEGIN/END
------------------------------------------------------------------
$(cat "$KEY_DIR/id_ed25519")
------------------------------------------------------------------

Print the key again later:   cat $KEY_DIR/id_ed25519
Once the secrets are saved, remove it from the server:   rm -rf $KEY_DIR
SECRETS
fi
