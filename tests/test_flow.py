from pathlib import Path

from app.extensions import db
from app.models import Event, EventMember, Item, Payment, User, WinningBid
from app.money import fmt_money, parse_money, tax_for

from .conftest import login, logout, register


def pay_data(event, member, **extra):
    """Form fields exactly as the checkout page sends them."""
    from app.closeout import compute_bill

    bill = compute_bill(db.session.get(Event, event.id), member)
    data = {"win_id": [w.id for w in bill["wins"]], "total": str(bill["total"]), "method": "cash",
            "email": member.user.email}
    data.update(extra)
    return data


def test_money_helpers():
    assert parse_money("$1,234.50") == 123450
    assert parse_money("20") == 2000
    assert parse_money("") is None
    assert fmt_money(123450) == "$1,234.50"
    assert tax_for(10000, 825) == 825
    assert tax_for(1999, 825) == 165  # 164.9175 -> 165


def setup_event(client, app):
    """Owner creates an event, two bidders + one volunteer register and are shared in."""
    for email, name in [("bob@x.com", "Bob Bidder"), ("amy@x.com", "Amy Auction"), ("val@x.com", "Val Volunteer")]:
        register(client, email, name)
        logout(client)
    register(client, "owner@x.com", "Olivia Owner")
    r = client.post("/events/new", data={"name": "Spring Gala", "organization": "Friends of the Library",
                                         "tax_rate": "8.25", "first_bidder_number": "100"}, follow_redirects=True)
    assert b"Spring Gala" in r.data
    event = Event.query.one()
    r = client.post(f"/events/{event.id}/people", data={"emails": "bob@x.com, amy@x.com\nnobody@x.com", "role": "bidder"},
                    follow_redirects=True)
    assert b"No registered account for: nobody@x.com" in r.data
    client.post(f"/events/{event.id}/people", data={"emails": "val@x.com", "role": "volunteer"})
    return event


