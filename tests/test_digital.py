"""Digital (QR) bidding, self-registration, auto winners and table TV displays."""
from datetime import timedelta

from app.extensions import db
from app.models import Bid, Event, EventMember, Item, User, WinningBid

from .conftest import login, logout, register
from .test_flow import setup_event


def make_digital(client, event, closes_in_minutes=60):
    from app.digital import local_now  # the event's time zone, as the app sees it

    closes = (local_now() + timedelta(minutes=closes_in_minutes)).strftime("%Y-%m-%dT%H:%M")
    client.post(f"/events/{event.id}/edit", data={"name": "Spring Gala", "tax_rate": "8.25", "bidding_mode": "digital",
                                                 "closes_at": closes})
    for n, title, table in [("1", "Quilt", "Table 1"), ("2", "Wine", "Table 1"), ("3", "Bike", "Table 2")]:
        client.post(f"/events/{event.id}/items/new",
                    data={"item_number": n, "title": title, "table_name": table, "starting_bid": "50", "min_increment": "10"})
    client.post(f"/events/{event.id}/status", data={"status": "bidding"})
    ev = db.session.get(Event, event.id)
    assert ev.is_digital and ev.join_token and ev.display_token
    return ev


def item(n):
    return Item.query.filter_by(item_number=n).one()


def bid(client, event, n, amount):
    return client.post(f"/events/{event.id}/items/{item(n).id}/bid", data={"amount": amount}, follow_redirects=True)


def test_qr_self_registration(client, app):
    event = setup_event(client, app)
    ev = make_digital(client, event)
    logout(client)
    register(client, "guest@x.com", "Gina Guest")
    url = f"/events/{ev.id}/items/{item('1').id}/bid"
    # Without the QR's join token a stranger can't see the event at all.
    assert client.get(url).status_code == 404
    r = client.get(f"{url}?j={ev.join_token}")
    assert r.status_code == 302 and "/join" in r.headers["Location"]
    r = client.get(r.headers["Location"])
    assert b"Join as Gina Guest" in r.data
    r = client.post(f"/events/{ev.id}/join", data={"j": ev.join_token, "next": url}, follow_redirects=True)
    assert b"Your bidder number is #102" in r.data and b"Quilt" in r.data
    # Wrong token: no membership created.
    logout(client)
    register(client, "sneaky@x.com", "Sneaky")
    client.post(f"/events/{ev.id}/join", data={"j": "wrong"})
    assert User.query.filter_by(email="sneaky@x.com").one().membership(ev) is None


def test_bid_rules(client, app):
    event = setup_event(client, app)
    ev = make_digital(client, event)
    logout(client)
    login(client, "bob@x.com")                      # bidder #100
    assert b"at least $50.00" in bid(client, ev, "1", "40").data
    assert b"high bidder at $50.00" in bid(client, ev, "1", "50").data
    assert b"already the highest bidder" in bid(client, ev, "1", "70").data
    assert b"not a valid amount" in bid(client, ev, "1", "abc").data
    r = client.get(f"/events/{ev.id}/items/{item('1').id}/status.json").get_json()
    assert r["current"] == 5000 and r["leader"] == 100 and r["you_lead"] and r["next_min"] == 6000 and r["open"]
    logout(client)
    login(client, "amy@x.com")                      # bidder #101
    assert b"at least $60.00" in bid(client, ev, "1", "55").data
    assert b"high bidder at $75.00" in bid(client, ev, "1", "75").data
    r = client.get(f"/events/{ev.id}/my-bids")
    assert b"Quilt" in r.data and b"Winning" in r.data
    logout(client)
    login(client, "bob@x.com")
    r = client.get(f"/events/{ev.id}/my-bids")
    assert b"Outbid" in r.data and b"Bid again" in r.data
    r = client.get(f"/events/{ev.id}/items/{item('1').id}/bid")
    assert b"You&#39;ve been outbid" in r.data or b"You've been outbid" in r.data
    # Volunteers without a bidder number can't bid.
    logout(client)
    login(client, "val@x.com")
    assert b"need a bidder number" in bid(client, ev, "2", "100").data
    assert Bid.query.count() == 2


def test_bidding_stops_at_close_time_and_status(client, app):
    event = setup_event(client, app)
    ev = make_digital(client, event, closes_in_minutes=-1)   # close time already passed
    logout(client)
    login(client, "bob@x.com")
    assert b"Bidding is closed" in bid(client, ev, "1", "50").data
    logout(client)
    login(client, "owner@x.com")
    client.post(f"/events/{ev.id}/edit", data={"name": "Spring Gala", "tax_rate": "8.25", "bidding_mode": "digital"})
    client.post(f"/events/{ev.id}/status", data={"status": "setup"})
    logout(client)
    login(client, "bob@x.com")
    assert b"Bidding is closed" in bid(client, ev, "1", "50").data
    assert Bid.query.count() == 0


