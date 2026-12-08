"""Numbers for the per-event analytics page and the cross-event reports.

Everything is computed in Python from a handful of queries: events have at most a
few hundred items, so clarity beats clever SQL. Money stays in integer cents.
"""
import csv
import io
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import median

from .models import Bid, Event, Item, Payment, User


def _pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else None


def _value_ratio_bucket(amount, value):
    pct = 100.0 * amount / value
    for limit, label in ((50, "Under 50%"), (75, "50–75%"), (100, "75–100%"), (125, "100–125%")):
        if pct < limit:
            return label
    return "125%+"


RATIO_BUCKETS = ["Under 50%", "50–75%", "75–100%", "100–125%", "125%+"]
CHECKOUT_BUCKET_MINUTES = 10


def event_analytics(event):
    items = list(event.items)
    wins = [i.winning_bid for i in items if i.winning_bid]
    payments = [p for p in Payment.query.filter_by(event_id=event.id).all() if p.voided_at is None]
    bidders = event.bidders()

    gross = sum(w.amount_cents for w in wins)
    paid_wins = [w for w in wins if w.payment_id]
    collected_sub = sum(p.subtotal_cents for p in payments)
    tax = sum(p.tax_cents for p in payments)
    valued = [w for w in wins if w.item.value_cents]
    value_of_valued = sum(w.item.value_cents for w in valued)
    raised_on_valued = sum(w.amount_cents for w in valued)

    # Per table
    by_table = defaultdict(lambda: {"items": 0, "sold": 0, "gross": 0})
    for i in items:
        t = by_table[i.table_name or "No table"]
        t["items"] += 1
        if i.winning_bid:
            t["sold"] += 1
            t["gross"] += i.winning_bid.amount_cents
    tables = sorted(
        ({"name": k, **v, "sell_through": _pct(v["sold"], v["items"])} for k, v in by_table.items()),
        key=lambda r: -r["gross"],
    )

    # Winning bid as % of fair market value
    ratio_counts = Counter(_value_ratio_bucket(w.amount_cents, w.item.value_cents) for w in valued)

    # Bidder spend
    spend = defaultdict(lambda: {"items": 0, "cents": 0})
    for w in wins:
        s = spend[w.member]
        s["items"] += 1
        s["cents"] += w.amount_cents
    top_bidders = sorted(
        ({"member": m, **v} for m, v in spend.items()), key=lambda r: -r["cents"]
    )[:10]

    # Donors
    donors = defaultdict(lambda: {"items": 0, "sold": 0, "value": 0, "raised": 0})
    for i in items:
        if not i.donor:
            continue
        d = donors[i.donor]
        d["items"] += 1
        d["value"] += i.value_cents or 0
        if i.winning_bid:
            d["sold"] += 1
            d["raised"] += i.winning_bid.amount_cents
    top_donors = sorted(({"name": k, **v} for k, v in donors.items()), key=lambda r: -r["raised"])[:10]

    # Checkout throughput: payments per 10-minute window, starting at bidding close
    # (or the first payment if the close time wasn't recorded).
    pay_times = sorted(p.paid_at for p in payments)
    checkout = {"buckets": [], "median_minutes": None, "p90_minutes": None, "start": None}
    if pay_times:
        start = event.bidding_closed_at or pay_times[0]
        start = min(start, pay_times[0])
        mins = [(t - start).total_seconds() / 60 for t in pay_times]
        width = CHECKOUT_BUCKET_MINUTES
        n_buckets = int(max(mins) // width) + 1
        counts = Counter(int(m // width) for m in mins)
        checkout["buckets"] = [
            {"start": start + timedelta(minutes=b * width), "label": f"+{b * width}m", "count": counts.get(b, 0)}
            for b in range(min(n_buckets, 36))  # cap at 6 hours of buckets
        ]
        checkout["start"] = start
        if event.bidding_closed_at:
            checkout["median_minutes"] = round(median(mins))
            checkout["p90_minutes"] = round(sorted(mins)[int(0.9 * (len(mins) - 1))])

    methods = Counter()
    for p in payments:
        methods[p.method] += p.total_cents

    picked = sum(1 for w in paid_wins if w.picked_up_at)
    digital_bids = Bid.query.join(Item).filter(Item.event_id == event.id)
    bids_placed = digital_bids.count()
    bidders_bidding = digital_bids.with_entities(Bid.member_id).distinct().count()
    winners = {w.member_id for w in wins}

    return {
        "items": len(items),
        "sold": len(wins),
        "unsold": [i for i in items if not i.winning_bid],
        "sell_through": _pct(len(wins), len(items)),
        "gross": gross,
        "collected_subtotal": collected_sub,
        "collected_total": sum(p.total_cents for p in payments),
        "outstanding": gross - collected_sub,
        "tax": tax,
        "avg_bid": round(gross / len(wins)) if wins else None,
        "median_bid": round(median(w.amount_cents for w in wins)) if wins else None,
        "value_pct": _pct(raised_on_valued, value_of_valued),
        "valued_count": len(valued),
        "ratio_buckets": [{"label": b, "count": ratio_counts.get(b, 0)} for b in RATIO_BUCKETS],
        "bidders_registered": len(bidders),
        "bidders_won": len(winners),
        "participation": _pct(len(winners), len(bidders)),
        "payments": len(payments),
        "bids_placed": bids_placed,
        "bidders_bidding": bidders_bidding,
        "bids_per_item": round(bids_placed / len(items), 1) if items else None,
        "methods": [{"label": m.capitalize(), "cents": methods.get(m, 0)} for m in Payment.METHODS if methods.get(m)],
        "pickup_done": picked,
        "pickup_total": len(paid_wins),
        "pickup_pct": _pct(picked, len(paid_wins)),
        "tables": tables,
        "top_items": sorted(wins, key=lambda w: -w.amount_cents)[:10],
        "top_bidders": top_bidders,
        "top_donors": top_donors,
        "checkout": checkout,
    }


def cross_event_report(events):
    """Site-wide comparison for super users. `events` is already filtered."""
    rows = []
    bidder_events = defaultdict(set)   # user_id -> {event ids where they won something}
    bidder_spend = defaultdict(int)
    donor_raised = defaultdict(lambda: {"raised": 0, "events": set()})
    tax_free = defaultdict(lambda: defaultdict(list))  # org -> year -> [event names]

    for e in events:
        a = event_analytics(e)
        rows.append({"event": e, "a": a})
        for w in (i.winning_bid for i in e.items if i.winning_bid):
            bidder_events[w.member.user_id].add(e.id)
            bidder_spend[w.member.user_id] += w.amount_cents
            if w.item.donor:
                donor_raised[w.item.donor]["raised"] += w.amount_cents
                donor_raised[w.item.donor]["events"].add(e.id)
        if e.tax_exempt:
            year = (e.starts_at or e.created_at).year
            tax_free[e.display_org][year].append(e.name)

    users = {u.id: u for u in User.query.filter(User.id.in_(list(bidder_events))).all()} if bidder_events else {}
    repeat = [uid for uid, evs in bidder_events.items() if len(evs) > 1]
    top_bidders = sorted(
        ({"user": users[uid], "events": len(bidder_events[uid]), "cents": c} for uid, c in bidder_spend.items()),
        key=lambda r: -r["cents"],
    )[:15]
    top_donors = sorted(
        ({"name": k, "raised": v["raised"], "events": len(v["events"])} for k, v in donor_raised.items()),
        key=lambda r: -r["raised"],
    )[:15]
    tax_free_rows = sorted(
        ({"org": org, "year": y, "count": len(names), "events": names}
         for org, years in tax_free.items() for y, names in years.items()),
        key=lambda r: (-r["year"], r["org"]),
    )

    totals = {
        "events": len(rows),
        "items": sum(r["a"]["items"] for r in rows),
        "sold": sum(r["a"]["sold"] for r in rows),
        "gross": sum(r["a"]["gross"] for r in rows),
        "collected": sum(r["a"]["collected_total"] for r in rows),
        "outstanding": sum(r["a"]["outstanding"] for r in rows),
        "tax": sum(r["a"]["tax"] for r in rows),
        "winning_bidders": len(bidder_events),
        "repeat_bidders": len(repeat),
    }
    totals["sell_through"] = _pct(totals["sold"], totals["items"])
    return {"rows": rows, "totals": totals, "top_bidders": top_bidders, "top_donors": top_donors,
            "tax_free": tax_free_rows}


# ---------------------------------------------------------------- CSV


def _csv(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def _dollars(cents):
    return "" if cents is None else f"{cents / 100:.2f}"


def event_items_csv(event):
    rows = []
    for i in event.items:
        w = i.winning_bid
        p = w.payment if w and w.payment_id else None
        rows.append([
            i.item_number, i.title, i.donor or "", i.table_name or "", _dollars(i.value_cents),
            _dollars(i.starting_bid_cents),
            w.member.bidder_number if w else "", w.member.user.name if w else "", _dollars(w.amount_cents if w else None),
            "paid" if p else ("unpaid" if w else "no winner"), p.receipt_number if p else "", p.method if p else "",
            "yes" if w and w.picked_up_at else "",
        ])
    return _csv(
        ["item_number", "title", "donor", "table", "fair_market_value", "starting_bid", "bidder_number", "bidder_name",
         "winning_bid", "status", "receipt", "payment_method", "picked_up"],
        rows,
    )


def cross_event_csv(report):
    rows = []
    for r in report["rows"]:
        e, a = r["event"], r["a"]
        rows.append([
            e.id, e.name, e.display_org, (e.starts_at or e.created_at).date().isoformat(), e.status,
            "yes" if e.tax_exempt else "no", a["items"], a["sold"], a["sell_through"] or "", _dollars(a["gross"]),
            _dollars(a["collected_total"]), _dollars(a["outstanding"]), _dollars(a["tax"]), _dollars(a["avg_bid"]),
            a["value_pct"] or "", a["bidders_registered"], a["bidders_won"],
        ])
    return _csv(
        ["event_id", "event", "organization", "date", "status", "tax_free_day", "items", "sold", "sell_through_pct",
         "gross_winning_bids", "collected_incl_tax", "outstanding_pre_tax", "sales_tax", "avg_winning_bid",
         "pct_of_fair_value", "bidders_registered", "bidders_won"],
        rows,
    )


def events_for_report(date_from=None, date_to=None, org=None):
    events = Event.query.all()

    def when(e):
        return (e.starts_at or e.created_at).date()

    if date_from:
        events = [e for e in events if when(e) >= date_from]
    if date_to:
        events = [e for e in events if when(e) <= date_to]
    if org:
        events = [e for e in events if e.display_org == org]
    return sorted(events, key=when)


def all_organizations():
    return sorted({e.display_org for e in Event.query.all()})

