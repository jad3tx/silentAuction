"""Regression tests for the code-review findings and journey-map gaps."""
import re
from pathlib import Path

from app.extensions import db
from app.models import Event, EventMember, Item, Payment, User, WinningBid

from .conftest import login, logout, register
from .test_flow import pay_data, setup_event


def _outbox(app):
    return sorted(Path(app.config["OUTBOX_DIR"]).glob("*.eml"))


def _mail_text(path):
    import email
    from email import policy

    msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    return msg.get_body(("plain",)).get_content()


def test_bad_input_never_500s(client, app):
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/items/new", data={"item_number": "1", "title": "Quilt"})
    for amount in ["nan", "Infinity", "1e30", "-5", "99999999999"]:
        r = client.post(f"/events/{event.id}/entry", data={"item": ["1"], "bidder": ["100"], "amount": [amount]})
        assert r.status_code == 200, amount
    for bidder in ["²", "١٢", "12a"]:
        r = client.post(f"/events/{event.id}/entry", data={"item": ["1"], "bidder": [bidder], "amount": ["5"]})
        assert r.status_code == 200 and b"must be a number" in r.data
        assert client.get(f"/events/{event.id}/checkout?bidder={bidder}").status_code == 200
    item = Item.query.one()
    r = client.post(f"/events/{event.id}/results/{item.id}", data={"bidder": "²", "amount": "5"})
    assert r.status_code == 302
    assert WinningBid.query.count() == 0


def test_results_redirect_is_local_only(client, app):
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/items/new", data={"item_number": "1", "title": "Quilt"})
    item = Item.query.one()
    for evil in ["https://evil.com/", "//evil.com/", "/\\evil.com"]:
        r = client.post(f"/events/{event.id}/results/{item.id}", data={"bidder": "100", "amount": "5", "next": evil})
        assert r.headers["Location"].endswith(f"/events/{event.id}/results"), evil


def test_user_names_never_reach_inline_js(client, app):
    register(client, "evil@x.com", "x');alert(1)//")
    logout(client)
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/people", data={"emails": "evil@x.com", "role": "bidder"})
    html = client.get(f"/events/{event.id}/people").get_data(as_text=True)
    assert "onsubmit" not in html and "onclick=\"return confirm" not in html
    assert 'data-confirm="Remove x&#39;);alert(1)// from this event?"' in html


def test_payment_lines_survive_void_and_receipt_shows_fmv(client, app):
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/items/new", data={"item_number": "1", "title": "Quilt", "value": "100"})
    client.post(f"/events/{event.id}/items/new", data={"item_number": "2", "title": "Mystery box"})
    client.post(f"/events/{event.id}/entry", data={"item": ["1", "2"], "bidder": ["100", "100"], "amount": ["250", "40"]})
    bob = EventMember.query.filter_by(event_id=event.id, bidder_number=100).one()
    client.post(f"/events/{event.id}/checkout/{bob.id}/pay", data=pay_data(event, bob))
    p = Payment.query.one()
    assert [ln.item_number for ln in p.lines] == ["1", "2"]
    assert p.fmv_summary == {"value": 10000, "excess": 15000, "complete": False}
    mail = _mail_text(_outbox(app)[-1])
    assert "Estimated fair market value of goods received: $100.00" in mail
    assert "$150.00" in mail

    # Hand over, then void: lines stay on the record, resend is refused, warning shown.
    client.post(f"/events/{event.id}/pickup/{bob.id}", data={"win_id": [w.id for w in bob.wins]})
    r = client.post(f"/events/{event.id}/payments/{p.id}", data={"action": "void"}, follow_redirects=True)
    assert b"already handed over" in r.data
    r = client.get(f"/events/{event.id}/payments/{p.id}")
    assert b"Quilt" in r.data and b"Mystery box" in r.data and b"voided" in r.data
    n = len(_outbox(app))
    r = client.post(f"/events/{event.id}/payments/{p.id}", data={"action": "resend"}, follow_redirects=True)
    assert b"no receipt to send" in r.data and len(_outbox(app)) == n