def test_full_flow(client, app):
    event = setup_event(client, app)
    bob = EventMember.query.join(User).filter(User.email == "bob@x.com").one()
    amy = EventMember.query.join(User).filter(User.email == "amy@x.com").one()
    val = EventMember.query.join(User).filter(User.email == "val@x.com").one()
    assert (bob.bidder_number, amy.bidder_number, val.bidder_number) == (100, 101, None)
    assert val.role == "volunteer"

    # Items via spreadsheet paste (with header), plus one by form.
    paste = "Item #\tTitle\tDonor\tValue\tStarting bid\nA1\tLake weekend\tSmiths\t600\t200\nA2\tWine basket\t\t150\t50\nA10\tGolf for four\t\t400\t100\n"
    r = client.post(f"/events/{event.id}/items/import", data={"data": paste}, follow_redirects=True)
    assert b"Imported 3 items" in r.data
    r = client.post(f"/events/{event.id}/items/new", data={"item_number": "b5", "title": "Spa day", "value": "$120"},
                    follow_redirects=True)
    assert Item.query.filter_by(item_number="B5").one().value_cents == 12000
    # natural sort
    assert [i.item_number for i in db.session.get(Event, event.id).items] == ["A1", "A2", "A10", "B5"]

    r = client.get(f"/events/{event.id}/bidsheets")
    assert r.status_code == 200 and b"Lake weekend" in r.data

    client.post(f"/events/{event.id}/status", data={"status": "bidding"})
    client.post(f"/events/{event.id}/status", data={"status": "closed"})
    logout(client)

    # Volunteer does bulk entry, with some bad rows.
    login(client, "val@x.com")
    r = client.post(f"/events/{event.id}/entry", data={
        "item": ["a1", "A2", "A10", "ZZ", "B5", "A1", ""],
        "bidder": ["100", "100", "101", "100", "999", "101", ""],
        "amount": ["250", "$75.50", "300", "10", "50", "1", ""],
    }, follow_redirects=True)
    assert b"Saved 3 winning bids" in r.data
    assert b"No item #ZZ" in r.data
    assert b"No bidder #999" in r.data
    assert b"entered twice" in r.data
    assert WinningBid.query.count() == 3

    # Re-entering an identical row is harmless; a conflicting row is rejected.
    r = client.post(f"/events/{event.id}/entry", data={"item": ["A1", "A2"], "bidder": ["100", "101"], "amount": ["250", "80"]},
                    follow_redirects=True)
    assert b"already recorded" in r.data
    assert WinningBid.query.count() == 3

    # Fix B5 from the results page.
    b5 = Item.query.filter_by(item_number="B5").one()
    client.post(f"/events/{event.id}/results/{b5.id}", data={"bidder": "101", "amount": "60"})
    assert b5.winning_bid.amount_cents == 6000

    # Checkout bob: 250 + 75.50 = 325.50, tax 8.25% = 26.85 → 352.35
    r = client.get(f"/events/{event.id}/checkout?bidder=100")
    assert b"$325.50" in r.data and b"$26.85" in r.data and b"$352.35" in r.data
    stale = pay_data(event, bob, method="card", reference="4242")
    r = client.post(f"/events/{event.id}/checkout/{bob.id}/pay", data=stale, follow_redirects=True)
    assert b"Receipt emailed to bob@x.com" in r.data
    p = Payment.query.one()
    assert (p.subtotal_cents, p.tax_cents, p.total_cents) == (32550, 2685, 35235)
    eml = list(Path(app.config["OUTBOX_DIR"]).glob("*.eml"))
    assert len(eml) == 1 and b"352.35" in eml[0].read_bytes()

    # Paying twice is blocked (stale win list).
    r = client.post(f"/events/{event.id}/checkout/{bob.id}/pay", data=stale, follow_redirects=True)
    assert Payment.query.count() == 1

    # Paid items can't be edited.
    a1 = Item.query.filter_by(item_number="A1").one()
    r = client.post(f"/events/{event.id}/results/{a1.id}", data={"action": "clear"}, follow_redirects=True)
    assert b"already paid" in r.data

    # Volunteers can't manage people or void.
    assert client.get(f"/events/{event.id}/people").status_code == 403
    r = client.post(f"/events/{event.id}/payments/{p.id}", data={"action": "void"})
    assert r.status_code == 403
    logout(client)

    # Bidder sees their own receipt but not checkout tools or others' receipts.
    login(client, "bob@x.com")
    assert client.get(f"/events/{event.id}/payments/{p.id}").status_code == 200
    assert client.get(f"/events/{event.id}/checkout").status_code == 403
    logout(client)
    login(client, "amy@x.com")
    assert client.get(f"/events/{event.id}/payments/{p.id}").status_code == 404
    logout(client)

    # Owner voids it: items go back to unpaid.
    login(client, "owner@x.com")
    client.post(f"/events/{event.id}/payments/{p.id}", data={"action": "void"})
    assert len(bob.unpaid_wins()) == 2
    assert db.session.get(Payment, p.id).voided_at is not None


def test_tax_free_day(client, app):
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/edit", data={"name": "Spring Gala", "tax_rate": "8.25", "tax_exempt": "1"})
    assert db.session.get(Event, event.id).tax_exempt
    client.post(f"/events/{event.id}/items/new", data={"item_number": "1", "title": "Quilt"})
    client.post(f"/events/{event.id}/entry", data={"item": ["1"], "bidder": ["100"], "amount": ["100"]})
    bob = EventMember.query.filter_by(event_id=event.id, bidder_number=100).one()
    client.post(f"/events/{event.id}/checkout/{bob.id}/pay", data=pay_data(event, bob))
    p = Payment.query.one()
    assert (p.tax_cents, p.total_cents, p.tax_exempt) == (0, 10000, True)


