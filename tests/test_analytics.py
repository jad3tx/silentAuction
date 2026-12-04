"""Per-event analytics and cross-event reports."""
import csv
import io

from app.analytics import event_analytics
from app.extensions import db
from app.models import Event, EventMember, User

from .conftest import login, logout, register
from .test_flow import pay_data, setup_event


def _fill_event(client, event):
    """3 items with values; 2 sold to bob (one paid + picked up), 1 unsold."""
    for n, title, value, table, donor in [("1", "Quilt", "100", "T1", "Smiths"), ("2", "Wine", "200", "T1", "Bistro"),
                                         ("3", "Bike", "300", "T2", "Smiths")]:
        client.post(f"/events/{event.id}/items/new",
                    data={"item_number": n, "title": title, "value": value, "table_name": table, "donor": donor})
    client.post(f"/events/{event.id}/status", data={"status": "closed"})
    client.post(f"/events/{event.id}/entry", data={"item": ["1", "2"], "bidder": ["100", "101"], "amount": ["150", "100"]})
    bob = EventMember.query.filter_by(event_id=event.id, bidder_number=100).one()
    client.post(f"/events/{event.id}/checkout/{bob.id}/pay", data=pay_data(event, bob, method="card"))
    client.post(f"/events/{event.id}/pickup/{bob.id}", data={"win_id": [w.id for w in bob.wins]})


def test_event_numbers(client, app):
    event = setup_event(client, app)
    _fill_event(client, event)
    ev = db.session.get(Event, event.id)
    assert ev.bidding_closed_at is not None
    a = event_analytics(ev)
    assert (a["items"], a["sold"], a["sell_through"]) == (3, 2, 66.7)
    assert a["gross"] == 25000 and a["collected_subtotal"] == 15000 and a["outstanding"] == 10000
    assert a["tax"] == 1238 and a["collected_total"] == 16238          # 8.25% of $150, rounded
    assert a["avg_bid"] == 12500 and a["median_bid"] == 12500
    assert a["value_pct"] == 83.3                                     # $250 raised on $300 of value
    assert {b["label"]: b["count"] for b in a["ratio_buckets"]}["125%+"] == 1      # quilt at 150%
    assert {b["label"]: b["count"] for b in a["ratio_buckets"]}["50–75%"] == 1     # wine at 50%
    assert (a["bidders_won"], a["bidders_registered"]) == (2, 2)
    assert (a["pickup_done"], a["pickup_total"]) == (1, 1)
    assert [t["name"] for t in a["tables"]] == ["T1", "T2"] and a["tables"][1]["sell_through"] == 0.0
    assert a["methods"] == [{"label": "Card", "cents": 16238}]
    assert a["top_donors"][0]["name"] == "Smiths" and a["top_donors"][0]["raised"] == 15000
    assert sum(b["count"] for b in a["checkout"]["buckets"]) == 1 and a["checkout"]["median_minutes"] == 0


def test_event_page_and_csv(client, app):
    event = setup_event(client, app)
    _fill_event(client, event)
    r = client.get(f"/events/{event.id}/analytics")
    assert r.status_code == 200 and b"Checkout pace" in r.data and b"$250" in r.data
    assert b"2 of 3 items sold" in r.data and b"built-in method" not in r.data
    r = client.get(f"/events/{event.id}/analytics/items.csv")
    rows = list(csv.DictReader(io.StringIO(r.get_data(as_text=True))))
    assert r.mimetype == "text/csv" and len(rows) == 3
    assert rows[0]["status"] == "paid" and rows[0]["picked_up"] == "yes" and rows[2]["status"] == "no winner"


def test_analytics_access_rules(client, app):
    event = setup_event(client, app)
    logout(client)
    login(client, "val@x.com")      # volunteer
    assert client.get(f"/events/{event.id}/analytics").status_code == 403
    logout(client)
    login(client, "bob@x.com")      # bidder
    assert client.get(f"/events/{event.id}/analytics").status_code == 403
    assert client.get("/reports").status_code == 404
    logout(client)
    register(client, "stranger@x.com", "Stranger")
    assert client.get(f"/events/{event.id}/analytics").status_code == 404
    assert client.get("/reports").status_code == 404


def test_superuser_cross_event(client, app):
    event = setup_event(client, app)
    _fill_event(client, event)
    # A second event by someone else, on a tax-free day.
    logout(client)
    register(client, "other@x.com", "Other Org")
    client.post("/events/new", data={"name": "Fall Fundraiser", "organization": "Animal Shelter", "tax_rate": "8.25",
                                     "tax_exempt": "1", "starts_at": "2027-10-02T18:00"})
    logout(client)

    runner = app.test_cli_runner()
    assert "No account for admin@x.com" in runner.invoke(args=["set-superuser", "admin@x.com"]).output
    register(client, "admin@x.com", "Ada Admin")
    assert "now a super user" in runner.invoke(args=["set-superuser", "Admin@X.com"]).output
    db.session.expire_all()
    assert User.query.filter_by(email="admin@x.com").one().is_superuser

    r = client.get("/reports")
    assert r.status_code == 200
    assert b"Spring Gala" in r.data and b"Fall Fundraiser" in r.data and b"Tax-free day" in r.data
    assert b"Animal Shelter" in r.data
    # Super user can open any event's analytics without being a member.
    assert client.get(f"/events/{event.id}/analytics").status_code == 200
    # Filters + CSV
    r = client.get("/reports?org=Animal+Shelter")
    assert b"Fall Fundraiser" in r.data and b">Spring Gala<" not in r.data
    r = client.get("/reports.csv?from=2027-01-01")
    rows = list(csv.DictReader(io.StringIO(r.get_data(as_text=True))))
    assert [row["event"] for row in rows] == ["Fall Fundraiser"] and rows[0]["tax_free_day"] == "yes"
    assert client.get("/reports?from=not-a-date").status_code == 200

    # Removing the flag closes access again.
    runner.invoke(args=["set-superuser", "admin@x.com", "--off"])
    assert client.get("/reports").status_code == 404
