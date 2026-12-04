# OpenAuction

A small, self-hosted web app for running charity **silent auctions**: from setup, through paper bid sheets, to a fast close-out and checkout.

## How an event works

1. **Set up.** Create an account, create an event, and add items (one at a time, or paste rows from a spreadsheet).
2. **Share.** Add people who have registered by email. Each person gets a role:
   - **Manager:** full control.
   - **Volunteer:** enters winners and runs checkout.
   - **Bidder:** gets a short **bidder number** for this event (101, 102, …).
3. **Print.** Print one bid sheet per item and a bidder list. Bidders write *bidder #, name, amount* on the sheets during the event.
   Guests without an account can be registered at the door from **Register bidder**: name and email in, bidder number out. They get an email link to set a password.
4. **Close bidding.** At closing time the manager clicks **Close bidding** and the sheets are collected.
5. **Enter winners.** Several volunteers can work at once, typing *item #, bidder #, amount* into a keyboard-fast grid. The item title and bidder name appear as they type, and duplicates and typos are flagged. Rows with problems are kept on screen to fix and resave. Everything else is saved. Rows that haven't been saved yet are kept in the browser, so a Wi-Fi drop doesn't lose them.
6. **Checkout.** A bidder gives their number (or their name), and the screen shows every item they won with subtotal, tax, and total. The volunteer records how they paid (cash, check, card, or other, plus an optional reference) and the receipt is **emailed** to the bidder. A "waiting to pay" list shows who still owes. Two stations can never charge the same items twice.
7. **Pickup.** At the pickup table, a volunteer looks up the bidder and sees a large **PAID** / **NOT PAID** banner with the item list, then checks items off as they're handed over. Unpaid items can't be released. A "paid, not collected" list shows what's left at the end of the night.
8. **Digital bidding (optional, per event).** In an event's Settings, switch from paper bid sheets to **Digital (QR codes)**:
   - **QR cards:** print a card for each item, plus a "join" poster for the entrance.
   - **Phone bidding:** guests scan an item's code and bid from their phone. Anyone not registered yet signs up on the spot and gets a bidder number right away.
   - **Bid rules:** a bid must beat the current one by the item's minimum raise ($5 if none is set), two bids can never tie, and bidding stops automatically at the close time.
   - **Table TVs:** each table can show a live screen of its items' current bids and bidder numbers, with a countdown and a QR code to bid. Open the secret link from **Items → Table TVs** on any TV browser.
   - **Winners:** when you click **Close bidding**, each item's highest bid becomes its winning bid automatically. Checkout and pickup work exactly as before.
9. **Analytics.** Each event's managers get an **Analytics** tab with these numbers:
   - **Money:** winning bids, collected, still owed, and tax.
   - **Sales:** sell-through, the average and median winning bid, and how bids compare with fair market value.
   - **Checkout pace:** how quickly payments came in after bidding closed.
   - **Rankings:** results by table, top items, top bidders, donors, and unsold items.
   - **Export:** an item-level CSV.

   **Super users** also get a **Reports** page covering every event on the site. It has date and organization filters, a per-event comparison, repeat bidders, top donors, tax-free days used per organization each year, and a CSV export.
10. **Payments and results.** These pages show totals by payment method, tax collected, items with no winner, and won-but-unpaid items. Managers can void a payment that was recorded by mistake.

### Sales tax

Each event has its own **tax rate** (default 8.25%: Texas 6.25% state plus up to 2% local) and a **tax-free day** switch. Tax is worked out at checkout and saved on each payment, along with the items it covered, so changing settings, editing items, or voiding a payment later never changes past receipts.

Receipts list the estimated fair market value of goods received and the amount paid above it, which may be tax-deductible. This is the written disclosure the IRS expects for charity purchases over $75. Fill in each item's **value** for this to work.

## Stack

- Flask 3, SQLAlchemy, Flask-Login, Flask-WTF (CSRF), Flask-Migrate
- SQLite in WAL mode (`DATABASE_URL` can point at Postgres if ever needed)
- gunicorn + nginx + systemd on an AlmaLinux/Rocky/RHEL 9+ or Ubuntu/Debian VPS (SELinux and firewalld handled), deployed by GitHub Actions over SSH
- Money is stored as integer cents and tax rates as basis points