def test_non_members_cannot_see_event(client, app):
    event = setup_event(client, app)
    logout(client)
    register(client, "stranger@x.com", "Stranger")
    assert client.get(f"/events/{event.id}").status_code == 404
    assert client.get(f"/events/{event.id}/items").status_code == 404


def test_pages_render(client, app):
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/items/new", data={"item_number": "1", "title": "Quilt <script>"})
    for path in ["", "/edit", "/people", "/items", "/items/import", "/bidsheets", "/bidders/print",
                 "/entry", "/entry?saved=1", "/results", "/results?show=missing", "/checkout", "/checkout?bidder=100",
                 "/pickup", "/pickup?bidder=100", "/payments"]:
        r = client.get(f"/events/{event.id}{path}")
        assert r.status_code == 200, path
    r = client.get(f"/events/{event.id}/entry")
    assert b"</script>\"" not in r.data and b"Quilt \\u003cscript>" in r.data
    assert client.get("/events/").status_code == 200
    assert client.get("/account").status_code == 200


def test_name_lookup_and_pickup(client, app):
    event = setup_event(client, app)
    for n, t in [("1", "Quilt"), ("2", "Wine"), ("3", "Bike")]:
        client.post(f"/events/{event.id}/items/new", data={"item_number": n, "title": t, "table_name": "T1"})
    client.post(f"/events/{event.id}/entry", data={"item": ["1", "2", "3"], "bidder": ["100", "100", "101"],
                                                   "amount": ["10", "20", "30"]})
    # Lookup by partial name, by "#100", and an ambiguous query listing several bidders.
    r = client.get(f"/events/{event.id}/checkout?bidder=bob")
    assert b"Bob Bidder" in r.data and b"$30.00" in r.data  # 10 + 20 subtotal
    r = client.get(f"/events/{event.id}/checkout?bidder=%23100")
    assert b"$30.00" in r.data
    r = client.get(f"/events/{event.id}/checkout?bidder=x.com")
    assert b"Which bidder?" in r.data

    bob = EventMember.query.filter_by(event_id=event.id, bidder_number=100).one()
    amy = EventMember.query.filter_by(event_id=event.id, bidder_number=101).one()

    # Unpaid items are never released at pickup.
    r = client.get(f"/events/{event.id}/pickup?bidder=100")
    assert b"NOT PAID" in r.data
    r = client.post(f"/events/{event.id}/pickup/{bob.id}", data={"win_id": [w.id for w in bob.wins]},
                    follow_redirects=True)
    assert b"were not released" in r.data
    assert all(w.picked_up_at is None for w in bob.wins)

    client.post(f"/events/{event.id}/checkout/{bob.id}/pay", data=pay_data(event, bob))
    r = client.get(f"/events/{event.id}/pickup?bidder=Bob")
    assert b"PAID: hand over 2 items" in r.data
    assert b"Paid, not collected (1)" in r.data

    # Hand over one item, then the other; then undo.
    first = sorted(bob.wins, key=lambda w: w.item.sort_key)[0]
    client.post(f"/events/{event.id}/pickup/{bob.id}", data={"win_id": [first.id]})
    assert first.picked_up_at is not None
    client.post(f"/events/{event.id}/pickup/{bob.id}", data={"win_id": [w.id for w in bob.wins]})
    r = client.get(f"/events/{event.id}/pickup?bidder=100")
    assert b"All items already picked up" in r.data and b"Paid, not collected (0)" in r.data
    client.post(f"/events/{event.id}/pickup/{bob.id}", data={"win_id": [w.id for w in bob.wins], "action": "undo"})
    assert all(w.picked_up_at is None for w in bob.wins)

    # Amy (other bidder) is still unpaid and her items can't be marked through Bob's URL.
    client.post(f"/events/{event.id}/pickup/{bob.id}", data={"win_id": [w.id for w in amy.wins]})
    assert all(w.picked_up_at is None for w in amy.wins)
