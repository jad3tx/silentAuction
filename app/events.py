import csv
import io
from datetime import datetime

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from .auth import normalize_email
from .extensions import db
from .models import Event, EventMember, Item, User, event_totals, utcnow
from .money import fmt_money, parse_int, parse_money, parse_rate
from .permissions import event_access

bp = Blueprint("events", __name__, url_prefix="/events")


def _commit_or_retry_message():
    """Commit; if a concurrent change grabbed the same bidder number, ask the user to retry."""
    try:
        db.session.commit()
        return True
    except IntegrityError:
        db.session.rollback()
        flash("Someone else was updating this event at the same moment. Nothing was saved; please submit again.", "error")
        return False


def _parse_dt(text):
    text = (text or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"'{text}' is not a valid date/time")


def _apply_event_form(event, form):
    errors = []
    event.name = form.get("name", "").strip()
    if not event.name:
        errors.append("Event name is required.")
    event.organization = form.get("organization", "").strip() or None
    event.description = form.get("description", "").strip() or None
    event.location = form.get("location", "").strip() or None
    event.receipt_footer = form.get("receipt_footer", "").strip() or None
    mode = form.get("bidding_mode", event.bidding_mode or "paper")
    if mode in ("paper", "digital"):
        event.bidding_mode = mode
        if mode == "digital":
            event.ensure_tokens()
    event.tax_exempt = bool(form.get("tax_exempt"))
    try:
        event.starts_at = _parse_dt(form.get("starts_at"))
        event.closes_at = _parse_dt(form.get("closes_at"))
    except ValueError as e:
        errors.append(str(e))
    try:
        event.tax_rate_bp = parse_rate(form.get("tax_rate", "8.25"))
    except ValueError as e:
        errors.append(str(e))
    start = form.get("first_bidder_number", "").strip()
    if start:
        if parse_int(start) is None or int(start) < 1:
            errors.append("First bidder number must be a positive whole number.")
        elif not any(m.bidder_number for m in event.members):
            event.next_bidder_number = int(start)
    return errors


@bp.route("/")
@login_required
def dashboard():
    memberships = (
        EventMember.query.filter_by(user_id=current_user.id)
        .join(Event)
        .order_by(Event.starts_at.desc().nullslast(), Event.created_at.desc())
        .all()
    )
    return render_template("events/dashboard.html", memberships=memberships)


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new_event():
    event = Event(owner_id=current_user.id)
    if request.method == "POST":
        errors = _apply_event_form(event, request.form)
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            db.session.add(event)
            db.session.add(EventMember(event=event, user_id=current_user.id, role="manager"))
            db.session.commit()
            flash("Event created. Add items and share it with your team and bidders.", "success")
            return redirect(url_for("events.overview", event_id=event.id))
    else:
        event.tax_rate_bp = parse_rate(current_app.config["DEFAULT_TAX_RATE"])
    return render_template("events/edit.html", event=event, is_new=True)


@bp.route("/<int:event_id>")
@event_access("member")
def overview(event_id):
    event, member = g.event, g.member
    totals = event_totals(event) if member.can_run_checkout else None
    my_wins = sorted(member.wins, key=lambda w: w.item.sort_key)
    return render_template(
        "events/overview.html", event=event, member=member, totals=totals, my_wins=my_wins
    )


@bp.route("/<int:event_id>/edit", methods=["GET", "POST"])
@event_access("manage")
def edit_event(event_id):
    event = g.event
    if request.method == "POST":
        errors = _apply_event_form(event, request.form)
        if errors:
            db.session.rollback()
            for e in errors:
                flash(e, "error")
        else:
            db.session.commit()
            flash("Event saved.", "success")
            return redirect(url_for("events.overview", event_id=event.id))
    return render_template("events/edit.html", event=event, is_new=False)