def test_race_lost_while_bidding(client, app, monkeypatch):
    """Another bid commits between our minimum check and our insert."""
    event = setup_event(client, app)
    ev = make_digital(client, event)
    amy = EventMember.query.filter_by(event_id=ev.id, bidder_number=101).one()
    quilt = item("1")
    monkeypatch.setattr(Item, "high_bid", property(lambda self: None))   # stale view: "no bids yet"
    db.session.add(Bid(item_id=quilt.id, member_id=amy.id, amount_cents=9000))
    db.session.commit()
    logout(client)
    login(client, "bob@x.com")
    assert b"outbid you while you were bidding" in bid(client, ev, "1", "60").data
    assert b"bid that exact amount" in bid(client, ev, "1", "90").data
    monkeypatch.undo()
    assert [b.amount_cents for b in Bid.query.all()] == [9000]


def test_close_fills_winners_from_bids(client, app):
    event = setup_event(client, app)
    ev = make_digital(client, event)
    logout(client)
    login(client, "bob@x.com")
    bid(client, ev, "1", "50")
    bid(client, ev, "2", "60")
    logout(client)
    login(client, "amy@x.com")
    bid(client, ev, "1", "80")
    logout(client)
    login(client, "owner@x.com")
    # A manager already recorded item 2 by hand (e.g. a paper bid): it must be left alone.
    client.post(f"/events/{ev.id}/results/{item('2').id}", data={"bidder": "101", "amount": "65"})
    r = client.post(f"/events/{ev.id}/status", data={"status": "closed"}, follow_redirects=True)
    assert b"1 winning bid filled in from digital bids" in r.data
    w1, w2 = item("1").winning_bid, item("2").winning_bid
    assert (w1.member.bidder_number, w1.amount_cents) == (101, 8000)
    assert (w2.member.bidder_number, w2.amount_cents) == (101, 6500)
    assert item("3").winning_bid is None
    # Checkout works off those winners as usual.
    r = client.get(f"/events/{ev.id}/checkout?bidder=101")
    assert b"$145.00" in r.data


def test_table_displays(client, app):
    event = setup_event(client, app)
    ev = make_digital(client, event)
    logout(client)
    login(client, "bob@x.com")
    bid(client, ev, "1", "50")
    logout(client)   # TVs are not signed in
    base = f"/display/{ev.id}/{ev.display_token}"
    assert client.get(f"/display/{ev.id}/wrong").status_code == 404
    r = client.get(f"{base}?table=Table+1")
    assert r.status_code == 200 and b"Quilt" in r.data and b"Wine" in r.data and b"Bike" not in r.data
    assert b"<svg" in r.data and b"$50.00" in r.data and b"#100" in r.data
    d = client.get(f"{base}/data.json?table=Table+1").get_json()
    assert d["open"] and d["items"]["1"]["leader"] == 100 and d["items"]["2"]["current"] is None
    assert set(d["items"]) == {"1", "2"} and 3480 <= d["remaining"] <= 3600
    assert set(client.get(f"{base}/data.json").get_json()["items"]) == {"1", "2", "3"}
    # Managers see the links and can rotate them.
    login(client, "owner@x.com")
    r = client.get(f"/events/{ev.id}/displays")
    assert b"Table 1" in r.data and b"Table 2" in r.data and ev.display_token.encode() in r.data
    old = ev.display_token
    client.post(f"/events/{ev.id}/displays", data={"action": "new_link"})
    db.session.expire_all()
    assert db.session.get(Event, ev.id).display_token != old
    assert client.get(base).status_code == 404


def test_qr_cards_and_permissions(client, app):
    event = setup_event(client, app)
    ev = make_digital(client, event)
    r = client.get(f"/events/{ev.id}/qr-cards")
    assert r.status_code == 200 and r.data.count(b"<svg") == 4   # join poster + 3 items
    assert b"Scan to bid" in r.data
    logout(client)
    login(client, "val@x.com")
    assert client.get(f"/events/{ev.id}/qr-cards").status_code == 403
    assert client.get(f"/events/{ev.id}/displays").status_code == 403


def test_paper_events_ignore_digital_routes(client, app):
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/items/new", data={"item_number": "1", "title": "Quilt"})
    ev = db.session.get(Event, event.id)
    assert not ev.is_digital
    r = client.get(f"/events/{ev.id}/items/{item('1').id}/bid")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/events/{ev.id}/items")
    assert client.get(f"/events/{ev.id}/join?j=anything").status_code == 404
    assert client.get(f"/display/{ev.id}/anything").status_code == 404
