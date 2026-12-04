"""Digital bidding: QR codes on each item, bids from phones, live table-TV displays.

An event is either paper or digital (Event.bidding_mode). In a digital event:
- each item's QR code opens its bid page; guests who aren't registered yet can join
  the event from there (the QR carries the event's join token),
- the highest bid on each item becomes its winning bid automatically when bidding
  closes (volunteers can still correct results),
- each table can show a TV display that refreshes itself every few seconds.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import segno
from flask import (
    Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for,
)
from flask_login import current_user, login_required
from markupsafe import Markup
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from .extensions import db
from .models import Bid, Event, EventMember, Item, WinningBid, utcnow
from .money import fmt_money, parse_money
from .permissions import event_access

bp = Blueprint("digital", __name__)

POLL_SECONDS = 5


# ---------------------------------------------------------------- rules


def local_now():
    """Event times are entered in the site's time zone, as naive datetimes."""
    return datetime.now(ZoneInfo(current_app.config["TIMEZONE"])).replace(tzinfo=None)


def seconds_remaining(event):
    if event.status != "bidding" or not event.closes_at:
        return None
    return max(0, int((event.closes_at - local_now()).total_seconds()))


def bidding_open(event):
    if not event.is_digital or event.status != "bidding":
        return False
    return event.closes_at is None or local_now() < event.closes_at


def place_bid(item, member, amount):
    """Validate and record a bid. Returns (ok, message)."""
    event = item.event
    if not bidding_open(event):
        return False, "Bidding is closed for this event."
    if member.bidder_number is None:
        return False, "You need a bidder number to bid."
    high = item.high_bid
    if high and high.member_id == member.id:
        return False, "You're already the highest bidder on this item."
    minimum = item.next_min_bid(high)
    if amount < minimum:
        return False, f"Bids must be at least {fmt_money(minimum)}."

    bid = Bid(item_id=item.id, member_id=member.id, amount_cents=amount)
    db.session.add(bid)
    try:
        db.session.flush()
        # Writes are serialized, so this sees any bid committed while we were checking.
        top = db.session.query(func.max(Bid.amount_cents)).filter(Bid.item_id == item.id).scalar()
        if top != amount:
            db.session.rollback()
            return False, "Someone outbid you while you were bidding. Check the new amount."
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return False, "Someone just bid that exact amount. Please bid again."
    return True, f"You're the high bidder at {fmt_money(amount)}!"


def finalize_digital_winners(event, user):
    """At close: each item's highest bid becomes its winning bid (items already set are left alone)."""
    created = 0
    for item in event.items:
        if item.winning_bid:
            continue
        high = item.high_bid
        if high:
            db.session.add(WinningBid(item=item, member_id=high.member_id, amount_cents=high.amount_cents,
                                      entered_by_id=user.id))
            created += 1
    return created


def item_state(item, member=None):
    high = item.high_bid
    state = {
        "item": item.item_number,
        "title": item.title,
        "current": high.amount_cents if high else None,
        "current_fmt": fmt_money(high.amount_cents) if high else None,
        "leader": high.member.bidder_number if high else None,
        "bids": len(item.bids),
        "next_min": item.next_min_bid(high),
        "next_min_fmt": fmt_money(item.next_min_bid(high)),
        "starting_fmt": fmt_money(item.starting_bid_cents) if item.starting_bid_cents else None,
    }
    if member is not None:
        mine = [b for b in item.bids if b.member_id == member.id]
        state["you_lead"] = bool(high and high.member_id == member.id)
        state["you_bid"] = bool(mine)
    return state


def qr_svg(url, scale=4):
    """Inline SVG QR code (dark modules on transparent)."""
    return Markup(segno.make(url, error="m").svg_inline(scale=scale, dark="#111", light=None))


def item_qr_url(event, item):
    event.ensure_tokens()
    return url_for("digital.bid_page", event_id=event.id, item_id=item.id, j=event.join_token, _external=True)


@bp.app_context_processor
def _inject():
    return {"qr_svg": qr_svg, "item_qr_url": item_qr_url}


# ---------------------------------------------------------------- joining


def _join(event, token):
    """Give the current user a bidder number in `event` if the token matches. Returns the member or None."""
    if not (event.is_digital and event.join_token and token == event.join_token):
        return None
    if event.status not in ("setup", "bidding"):
        return None
    member = current_user.membership(event)
    if member is None:
        member = EventMember(event=event, user_id=current_user.id, role="bidder")
        db.session.add(member)
        db.session.flush()
    event.assign_bidder_number(member)
    try:
        db.session.commit()
    except IntegrityError:  # two people grabbed the same number at the same instant
        db.session.rollback()
        member = current_user.membership(event) or EventMember(event=event, user_id=current_user.id, role="bidder")
        db.session.add(member)
        db.session.flush()
        event.assign_bidder_number(member)
        db.session.commit()
    return member


@bp.route("/events/<int:event_id>/join", methods=["GET", "POST"])
@login_required
def join(event_id):
    event = db.session.get(Event, event_id) or abort(404)
    token = request.values.get("j", "")
    nxt = request.values.get("next", "")
    if request.method == "POST":
        member = _join(event, token)
        if not member:
            flash("This join link isn't valid (or registration for this event is closed). Please see the registration desk.", "error")
            return redirect(url_for("events.dashboard"))
        flash(f"Welcome! Your bidder number is #{member.bidder_number}.", "success")
        if nxt.startswith("/") and not nxt.startswith("//"):
            return redirect(nxt)
        return redirect(url_for("events.overview", event_id=event.id))
    if not (event.is_digital and token and token == event.join_token):
        abort(404)
    return render_template("digital/join.html", event=event, token=token, nxt=nxt,
                           member=current_user.membership(event))


