import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

from flask import current_app, render_template


def send_email(to, subject, text_body, html_body=None):
    """Send via SMTP if MAIL_HOST is configured, otherwise write a .eml file to OUTBOX_DIR.

    Raises on failure so callers can record the error.
    """
    cfg = current_app.config
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["MAIL_FROM"]
    msg["To"] = to
    msg["Message-ID"] = make_msgid()
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    if not cfg.get("MAIL_HOST"):
        outbox = Path(cfg["OUTBOX_DIR"])
        outbox.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        path = outbox / f"{stamp}.eml"
        path.write_bytes(bytes(msg))
        current_app.logger.info("MAIL_HOST not set; wrote email to %s", path)
        return

    if cfg["MAIL_USE_SSL"]:
        server = smtplib.SMTP_SSL(cfg["MAIL_HOST"], cfg["MAIL_PORT"], context=ssl.create_default_context(), timeout=current_app.config.get("MAIL_TIMEOUT", 8))
    else:
        server = smtplib.SMTP(cfg["MAIL_HOST"], cfg["MAIL_PORT"], timeout=current_app.config.get("MAIL_TIMEOUT", 8))
    try:
        if cfg["MAIL_USE_TLS"] and not cfg["MAIL_USE_SSL"]:
            server.starttls(context=ssl.create_default_context())
        if cfg["MAIL_USERNAME"]:
            server.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
        server.send_message(msg)
    finally:
        server.quit()


def send_receipt(payment):
    """Email a receipt for a payment. Returns (ok, error_message)."""
    event = payment.event
    to = payment.receipt_email or payment.member.user.email
    ctx = dict(payment=payment, event=event, member=payment.member)
    subject = f"Your receipt from {event.display_org} – {payment.receipt_number}"
    try:
        send_email(
            to,
            subject,
            render_template("email/receipt.txt", **ctx),
            render_template("email/receipt.html", **ctx),
        )
        return True, None
    except Exception as e:  # noqa: BLE001 - surface any SMTP problem to the volunteer
        current_app.logger.exception("Receipt email failed")
        return False, str(e)[:480]
