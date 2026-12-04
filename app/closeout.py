"""Closing the auction: bulk winner entry, checkout, payments and receipts."""
import json

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from .extensions import db
from .mailer import send_receipt
from .auth import normalize_email
from .models import EventMember, Item, Payment, PaymentLine, WinningBid, event_totals, utcnow
from .money import fmt_money, parse_int, parse_money, tax_for
from .permissions import event_access

bp = Blueprint("closeout", __name__, url_prefix="/events")

BLANK_ROWS = 20


def _id_list(values):
    return {n for n in (parse_int(v, 12) for v in values) if n is not None}


def _safe_back(target, fallback):
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return fallback


def _lookup_data(event):
    items = {
        i.item_number: {
            "title": i.title,
            "winner": (i.winning_bid.member.bidder_number if i.winning_bid else None),
            "amount": (fmt_money(i.winning_bid.amount_cents) if i.winning_bid else None),
            "min": i.starting_bid_cents,
        }
        for i in event.items
    }
    bidders = {str(m.bidder_number): m.user.name for m in event.bidders()}
    # Escape "<" so item titles can never close the surrounding <script> tag.
    return json.dumps({"items": items, "bidders": bidders}).replace("<", "\\u003c")


def process_entry_rows(event, rows, user, _retry=True):
    """Save winning bids. rows: list of (item_number, bidder_number, amount_text).

    Returns (saved_count, failed_rows) where failed_rows are dicts with the
    original values plus an "error" message, so the volunteer can fix and resubmit.
    """
    saved, failed, seen = 0, [], set()
    for item_text, bidder_text, amount_text in rows:
        item_text, bidder_text, amount_text = (item_text or "").strip(), (bidder_text or "").strip(), (amount_text or "").strip()
        if not (item_text or bidder_text or amount_text):
            continue
        row = {"item": item_text, "bidder": bidder_text, "amount": amount_text}

        def fail(msg):
            failed.append({**row, "error": msg})

        item = event.item_by_number(item_text) if item_text else None
        if not item:
            fail(f"No item #{item_text}" if item_text else "Item # is missing")
            continue
        if item.id in seen:
            fail(f"Item #{item.item_number} is entered twice in this batch")
            continue
        bidder_no = parse_int(bidder_text)
        if bidder_no is None:
            fail("Bidder # must be a number" if bidder_text else "Bidder # is missing")
            continue
        member = event.member_by_bidder_number(bidder_no)
        if not member:
            fail(f"No bidder #{bidder_text} in this event")
            continue
        try:
            amount = parse_money(amount_text)
        except ValueError as e:
            fail(str(e))
            continue
        if not amount:
            fail("Amount is missing")
            continue

        existing = item.winning_bid
        if existing:
            if existing.member_id == member.id and existing.amount_cents == amount:
                seen.add(item.id)  # identical re-entry: harmless
                continue
            fail(
                f"Item #{item.item_number} already recorded: bidder #{existing.member.bidder_number} "
                f"for {fmt_money(existing.amount_cents)}. Fix it on the Results page."
            )
            continue

        seen.add(item.id)
        db.session.add(WinningBid(item=item, member=member, amount_cents=amount, entered_by_id=user.id))
        saved += 1
    try:
        db.session.commit()
    except IntegrityError:
        # Another volunteer saved one of these items at the same instant. Re-run the
        # batch: their row now exists, so ours is reported as a conflict instead of a crash.
        db.session.rollback()
        if not _retry:
            raise
        return process_entry_rows(event, rows, user, _retry=False)
    return saved, failed


