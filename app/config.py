import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(name, default=False):
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'instance' / 'openauction.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Site
    SITE_NAME = os.environ.get("SITE_NAME", "OpenAuction")
    SITE_URL = os.environ.get("SITE_URL", "http://localhost:5000")
    TIMEZONE = os.environ.get("TIMEZONE", "America/Chicago")  # for displaying timestamps
    DEFAULT_TAX_RATE = os.environ.get("DEFAULT_TAX_RATE", "8.25")  # percent

    # Email (receipts). If MAIL_HOST is empty, emails are written to OUTBOX_DIR.
    MAIL_HOST = os.environ.get("MAIL_HOST", "")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
    MAIL_USE_TLS = _bool("MAIL_USE_TLS", True)
    MAIL_USE_SSL = _bool("MAIL_USE_SSL", False)
    MAIL_TIMEOUT = int(os.environ.get("MAIL_TIMEOUT", "8"))  # seconds; keeps checkout moving if SMTP is slow
    MAIL_FROM = os.environ.get("MAIL_FROM", "receipts@localhost")
    OUTBOX_DIR = os.environ.get("OUTBOX_DIR", str(BASE_DIR / "instance" / "outbox"))

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", False)
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    WTF_CSRF_ENABLED = False
    MAIL_HOST = ""