# ---------------------------------------------------------------- phone bidding


@bp.route("/events/<int:event_id>/items/<int:item_id>/bid", methods=["GET", "POST"])
@login_required
def bid_page(event_id, item_id):
    event = db.session.get(Event, event_id) or abort(404)
    item = Item.query.filter_by(id=item_id, event_id=event.id).first_or_404()
    member = current_user.membership(event)
    token = request.args.get("j", "")
    if member is None or member.bidder_number is None:
        if event.is_digital and token and token == event.join_token:
            return redirect(url_for("digital.join", event_id=event.id, j=token,
                                    next=url_for("digital.bid_page", event_id=event.id, item_id=item.id)))
        if member is None:
            abort(404)
    if not event.is_digital:
        return redirect(url_for("events.items", event_id=event.id))

    if request.method == "POST":
        if member.bidder_number is None:
            flash("You need a bidder number to bid. Ask a manager to assign one.", "error")
        else:
            try:
                amount = parse_money(request.form.get("amount"))
                ok, msg = place_bid(item, member, amount) if amount else (False, "Enter an amount.")
            except ValueError as e:
                ok, msg = False, str(e)
            flash(msg, "success" if ok else "error")
        return redirect(url_for("digital.bid_page", event_id=event.id, item_id=item.id))

    state = item_state(item, member)
    inc = item.increment_cents
    quick = [state["next_min"], state["next_min"] + inc, state["next_min"] + 2 * inc]
    return render_template(
        "digital/bid.html", event=event, item=item, member=member, s=state, quick=quick,
        history=item.bids[:8], open=bidding_open(event), remaining=seconds_remaining(event), poll=POLL_SECONDS,
    )


@bp.route("/events/<int:event_id>/items/<int:item_id>/status.json")
@login_required
def item_status(event_id, item_id):
    event = db.session.get(Event, event_id) or abort(404)
    member = current_user.membership(event) or abort(404)
    item = Item.query.filter_by(id=item_id, event_id=event.id).first_or_404()
    return jsonify({**item_state(item, member), "open": bidding_open(event), "remaining": seconds_remaining(event)})


@bp.route("/events/<int:event_id>/my-bids")
@event_access("member")
def my_bids(event_id):
    event, member = g.event, g.member
    item_ids = [i for (i,) in db.session.query(Bid.item_id).filter_by(member_id=member.id).distinct()]
    items = sorted((db.session.get(Item, i) for i in item_ids), key=lambda i: i.sort_key)
    rows = [{"item": i, "s": item_state(i, member),
             "my_max": max(b.amount_cents for b in i.bids if b.member_id == member.id)} for i in items]
    return render_template("digital/my_bids.html", event=event, member=member, rows=rows,
                           open=bidding_open(event), remaining=seconds_remaining(event))


# ---------------------------------------------------------------- manager tools


@bp.route("/events/<int:event_id>/qr-cards")
@event_access("manage")
def qr_cards(event_id):
    event = g.event
    event.ensure_tokens()
    db.session.commit()
    table = request.args.get("table")
    items = [i for i in event.items if not table or (i.table_name or "") == table]
    join_url = url_for("digital.join", event_id=event.id, j=event.join_token, _external=True)
    return render_template("digital/qr_cards.html", event=event, items=items, join_url=join_url)


def _tables(event):
    names = sorted({i.table_name or "" for i in event.items}, key=lambda n: Item.make_sort_key(n or "~"))
    return names


@bp.route("/events/<int:event_id>/displays", methods=["GET", "POST"])
@event_access("manage")
def displays(event_id):
    event = g.event
    if request.method == "POST" and request.form.get("action") == "new_link":
        event.display_token = None
        event.ensure_tokens()
        db.session.commit()
        flash("New display links created. Old TV links stop working; reopen them with the new ones.", "success")
        return redirect(url_for("digital.displays", event_id=event.id))
    event.ensure_tokens()
    db.session.commit()
    links = [{"table": t or "Items without a table",
              "url": url_for("digital.display", event_id=event.id, token=event.display_token, table=t, _external=True)}
             for t in _tables(event)]
    all_url = url_for("digital.display", event_id=event.id, token=event.display_token, _external=True)
    return render_template("digital/displays.html", event=event, member=g.member, links=links, all_url=all_url)


# ---------------------------------------------------------------- table TVs (no login; secret link)


def _display_event(event_id, token):
    event = db.session.get(Event, event_id)
    if not event or not event.display_token or token != event.display_token:
        abort(404)
    return event


def _display_items(event):
    table = request.args.get("table")
    if table is None:
        return None, list(event.items)
    return table, [i for i in event.items if (i.table_name or "") == table]


@bp.route("/display/<int:event_id>/<token>")
def display(event_id, token):
    event = _display_event(event_id, token)
    table, items = _display_items(event)
    return render_template("digital/display.html", event=event, table=table, token=token,
                           cards=[{"item": i, "s": item_state(i), "qr": qr_svg(item_qr_url(event, i), scale=3)}
                                  for i in items],
                           open=bidding_open(event), remaining=seconds_remaining(event), poll=POLL_SECONDS)


@bp.route("/display/<int:event_id>/<token>/data.json")
def display_data(event_id, token):
    event = _display_event(event_id, token)
    _, items = _display_items(event)
    return jsonify({
        "open": bidding_open(event), "status": event.status, "remaining": seconds_remaining(event),
        "items": {i.item_number: item_state(i) for i in items}, "at": utcnow().isoformat(),
    })