@bp.route("/<int:event_id>/entry", methods=["GET", "POST"])
@event_access("checkout")
def bulk_entry(event_id):
    event = g.event
    failed = []
    if request.method == "POST":
        rows = list(zip(request.form.getlist("item"), request.form.getlist("bidder"), request.form.getlist("amount")))
        saved, failed = process_entry_rows(event, rows, current_user)
        if saved:
            flash(f"Saved {saved} winning bid{'s' if saved != 1 else ''}.", "success")
        if failed:
            flash(f"{len(failed)} row{'s' if len(failed) != 1 else ''} need attention – fix and save again.", "error")
        if not failed:
            return redirect(url_for("closeout.bulk_entry", event_id=event.id, saved=1))
    totals = event_totals(event)
    blank = max(BLANK_ROWS - len(failed), 5)
    return render_template(
        "closeout/entry.html", event=event, member=g.member, failed=failed, blank=blank,
        lookup=_lookup_data(event), totals=totals,
    )


@bp.route("/<int:event_id>/results")
@event_access("checkout")
def results(event_id):
    event = g.event
    show = request.args.get("show", "all")
    items = event.items
    if show == "missing":
        items = [i for i in items if not i.winning_bid]
    elif show == "unpaid":
        items = [i for i in items if i.winning_bid and not i.winning_bid.payment_id]
    return render_template(
        "closeout/results.html", event=event, member=g.member, items=items, show=show, totals=event_totals(event)
    )


@bp.route("/<int:event_id>/results/<int:item_id>", methods=["POST"])
@event_access("checkout")
def edit_result(event_id, item_id):
    event = g.event
    item = Item.query.filter_by(id=item_id, event_id=event.id).first_or_404()
    win = item.winning_bid
    back = redirect(_safe_back(request.form.get("next"), url_for("closeout.results", event_id=event.id)))
    if win and win.payment_id:
        flash(f"Item #{item.item_number} is already paid for. Void the payment first to change it.", "error")
        return back
    if request.form.get("action") == "clear":
        if win:
            db.session.delete(win)
            db.session.commit()
            flash(f"Cleared winner for item #{item.item_number}.", "success")
        return back
    bidder_text = request.form.get("bidder", "").strip()
    bidder_no = parse_int(bidder_text)
    member = event.member_by_bidder_number(bidder_no) if bidder_no is not None else None
    if not member:
        flash(f"No bidder #{bidder_text} in this event.", "error")
        return back
    try:
        amount = parse_money(request.form.get("amount"))
    except ValueError as e:
        flash(str(e), "error")
        return back
    if not amount:
        flash("Amount is required.", "error")
        return back
    if win:
        win.member, win.amount_cents, win.entered_by_id, win.entered_at = member, amount, current_user.id, utcnow()
    else:
        db.session.add(WinningBid(item=item, member=member, amount_cents=amount, entered_by_id=current_user.id))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash(f"Item #{item.item_number} was just updated by someone else. Check it and try again.", "error")
        return back
    flash(f"Item #{item.item_number}: bidder #{member.bidder_number}, {fmt_money(amount)}.", "success")
    return back


# ---------------------------------------------------------------- checkout


def compute_bill(event, member):
    wins = sorted(member.unpaid_wins(), key=lambda w: w.item.sort_key)
    subtotal = sum(w.amount_cents for w in wins)
    rate = event.effective_tax_bp
    tax = tax_for(subtotal, rate)
    return {"wins": wins, "subtotal": subtotal, "rate_bp": rate, "tax": tax, "total": subtotal + tax}


@bp.route("/<int:event_id>/checkout")
@event_access("checkout")
def checkout(event_id):
    event = g.event
    bidder_text = request.args.get("bidder", "").strip()
    member = bill = None
    payments, matches = [], []
    if bidder_text:
        matches = event.find_bidders(bidder_text)
        if len(matches) == 1:
            member = matches[0]
            matches = []
        elif not matches:
            flash(f"No bidder matching “{bidder_text}” in this event.", "error")
        if member:
            bill = compute_bill(event, member)
            payments = (
                Payment.query.filter_by(event_id=event.id, member_id=member.id)
                .order_by(Payment.paid_at.desc())
                .all()
            )
    queue = _checkout_queue(event)
    totals = event_totals(event)
    return render_template(
        "closeout/checkout.html", event=event, member=member, bill=bill, payments=payments,
        bidder_text=bidder_text, queue=queue, methods=Payment.METHODS, viewer=g.member, matches=matches,
        entry_missing=totals["items"] - totals["items_won"],
    )