## Run it locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export FLASK_APP=wsgi.py
flask db upgrade
flask seed-demo          # optional: a practice event (40 items, 30 bidders) for training volunteers
flask run --debug        # http://localhost:5000
pytest -q                # tests
```

Without SMTP settings, receipt emails are saved as `.eml` files in `instance/outbox/` instead of being sent.

## Deploying to your VPS

Everything secret lives in **`secrets.env`** on your own computer. It's gitignored and never committed. The scripts copy each value to where it's needed.

```
secrets.env (your laptop)
   ├── scripts/push_secrets.sh ──► GitHub Actions secrets (VPS host, deploy SSH key, known_hosts)
   └── scripts/push_secrets.sh ──► /etc/openauction/app.env on the VPS (SECRET_KEY, SMTP, …)
```

### One-time setup

1. **Push this code to GitHub.** The server clones it from there. The repo must be public; for a private repo, add a read-only deploy key on the server. Bootstrap checks this first.
2. **Point DNS.** Create an A record such as `auction.yourdomain.com` that points at the VPS IP. A domain is required, so OpenAuction never takes over another site on the server. Also open ports 80 and 443 in the IONOS Cloud Panel firewall if it's turned on.
3. **Fill in secrets:**
   ```bash
   cp secrets.env.example secrets.env && chmod 600 secrets.env
   # edit secrets.env: VPS_HOST, DOMAIN, LETSENCRYPT_EMAIL, MAIL_* …
   ```
   You also need your own SSH key (`ssh-keygen -t ed25519` if you don't have one) and the GitHub CLI logged in (`gh auth login`).
4. **Bootstrap the server:**
   ```bash
   ./scripts/bootstrap_server.sh
   ```
   This logs in as root (you type the root password one last time) and then:
   - creates a `deploy` user and a dedicated deploy SSH key
   - installs nginx, Python, the app, gunicorn (systemd), and a backup timer
   - gets a Let's Encrypt certificate
   - writes your secrets to the server and to GitHub
   - offers to **turn off SSH password logins** (it checks that key logins work first, so you can't lock yourself out)

   It adds its own nginx site and never touches other sites on the VPS (it never removes nginx's `default` site).

After that, **every push to `main` runs the tests and deploys automatically.** Each deploy takes a database backup and runs migrations.

### Making someone a super user

Super users can see analytics for every event and the cross-event **Reports** page. The account must already be registered on the site. On the server, as root:

```bash
cd /opt/openauction && sudo -u deploy OPENAUCTION_ENV_FILE=/etc/openauction/app.env FLASK_APP=wsgi.py \
  .venv/bin/flask set-superuser you@example.com          # add --off to remove
```

### Everyday commands

| Command | What it does |
|---|---|
| `./scripts/push_secrets.sh` | Re-sync after editing `secrets.env` (restarts the app) |
| `./scripts/deploy_now.sh` | Deploy immediately without waiting for GitHub Actions |
| `./scripts/server_logs.sh` | Tail the app's logs |
| `./scripts/harden_ssh.sh` | Turn off SSH password logins (if you skipped it during bootstrap) |

### On the server

| Path | Contents |
|---|---|
| `/opt/openauction` | Code and virtualenv (owned by `deploy`) |
| `/etc/openauction/app.env` | Runtime settings (mode 600) |
| `/var/lib/openauction/openauction.db` | Database |
| `/var/backups/openauction/` | Backups every 6 hours plus one before each deploy; kept for 30 days |

### Notes
- `deploy.sh` updates code, packages, and the database. If you change `deploy/openauction.service` or `deploy/nginx.conf`, re-run `./scripts/bootstrap_server.sh` to apply them. It's safe to re-run and keeps the certbot HTTPS settings.
- Backups stay on the VPS disk. After each event, download a copy: `scp -i ~/.ssh/openauction_deploy deploy@HOST:/var/backups/openauction/<latest>.db .`
- **Venue Wi-Fi:** bring a phone hotspot as a backup for the checkout and pickup laptops. The pages are small, so a hotspot is plenty.

## Roadmap ideas

- Card processing (Stripe Terminal or Square) instead of record-only payments
- "Send bills" email to every bidder as soon as entry finishes, so guests arrive at checkout knowing their total
- Per-table entry progress, and CSV export for the treasurer
- Split payments (two cards for one bidder)
- Support for the charity's limited tax-free days (track how many are used each year)
- Live view of bids being entered, and a bidder-facing "my items" page
