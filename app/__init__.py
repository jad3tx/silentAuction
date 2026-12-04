import os

from pathlib import Path

from flask import Flask, redirect, url_for
from flask_login import current_user

from .envfile import load_env_files

load_env_files()  # must run before Config reads os.environ

from .config import Config  # noqa: E402
from .extensions import csrf, db, login_manager, migrate  # noqa: E402
from .money import fmt_money, fmt_rate  # noqa: E402


def create_app(config_class=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class or Config)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    if os.environ.get("OPENAUCTION_ENV_FILE") and app.config["SECRET_KEY"] == "dev-only-change-me":
        # On the server (systemd sets OPENAUCTION_ENV_FILE) never run with the dev key.
        raise RuntimeError("SECRET_KEY is not set: /etc/openauction/app.env is missing or unreadable.")

    # Behind nginx: trust its X-Forwarded-* headers so url_for(_external=True) builds https:// links.
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    _configure_sqlite(app)
    migrate.init_app(app, db, render_as_batch=True)
    login_manager.init_app(app)
    csrf.init_app(app)

    from . import models  # noqa: F401
    from .auth import bp as auth_bp
    from .closeout import bp as closeout_bp
    from .events import bp as events_bp
    from .digital import bp as digital_bp
    from .reports import bp as reports_bp
    from .reports import set_superuser

    app.register_blueprint(auth_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(closeout_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(digital_bp)
    app.cli.add_command(set_superuser)

    app.jinja_env.filters["money"] = fmt_money
    app.jinja_env.filters["rate"] = fmt_rate

    from datetime import timezone as _tz
    from zoneinfo import ZoneInfo

    local_tz = ZoneInfo(app.config["TIMEZONE"])

    def to_local(dt):
        """Stored timestamps are naive UTC; show them in the site's time zone."""
        if dt is None:
            return None
        return dt.replace(tzinfo=_tz.utc).astimezone(local_tz)

    app.jinja_env.filters["local"] = to_local

    def zip_labels(values, labels, notes=None, note_fmt="{}"):
        """Chart data: values + labels (+ optional per-bar note) -> [{label, value, note}]."""
        out = []
        for i, (v, lab) in enumerate(zip(values, labels)):
            row = {"label": str(lab), "value": v or 0}
            if notes is not None and notes[i] is not None:
                row["note"] = note_fmt.format(notes[i])
            out.append(row)
        return out

    app.jinja_env.filters["zip_labels"] = zip_labels

    @app.context_processor
    def inject_site():
        return {"site_name": app.config["SITE_NAME"]}

    @app.route("/")
    def index():
        if current_user.is_authenticated:
            return redirect(url_for("events.dashboard"))
        return redirect(url_for("auth.login"))

    @app.route("/healthz")
    def healthz():
        return {"ok": True}

    @app.cli.command("init-db")
    def init_db():
        """Create tables (dev convenience; production uses `flask db upgrade`)."""
        db.create_all()
        print("Database initialized.")

    from .demo import seed_demo

    app.cli.add_command(seed_demo)

    return app


def _configure_sqlite(app):
    """WAL mode + busy timeout so several gunicorn workers can write safely."""
    if not app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        return
    from sqlalchemy import event as sa_event

    with app.app_context():
        engine = db.engine

        @sa_event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