@bp.route("/<int:event_id>/status", methods=["POST"])
@event_access("manage")
def set_status(event_id):
    event = g.event
    status = request.form.get("status")
    if status not in Event.STATUSES:
        abort(400)
    event.status = status
    if status == "bidding" and event.is_digital:
        event.ensure_tokens()
    if status == "closed" and event.bidding_closed_at is None:
        event.bidding_closed_at = utcnow()
    if status == "closed" and event.is_digital:
        from .digital import finalize_digital_winners

        n = finalize_digital_winners(event, current_user)
        if n:
            flash(f"{n} winning bid{'s' if n != 1 else ''} filled in from digital bids.", "success")
    elif status in ("setup", "bidding"):
        event.bidding_closed_at = None  # reopened: the clock restarts at the next close
    db.session.commit()
    flash(f"Event is now: {event.status_label}.", "success")
    return redirect(url_for("events.overview", event_id=event.id))


# ---------------------------------------------------------------- members


@bp.route("/<int:event_id>/people", methods=["GET", "POST"])
@event_access("manage")
def people(event_id):
    event = g.event
    if request.method == "POST":
        role = request.form.get("role", "bidder")
        if role not in EventMember.ROLES:
            abort(400)
        make_bidder = role == "bidder" or bool(request.form.get("make_bidder"))
        raw = request.form.get("emails", "")
        emails = [e for e in raw.replace(",", "\n").replace(";", "\n").split() if e.strip()]
        added, missing, existing = [], [], []
        for raw_email in emails:
            try:
                email = normalize_email(raw_email)
            except ValueError:
                missing.append(raw_email)
                continue
            user = User.query.filter_by(email=email).first()
            if not user:
                missing.append(raw_email)
                continue
            member = user.membership(event)
            if member:
                existing.append(user.name)
                if make_bidder:
                    event.assign_bidder_number(member)
                continue
            member = EventMember(event=event, user=user, role=role)
            db.session.add(member)
            if make_bidder:
                db.session.flush()
                event.assign_bidder_number(member)
            added.append(user.name)
        if not _commit_or_retry_message():
            return redirect(url_for("events.people", event_id=event.id))
        if added:
            flash(f"Shared with: {', '.join(added)}.", "success")
        if existing:
            flash(f"Already in this event: {', '.join(existing)}.", "info")
        if missing:
            flash(
                "No registered account for: "
                + ", ".join(missing)
                + ". Ask them to register first, then add them again.",
                "error",
            )
        return redirect(url_for("events.people", event_id=event.id))
    members = sorted(
        event.members, key=lambda m: (m.bidder_number is None, m.bidder_number or 0, m.user.name)
    )
    return render_template("events/people.html", event=event, members=members)


@bp.route("/<int:event_id>/people/<int:member_id>", methods=["POST"])
@event_access("manage")
def update_member(event_id, member_id):
    event = g.event
    member = EventMember.query.filter_by(id=member_id, event_id=event.id).first_or_404()
    action = request.form.get("action")
    is_owner = member.user_id == event.owner_id
    if action == "role":
        role = request.form.get("role")
        if role not in EventMember.ROLES:
            abort(400)
        if is_owner and role != "manager":
            flash("The event owner must stay a manager.", "error")
        else:
            member.role = role
    elif action == "assign_number":
        event.assign_bidder_number(member)
    elif action == "remove":
        if is_owner:
            flash("The event owner can't be removed.", "error")
        elif member.wins:
            flash("This person has winning bids recorded and can't be removed.", "error")
        else:
            db.session.delete(member)
    _commit_or_retry_message()
    return redirect(url_for("events.people", event_id=event.id))


