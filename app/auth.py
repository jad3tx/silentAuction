from urllib.parse import urlparse

from email_validator import EmailNotValidError, validate_email
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

import secrets

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .extensions import db
from .mailer import send_email
from .models import User

TOKEN_AGES = {"reset": 2 * 3600, "invite": 30 * 24 * 3600}


def _serializer(kind):
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=f"openauction-{kind}")


def make_password_token(user, kind="reset"):
    # Including part of the current hash makes the link single-use: it dies once the password changes.
    return _serializer(kind).dumps({"u": user.id, "h": user.password_hash[-16:]})


def user_from_token(token, kind):
    try:
        data = _serializer(kind).loads(token, max_age=TOKEN_AGES[kind])
    except (SignatureExpired, BadSignature):
        return None
    user = db.session.get(User, data.get("u"))
    if user and user.password_hash[-16:] == data.get("h"):
        return user
    return None


def create_unclaimed_user(email, name, phone=None):
    """Account for a walk-in guest; they set their own password from an emailed link."""
    user = User(email=email, name=name, phone=phone or None)
    user.set_password(secrets.token_urlsafe(32))
    db.session.add(user)
    return user


def send_set_password_email(user, kind, event=None):
    link = url_for("auth.reset_password", kind=kind, token=make_password_token(user, kind), _external=True)
    site = current_app.config["SITE_NAME"]
    if kind == "invite":
        subject = f"Your {site} account" + (f" for {event.name}" if event else "")
        body = (f"Hi {user.name},\n\nYou've been registered"
                + (f" as bidder #{event_bidder_number(user, event)} for {event.name}" if event else "")
                + f" on {site}.\n\nSet a password to see your items and receipts:\n{link}\n\nThis link works for 30 days.\n")
    else:
        subject = f"Reset your {site} password"
        body = (f"Hi {user.name},\n\nUse this link to choose a new password (valid for 2 hours):\n{link}\n\n"
                "If you didn't ask for this, you can ignore this email.\n")
    send_email(user.email, subject, body)


def event_bidder_number(user, event):
    m = user.membership(event)
    return m.bidder_number if m else ""

bp = Blueprint("auth", __name__)


def normalize_email(raw):
    try:
        return validate_email(raw.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as e:
        raise ValueError(str(e))


def _safe_next(target):
    if target and urlparse(target).netloc == "" and target.startswith("/"):
        return target
    return url_for("events.dashboard")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("events.dashboard"))
    form = request.form
    if request.method == "POST":
        errors = []
        name = form.get("name", "").strip()
        phone = form.get("phone", "").strip()
        password = form.get("password", "")
        email = None
        try:
            email = normalize_email(form.get("email", ""))
        except ValueError as e:
            errors.append(f"Email: {e}")
        if not name:
            errors.append("Name is required.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if password != form.get("confirm", ""):
            errors.append("Passwords do not match.")
        if email and User.query.filter_by(email=email).first():
            errors.append("An account with that email already exists.")
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            user = User(email=email, name=name, phone=phone or None)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            flash("Welcome! Your account is ready.", "success")
            return redirect(_safe_next(request.args.get("next")))
    return render_template("auth/register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("events.dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(request.form.get("password", "")):
            login_user(user, remember=bool(request.form.get("remember")))
            return redirect(_safe_next(request.args.get("next")))
        flash("Incorrect email or password.", "error")
    return render_template("auth/login.html")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if name:
            current_user.name = name
        current_user.phone = request.form.get("phone", "").strip() or None
        new_pw = request.form.get("new_password", "")
        if new_pw:
            if not current_user.check_password(request.form.get("current_password", "")):
                flash("Current password is incorrect.", "error")
                return redirect(url_for("auth.account"))
            if len(new_pw) < 8:
                flash("New password must be at least 8 characters.", "error")
                return redirect(url_for("auth.account"))
            current_user.set_password(new_pw)
        db.session.commit()
        flash("Account updated.", "success")
        return redirect(url_for("auth.account"))
    return render_template("auth/account.html")


@bp.route("/forgot", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if user:
            try:
                send_set_password_email(user, "reset")
            except Exception:  # noqa: BLE001
                current_app.logger.exception("Password reset email failed")
        # Same message either way, so this page can't be used to discover who has an account.
        flash("If that email has an account, a reset link is on its way.", "info")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot.html")


@bp.route("/set-password/<kind>/<token>", methods=["GET", "POST"])
def reset_password(kind, token):
    if kind not in TOKEN_AGES:
        return redirect(url_for("auth.login"))
    user = user_from_token(token, kind)
    if not user:
        flash("That link has expired or was already used. Request a new one below.", "error")
        return redirect(url_for("auth.forgot_password"))
    if request.method == "POST":
        pw = request.form.get("password", "")
        if len(pw) < 8:
            flash("Password must be at least 8 characters.", "error")
        elif pw != request.form.get("confirm", ""):
            flash("Passwords do not match.", "error")
        else:
            user.set_password(pw)
            db.session.commit()
            login_user(user)
            flash("Password set. You're signed in.", "success")
            return redirect(url_for("events.dashboard"))
    return render_template("auth/set_password.html", user=user)
