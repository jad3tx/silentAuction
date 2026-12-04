"""`flask seed-demo`: a realistic practice event for training volunteers / dry runs."""
import random

import click

from .extensions import db
from .models import Event, EventMember, Item, User

TITLES = [
    "Weekend at the Lake House", "Wine Lover's Basket", "Golf for Four at Barton Creek", "Spa Day for Two",
    "Signed Longhorns Football", "Chef's Table Dinner", "Handmade Quilt", "Kayak Rental Package",
    "Family Photo Session", "Bourbon Tasting Kit", "Kids' Art Camp Week", "Hill Country BBQ Feast",
    "Yoga Studio 10-Pack", "Coffee Lover's Bundle", "Season Theater Tickets", "Vintage Record Player",
]


@click.command("seed-demo")
@click.option("--items", default=40, show_default=True)
@click.option("--bidders", default=30, show_default=True)
@click.option("--password", default="demo-pass-123", show_default=True)
def seed_demo(items, bidders, password):
    """Create a demo event with an owner, a volunteer, bidders and items."""
    rng = random.Random(7)

    def user(email, name):
        u = User.query.filter_by(email=email).first()
        if not u:
            u = User(email=email, name=name)
            u.set_password(password)
            db.session.add(u)
        return u

    owner = user("chair@demo.example.com", "Casey Chair")
    vol = user("volunteer@demo.example.com", "Val Volunteer")
    db.session.flush()
    event = Event(owner_id=owner.id, name="Demo Spring Gala", organization="Friends of the Library",
                  location="Community Hall", status="closed", next_bidder_number=101)
    db.session.add(event)
    db.session.add(EventMember(event=event, user_id=owner.id, role="manager"))
    db.session.add(EventMember(event=event, user_id=vol.id, role="volunteer"))
    first = ["Ana", "Ben", "Cara", "Dev", "Eli", "Fay", "Gus", "Hana", "Ivan", "Jo", "Kai", "Lena", "Max", "Nia", "Omar"]
    last = ["Smith", "Garcia", "Nguyen", "Patel", "Brown", "Lopez", "Kim", "Davis", "Moore", "Reyes"]
    db.session.flush()
    for i in range(bidders):
        u = user(f"bidder{i + 1}@demo.example.com", f"{rng.choice(first)} {rng.choice(last)}")
        db.session.flush()
        m = EventMember(event=event, user_id=u.id, role="bidder")
        db.session.add(m)
        db.session.flush()
        event.assign_bidder_number(m)
    for n in range(1, items + 1):
        value = rng.choice([50, 75, 100, 150, 200, 300, 500, 800])
        it = Item(event=event, title=f"{TITLES[(n - 1) % len(TITLES)]}" + (f" #{(n - 1) // len(TITLES) + 1}" if n > len(TITLES) else ""),
                  table_name=f"Table {(n - 1) // 10 + 1}", value_cents=value * 100, starting_bid_cents=value * 40,
                  min_increment_cents=500, donor=rng.choice(["Local Bistro", "The Smiths", "Hill Country Co.", None]))
        it.set_number(str(100 + n))
        db.session.add(it)
    db.session.commit()
    click.echo(f"Demo event {event.id} created. Log in as chair@demo.example.com or volunteer@demo.example.com / {password}")