@bp.route("/<int:event_id>/walk-in", methods=["GET", "POST"])
@event_access("checkout")
def walk_in(event_id):
    """Registration desk: give a guest a bidder number in one step, account or not."""
    from .auth import create_unclaimed_user, send_set_password_email

    event = g.event
    result = None
    form = request.form if request.method == "POST" else {}
    if request.method == "POST":
        name = form.get("name", "").strip()
        phone = form.get("phone", "").strip()
        try:
            email = normalize_email(form.get("email", ""))
        except ValueError as e:
            flash(f"Email: {e}", "error")
            email = None
        user = User.query.filter_by(email=email).first() if email else None
        if email and not user and not name:
            flash("Name is required for new guests.", "error")
        elif email:
            is_new = user is None
            if is_new:
                user = create_unclaimed_user(email, name, phone)
                db.session.flush()
            member = user.membership(event)
            if not member:
                member = EventMember(event=event, user=user, role="bidder")
                db.session.add(member)
                db.session.flush()
            already = member.bidder_number is not None
            event.assign_bidder_number(member)
            if _commit_or_retry_message():
                result = {"member": member, "is_new": is_new, "already": already}
                if is_new:
                    try:
                        send_set_password_email(user, "invite", event)
                    except Exception as e:  # noqa: BLE001
                        flash(f"Bidder added, but the welcome email failed: {e}", "error")
                form = {}
    recent = (
        EventMember.query.filter(EventMember.event_id == event.id, EventMember.bidder_number.isnot(None))
        .order_by(EventMember.joined_at.desc()).limit(10).all()
    )
    return render_template("events/walk_in.html", event=event, member=g.member, result=result, form=form, recent=recent)


@bp.route("/<int:event_id>/bidders/print")
@event_access("checkout")
def bidder_list(event_id):
    return render_template("events/bidder_list.html", event=g.event, bidders=g.event.bidders())


# ---------------------------------------------------------------- items


def _apply_item_form(event, item, form):
    errors = []
    number = Item.normalize(form.get("item_number"))
    if not number:
        errors.append("Item number is required.")
    else:
        clash = event.item_by_number(number)
        if clash and clash.id != item.id:
            errors.append(f"Item number {number} is already used by “{clash.title}”.")
        item.set_number(number)
    item.title = form.get("title", "").strip()
    if not item.title:
        errors.append("Title is required.")
    item.description = form.get("description", "").strip() or None
    item.donor = form.get("donor", "").strip() or None
    item.table_name = form.get("table_name", "").strip() or None
    for field, attr in (
        ("value", "value_cents"),
        ("starting_bid", "starting_bid_cents"),
        ("min_increment", "min_increment_cents"),
    ):
        try:
            setattr(item, attr, parse_money(form.get(field)))
        except ValueError as e:
            errors.append(f"{field.replace('_', ' ').title()}: {e}")
    return errors


@bp.route("/<int:event_id>/items")
@event_access("member")
def items(event_id):
    q = request.args.get("q", "").strip().lower()
    items = g.event.items
    if q:
        items = [
            i for i in items
            if q in i.title.lower() or q in (i.description or "").lower()
            or q in i.item_number.lower() or q in (i.donor or "").lower()
        ]
    return render_template("events/items.html", event=g.event, member=g.member, items=items, q=q)


@bp.route("/<int:event_id>/items/new", methods=["GET", "POST"])
@event_access("manage")
def new_item(event_id):
    event = g.event
    item = Item(event_id=event.id)
    if request.method == "POST":
        with db.session.no_autoflush:
            errors = _apply_item_form(event, item, request.form)
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            db.session.add(item)
            db.session.commit()
            flash(f"Added item {item.item_number}.", "success")
            if request.form.get("another"):
                return redirect(url_for("events.new_item", event_id=event.id))
            return redirect(url_for("events.items", event_id=event.id))
    return render_template("events/item_edit.html", event=event, item=item, is_new=True)