def _checkout_queue(event):
    rows = []
    for m in event.bidders():
        unpaid = m.unpaid_wins()
        if unpaid:
            rows.append({"member": m, "count": len(unpaid), "subtotal": sum(w.amount_cents for w in unpaid)})
    return rows


@bp.route("/<int:event_id>/checkout/<int:member_id>/pay", methods=["POST"])
@event_access("checkout")
def pay(event_id, member_id):
    event = g.event
    member = EventMember.query.filter_by(id=member_id, event_id=event.id).first_or_404()
    bill = compute_bill(event, member)
    back = redirect(url_for("closeout.checkout", event_id=event.id, bidder=member.bidder_number))

    expected_ids = sorted(_id_list(request.form.getlist("win_id")))
    if expected_ids != sorted(w.id for w in bill["wins"]) or request.form.get("total") != str(bill["total"]):
        flash("This bidder's items or total changed while you were on the page. Please review the updated total.", "error")
        return back
    if not bill["wins"]:
        flash("Nothing to pay for.", "error")
        return back
    method = request.form.get("method")
    if method not in Payment.METHODS:
        flash("Choose how they paid.", "error")
        return back
    try:
        receipt_email = normalize_email(request.form.get("email", "") or member.user.email)
    except ValueError:
        flash("That receipt email address doesn't look right.", "error")
        return back

    payment = Payment(
        event_id=event.id, member_id=member.id, subtotal_cents=bill["subtotal"], tax_rate_bp=bill["rate_bp"],
        tax_exempt=event.tax_exempt, tax_cents=bill["tax"], total_cents=bill["total"], method=method,
        reference=request.form.get("reference", "").strip()[:120] or None, recorded_by_id=current_user.id,
        receipt_email=receipt_email,
    )
    db.session.add(payment)
    db.session.flush()
    # Claim the items atomically: if another checkout station (or a double-click) already
    # claimed any of them, fewer rows update and we abandon this payment.
    claimed = (
        WinningBid.query.filter(WinningBid.id.in_(expected_ids), WinningBid.payment_id.is_(None))
        .update({"payment_id": payment.id}, synchronize_session=False)
    )
    if claimed != len(expected_ids):
        db.session.rollback()
        flash("These items were just paid at another station. Nothing was recorded; check the bidder's payments.", "error")
        return back
    payment.receipt_number = f"{event.id}-{payment.id:05d}"
    for w in bill["wins"]:
        db.session.add(PaymentLine(
            payment=payment, item_id=w.item.id, item_number=w.item.item_number, sort_key=w.item.sort_key,
            title=w.item.title, amount_cents=w.amount_cents, value_cents=w.item.value_cents,
        ))
    db.session.commit()

    _deliver_receipt(payment)
    return redirect(url_for("closeout.receipt", event_id=event.id, payment_id=payment.id, done=1))


def _deliver_receipt(payment):
    ok, err = send_receipt(payment)
    if ok:
        payment.receipt_sent_at, payment.receipt_error = utcnow(), None
        flash(f"Payment recorded. Receipt emailed to {payment.receipt_email}.", "success")
    else:
        payment.receipt_error = err
        flash(f"Payment recorded, but the receipt email failed: {err}", "error")
    db.session.commit()


@bp.route("/<int:event_id>/payments")
@event_access("checkout")
def payments(event_id):
    event = g.event
    pays = Payment.query.filter_by(event_id=event.id).order_by(Payment.paid_at.desc()).all()
    by_method = {}
    for p in pays:
        if p.voided_at is None:
            by_method[p.method] = by_method.get(p.method, 0) + p.total_cents
    return render_template(
        "closeout/payments.html", event=event, member=g.member, payments=pays, by_method=by_method,
        totals=event_totals(event),
    )