def test_changed_total_is_rejected(client, app):
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/items/new", data={"item_number": "1", "title": "Quilt"})
    client.post(f"/events/{event.id}/entry", data={"item": ["1"], "bidder": ["100"], "amount": ["100"]})
    bob = EventMember.query.filter_by(event_id=event.id, bidder_number=100).one()
    data = pay_data(event, bob)  # total includes 8.25% tax
    client.post(f"/events/{event.id}/edit", data={"name": "Spring Gala", "tax_rate": "8.25", "tax_exempt": "1"})
    r = client.post(f"/events/{event.id}/checkout/{bob.id}/pay", data=data, follow_redirects=True)
    assert b"changed while you were on the page" in r.data
    assert Payment.query.count() == 0


def test_claim_is_atomic(client, app, monkeypatch):
    """Simulate another station paying between our bill computation and our claim."""
    event = setup_event(client, app)
    client.post(f"/events/{event.id}/items/new", data={"item_number": "1", "title": "Quilt"})
    client.post(f"/events/{event.id}/entry", data={"item": ["1"], "bidder": ["100"], "amount": ["100"]})
    bob = EventMember.query.filter_by(event_id=event.id, bidder_number=100).one()
    data = pay_data(event, bob)

    from app import closeout

    real = closeout.compute_bill

    def racing_compute_bill(ev, member):
        bill = real(ev, member)
        other = Payment(event_id=ev.id, member_id=member.id, subtotal_cents=1, tax_rate_bp=0, tax_cents=0,
                        total_cents=1, method="cash")
        db.session.add(other)
        db.session.flush()
        WinningBid.query.update({"payment_id": other.id})
        db.session.commit()
        return bill

    monkeypatch.setattr(closeout, "compute_bill", racing_compute_bill)
    r = client.post(f"/events/{event.id}/checkout/{bob.id}/pay", data=data)
    monkeypatch.undo()
    assert b"just paid at another station" in client.get(r.headers["Location"]).data
    assert Payment.query.count() == 1  # only the "other station's" payment


def test_walk_in_and_set_password(client, app):
    event = setup_event(client, app)
    logout(client)
    login(client, "val@x.com")  # volunteers run the registration desk
    r = client.post(f"/events/{event.id}/walk-in", data={"email": "Guest@Example.com", "name": "Gail Guest"},
                    follow_redirects=True)
    assert b"#102" in r.data and b"New guest registered" in r.data
    gail = User.query.filter_by(email="guest@example.com").one()
    assert gail.membership(db.session.get(Event, event.id)).bidder_number == 102
    # Registering an existing bidder again just shows their number.
    r = client.post(f"/events/{event.id}/walk-in", data={"email": "bob@x.com"}, follow_redirects=True)
    assert b"#100" in r.data and b"Already registered" in r.data
    logout(client)

    mail = _mail_text(_outbox(app)[-1])
    link = re.search(r"http://localhost(/set-password/invite/\S+)", mail).group(1)
    r = client.post(link, data={"password": "newpass123", "confirm": "newpass123"}, follow_redirects=True)
    assert b"Password set" in r.data
    logout(client)
    assert b"My events" in login(client, "guest@example.com", "newpass123").data
    logout(client)
    # The link is single-use.
    r = client.get(link, follow_redirects=True)
    assert b"expired or was already used" in r.data


def test_forgot_password(client, app):
    register(client, "pat@x.com", "Pat")
    logout(client)
    r = client.post("/forgot", data={"email": "nobody@x.com"}, follow_redirects=True)
    assert b"If that email has an account" in r.data and not _outbox(app)
    client.post("/forgot", data={"email": "pat@x.com"})
    link = re.search(r"http://localhost(/set-password/reset/\S+)", _mail_text(_outbox(app)[-1])).group(1)
    client.post(link, data={"password": "brandnew99", "confirm": "brandnew99"})
    logout(client)
    assert b"My events" in login(client, "pat@x.com", "brandnew99").data


def test_bidders_cannot_use_walk_in(client, app):
    event = setup_event(client, app)
    logout(client)
    login(client, "bob@x.com")
    assert client.get(f"/events/{event.id}/walk-in").status_code == 403