@bp.route("/<int:event_id>/items/<int:item_id>/edit", methods=["GET", "POST"])
@event_access("manage")
def edit_item(event_id, item_id):
    event = g.event
    item = Item.query.filter_by(id=item_id, event_id=event.id).first_or_404()
    if request.method == "POST":
        if request.form.get("action") == "delete":
            if item.winning_bid:
                flash("This item has a winning bid recorded. Clear it first.", "error")
                return redirect(url_for("events.edit_item", event_id=event.id, item_id=item.id))
            db.session.delete(item)
            db.session.commit()
            flash("Item deleted.", "success")
            return redirect(url_for("events.items", event_id=event.id))
        with db.session.no_autoflush:
            errors = _apply_item_form(event, item, request.form)
        if errors:
            db.session.rollback()
            for e in errors:
                flash(e, "error")
        else:
            db.session.commit()
            flash("Item saved.", "success")
            return redirect(url_for("events.items", event_id=event.id))
    return render_template("events/item_edit.html", event=event, item=item, is_new=False)


IMPORT_COLUMNS = [
    "item_number", "title", "description", "donor", "table_name", "value", "starting_bid", "min_increment",
]
HEADER_ALIASES = {
    "item": "item_number", "item #": "item_number", "item no": "item_number", "number": "item_number",
    "#": "item_number", "name": "title", "table": "table_name", "fmv": "value",
    "fair market value": "value", "start": "starting_bid", "starting bid": "starting_bid",
    "min bid": "starting_bid", "increment": "min_increment", "min increment": "min_increment",
}


def parse_item_csv(text):
    """Returns (rows, errors). rows are dicts keyed by IMPORT_COLUMNS."""
    sample = text.strip()
    if not sample:
        return [], ["Nothing to import."]
    dialect = "excel-tab" if "\t" in sample.splitlines()[0] else "excel"
    reader = list(csv.reader(io.StringIO(sample), dialect=dialect))
    first = [c.strip().lower() for c in reader[0]]
    known = set(IMPORT_COLUMNS) | set(HEADER_ALIASES)
    if sum(1 for c in first if c in known) >= 2:
        columns = [HEADER_ALIASES.get(c, c) for c in first]
        body = reader[1:]
    else:
        columns = IMPORT_COLUMNS
        body = reader
    rows = []
    for raw in body:
        if not any(c.strip() for c in raw):
            continue
        rows.append({col: (raw[i].strip() if i < len(raw) else "") for i, col in enumerate(columns)})
    return rows, []


@bp.route("/<int:event_id>/items/import", methods=["GET", "POST"])
@event_access("manage")
def import_items(event_id):
    event = g.event
    if request.method == "POST":
        rows, errors = parse_item_csv(request.form.get("data", ""))
        to_add, seen = [], set()
        for n, row in enumerate(rows, start=1):
            item = Item(event_id=event.id)
            row_errors = []
            number = Item.normalize(row.get("item_number"))
            if number in seen:
                row_errors.append(f"item number {number} appears twice")
            seen.add(number)
            with db.session.no_autoflush:
                row_errors += _apply_item_form(event, item, row)
            if row_errors:
                errors.append(f"Row {n}: " + "; ".join(row_errors))
            to_add.append(item)
        if errors:
            for i in to_add:
                if i in db.session:
                    db.session.expunge(i)
            for e in errors[:20]:
                flash(e, "error")
            if len(errors) > 20:
                flash(f"…and {len(errors) - 20} more problems.", "error")
            return render_template("events/item_import.html", event=event, data=request.form.get("data", ""))
        db.session.add_all(to_add)
        db.session.commit()
        flash(f"Imported {len(to_add)} items.", "success")
        return redirect(url_for("events.items", event_id=event.id))
    return render_template("events/item_import.html", event=event, data="")


@bp.route("/<int:event_id>/bidsheets")
@event_access("manage")
def bidsheets(event_id):
    event = g.event
    ids = request.args.getlist("item", type=int)
    items = [i for i in event.items if not ids or i.id in ids]
    lines = request.args.get("lines", 15, type=int)
    return render_template(
        "events/bidsheets.html", event=event, items=items, lines=max(5, min(lines, 30)), fmt_money=fmt_money
    )