@bp.route("/<int:event_id>/payments/<int:payment_id>", methods=["GET", "POST"])
@event_access("member")
def receipt(event_id, payment_id):
    event, viewer = g.event, g.member
    payment = Payment.query.filter_by(id=payment_id, event_id=event.id).first_or_404()
    if not viewer.can_run_checkout and payment.member_id != viewer.id:
        abort(404)
    if request.method == "POST":
        if not viewer.can_run_checkout:
            abort(403)
        action = request.form.get("action")
        if action == "resend":
            if payment.voided_at:
                flash("This payment was voided; there is no receipt to send.", "error")
                return redirect(url_for("closeout.receipt", event_id=event.id, payment_id=payment.id))
            email = request.form.get("email", "").strip()
            if email:
                try:
                    payment.receipt_email = normalize_email(email)
                except ValueError:
                    flash("That email address doesn't look right.", "error")
                    return redirect(url_for("closeout.receipt", event_id=event.id, payment_id=payment.id))
            _deliver_receipt(payment)
        elif action == "void":
            if not viewer.can_manage:
                abort(403)
            if payment.voided_at:
                flash("Already voided.", "info")
            else:
                handed_over = sum(1 for w in payment.wins if w.picked_up_at)
                payment.voided_at, payment.voided_by_id = utcnow(), current_user.id
                for w in list(payment.wins):
                    w.payment_id = None
                db.session.commit()
                flash("Payment voided. The items are back on the bidder's unpaid list.", "success")
                if handed_over:
                    flash(f"Heads up: {handed_over} of these items were already handed over at pickup.", "error")
        return redirect(url_for("closeout.receipt", event_id=event.id, payment_id=payment.id))
    return render_template(
        "closeout/receipt.html", event=event, payment=payment, viewer=viewer,
        done=request.args.get("done"),
    )


# ---------------------------------------------------------------- pickup


@bp.route("/<int:event_id>/pickup")
@event_access("checkout")
def pickup(event_id):
    event = g.event
    query = request.args.get("bidder", "").strip()
    member, matches = None, []
    if query:
        matches = event.find_bidders(query)
        if len(matches) == 1:
            member, matches = matches[0], []
        elif not matches:
            flash(f"No bidder matching “{query}” in this event.", "error")
    wins = sorted(member.wins, key=lambda w: w.item.sort_key) if member else []
    waiting = (
        WinningBid.query.join(Item)
        .filter(Item.event_id == event.id, WinningBid.payment_id.isnot(None), WinningBid.picked_up_at.is_(None))
        .all()
    )
    waiting_by_member = {}
    for w in waiting:
        waiting_by_member.setdefault(w.member, []).append(w)
    waiting_rows = sorted(waiting_by_member.items(), key=lambda kv: kv[0].bidder_number)
    return render_template(
        "closeout/pickup.html", event=event, viewer=g.member, member=member, matches=matches,
        wins=wins, query=query, waiting_rows=waiting_rows,
    )


@bp.route("/<int:event_id>/pickup/<int:member_id>", methods=["POST"])
@event_access("checkout")
def mark_picked_up(event_id, member_id):
    event = g.event
    member = EventMember.query.filter_by(id=member_id, event_id=event.id).first_or_404()
    ids = _id_list(request.form.getlist("win_id"))
    undo = request.form.get("action") == "undo"
    changed, blocked = 0, 0
    for w in member.wins:
        if w.id not in ids:
            continue
        if undo:
            if w.picked_up_at:
                w.picked_up_at, w.picked_up_by_id = None, None
                changed += 1
        elif w.payment_id is None:
            blocked += 1
        elif not w.picked_up_at:
            w.picked_up_at, w.picked_up_by_id = utcnow(), current_user.id
            changed += 1
    db.session.commit()
    if blocked:
        flash(f"{blocked} item(s) are NOT PAID and were not released. Send the bidder to checkout.", "error")
    if changed:
        flash(f"{'Un-marked' if undo else 'Handed over'} {changed} item(s) for #{member.bidder_number}.", "success")
    return redirect(url_for("closeout.pickup", event_id=event.id, bidder=member.bidder_number))
