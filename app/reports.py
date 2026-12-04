"""Analytics pages: per event (managers + super users) and cross-event (super users)."""
from datetime import date
from types import SimpleNamespace

import click
from flask import Blueprint, Response, abort, render_template, request
from flask_login import current_user, login_required

from .analytics import (
    all_organizations, cross_event_csv, cross_event_report, event_analytics, event_items_csv, events_for_report,
)
from .extensions import db
from .models import Event, User

bp = Blueprint("reports", __name__)

# What a super user who isn't part of an event "is" for the event header/tabs.
OBSERVER = SimpleNamespace(can_manage=False, can_run_checkout=False, bidder_number=None, role="observer")


def _analytics_access(event_id):
    event = db.session.get(Event, event_id) or abort(404)
    member = current_user.membership(event)
    if current_user.is_superuser:
        return event, member or OBSERVER
    if member is None:
        abort(404)
    if not member.can_manage:
        abort(403)
    return event, member


def _parse_date(text):
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


@bp.route("/events/<int:event_id>/analytics")
@login_required
def event_page(event_id):
    event, member = _analytics_access(event_id)
    return render_template("reports/event.html", event=event, member=member, a=event_analytics(event))


@bp.route("/events/<int:event_id>/analytics/items.csv")
@login_required
def event_csv(event_id):
    event, _ = _analytics_access(event_id)
    filename = f"openauction-event-{event.id}-items.csv"
    return Response(event_items_csv(event), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _report_from_args():
    if not current_user.is_superuser:
        abort(404)
    filters = {
        "date_from": _parse_date(request.args.get("from")),
        "date_to": _parse_date(request.args.get("to")),
        "org": request.args.get("org") or None,
    }
    return filters, cross_event_report(events_for_report(**filters))


@bp.route("/reports")
@login_required
def cross_event():
    filters, report = _report_from_args()
    return render_template("reports/cross_event.html", r=report, filters=filters, orgs=all_organizations())


@bp.route("/reports.csv")
@login_required
def cross_event_csv_view():
    _, report = _report_from_args()
    return Response(cross_event_csv(report), mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="openauction-events.csv"'})


@click.command("set-superuser")
@click.argument("email")
@click.option("--off", is_flag=True, help="Remove super-user rights instead.")
def set_superuser(email, off):
    """Give (or remove) site-wide reporting rights for EMAIL."""
    user = User.query.filter_by(email=email.strip().lower()).first()
    if not user:
        raise click.ClickException(f"No account for {email}. Register on the site first.")
    user.is_superuser = not off
    db.session.commit()
    click.echo(f"{user.email} is {'no longer' if off else 'now'} a super user.")
