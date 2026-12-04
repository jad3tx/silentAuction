from datetime import datetime, timezone

from flask_login import UserMixin
from sqlalchemy import UniqueConstraint, func
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db, login_manager


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(40))
    password_hash = db.Column(db.String(255), nullable=False)
    is_superuser = db.Column(db.Boolean, default=False, nullable=False, server_default="0")
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    memberships = db.relationship("EventMember", back_populates="user", lazy="dynamic")

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

    def membership(self, event):
        return EventMember.query.filter_by(event_id=event.id, user_id=self.id).first()


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class Event(db.Model):
    STATUSES = ("setup", "bidding", "closed", "complete")
    STATUS_LABELS = {
        "setup": "Setting up",
        "bidding": "Bidding open",
        "closed": "Bidding closed – checkout",
        "complete": "Complete",
    }

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    organization = db.Column(db.String(200))  # charity name shown on receipts
    description = db.Column(db.Text)
    location = db.Column(db.String(255))
    starts_at = db.Column(db.DateTime)
    closes_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), default="setup", nullable=False)
    tax_rate_bp = db.Column(db.Integer, default=825, nullable=False)  # 825 = 8.25%
    tax_exempt = db.Column(db.Boolean, default=False, nullable=False)  # designated tax-free day
    next_bidder_number = db.Column(db.Integer, default=101, nullable=False)
    receipt_footer = db.Column(db.Text)
    bidding_closed_at = db.Column(db.DateTime)  # set when status first moves to "closed"
    bidding_mode = db.Column(db.String(10), default="paper", nullable=False, server_default="paper")  # paper|digital
    display_token = db.Column(db.String(40))  # secret in table-TV URLs
    join_token = db.Column(db.String(40))     # secret in item QR codes, lets guests self-register
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    owner = db.relationship("User")
    members = db.relationship("EventMember", back_populates="event", cascade="all, delete-orphan")
    items = db.relationship(
        "Item", back_populates="event", cascade="all, delete-orphan", order_by="Item.sort_key"
    )

    @property
    def is_digital(self):
        return self.bidding_mode == "digital"

    def ensure_tokens(self):
        import secrets

        if not self.display_token:
            self.display_token = secrets.token_urlsafe(18)
        if not self.join_token:
            self.join_token = secrets.token_urlsafe(12)

    @property
    def status_label(self):
        return self.STATUS_LABELS.get(self.status, self.status)

    @property
    def effective_tax_bp(self):
        return 0 if self.tax_exempt else self.tax_rate_bp

    @property
    def display_org(self):
        return self.organization or self.name

    def bidders(self):
        return (
            EventMember.query.filter(
                EventMember.event_id == self.id, EventMember.bidder_number.isnot(None)
            )
            .order_by(EventMember.bidder_number)
            .all()
        )

    def find_bidders(self, query, limit=20):
        """Look up bidders by number ("112" or "#112") or by part of their name/email."""
        from .money import parse_int

        q = (query or "").strip().lstrip("#")
        if not q:
            return []
        number = parse_int(q)
        if number is not None:
            m = self.member_by_bidder_number(number)
            return [m] if m else []
        like = f"%{q.lower()}%"
        return (
            EventMember.query.join(User)
            .filter(
                EventMember.event_id == self.id,
                EventMember.bidder_number.isnot(None),
                db.or_(func.lower(User.name).like(like), func.lower(User.email).like(like)),
            )
            .order_by(EventMember.bidder_number)
            .limit(limit)
            .all()
        )

    def member_by_bidder_number(self, number):
        return EventMember.query.filter_by(event_id=self.id, bidder_number=number).first()

    def item_by_number(self, number):
        return Item.query.filter_by(event_id=self.id, item_number=Item.normalize(number)).first()

    def assign_bidder_number(self, member):
        if member.bidder_number is None:
            taken = {
                n for (n,) in db.session.query(EventMember.bidder_number)
                .filter(EventMember.event_id == self.id, EventMember.bidder_number.isnot(None))
            }
            n = self.next_bidder_number
            while n in taken:
                n += 1
            member.bidder_number = n
            self.next_bidder_number = n + 1
        return member.bidder_number


class EventMember(db.Model):
    """A registered user's participation in an event.

    role controls permissions: manager (everything), volunteer (bulk entry +
    checkout), bidder (view only). Anyone with a bidder_number can win items.
    """

    ROLES = ("manager", "volunteer", "bidder")

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    role = db.Column(db.String(20), default="bidder", nullable=False)
    bidder_number = db.Column(db.Integer)
    joined_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    event = db.relationship("Event", back_populates="members")
    user = db.relationship("User", back_populates="memberships")
    wins = db.relationship("WinningBid", back_populates="member")

    __table_args__ = (
        UniqueConstraint("event_id", "user_id", name="uq_member_event_user"),
        UniqueConstraint("event_id", "bidder_number", name="uq_member_event_bidder"),
    )

    @property
    def can_manage(self):
        return self.role == "manager"

    @property
    def can_run_checkout(self):
        return self.role in ("manager", "volunteer")

    def unpaid_wins(self):
        return [w for w in self.wins if w.payment_id is None]


class Item(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    item_number = db.Column(db.String(20), nullable=False)
    sort_key = db.Column(db.String(40), nullable=False, default="")
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    donor = db.Column(db.String(200))
    table_name = db.Column(db.String(60))
    value_cents = db.Column(db.Integer)  # fair market value
    starting_bid_cents = db.Column(db.Integer)
    min_increment_cents = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    event = db.relationship("Event", back_populates="items")
    winning_bid = db.relationship(
        "WinningBid", back_populates="item", uselist=False, cascade="all, delete-orphan"
    )
    bids = db.relationship("Bid", back_populates="item", cascade="all, delete-orphan",
                           order_by="Bid.amount_cents.desc()")

    DEFAULT_INCREMENT_CENTS = 500

    @property
    def high_bid(self):
        return Bid.query.filter_by(item_id=self.id).order_by(Bid.amount_cents.desc()).first()

    @property
    def increment_cents(self):
        return self.min_increment_cents or self.DEFAULT_INCREMENT_CENTS

    def next_min_bid(self, high=None):
        high = high if high is not None else self.high_bid
        if high is None:
            return self.starting_bid_cents or self.increment_cents
        return high.amount_cents + self.increment_cents

    __table_args__ = (UniqueConstraint("event_id", "item_number", name="uq_item_event_number"),)

    @staticmethod
    def normalize(number):
        return str(number or "").strip().upper()

    @staticmethod
    def make_sort_key(number):
        # Natural sort: "A2" before "A10", "9" before "10".
        import re

        parts = re.findall(r"\d+|\D+", number)
        return "".join(p.zfill(8) if p.isdigit() else p for p in parts)[:40]

    def set_number(self, number):
        self.item_number = self.normalize(number)
        self.sort_key = self.make_sort_key(self.item_number)


class Bid(db.Model):
    """A digital bid placed from a phone. The highest bid on an item wins when bidding closes."""

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("item.id"), nullable=False, index=True)
    member_id = db.Column(db.Integer, db.ForeignKey("event_member.id"), nullable=False)
    amount_cents = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    item = db.relationship("Item", back_populates="bids")
    member = db.relationship("EventMember")

    # Two bids can never tie: the second identical amount is rejected, so "highest" is unambiguous.
    __table_args__ = (UniqueConstraint("item_id", "amount_cents", name="uq_bid_item_amount"),)


class WinningBid(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("item.id"), nullable=False, unique=True)
    member_id = db.Column(db.Integer, db.ForeignKey("event_member.id"), nullable=False)
    amount_cents = db.Column(db.Integer, nullable=False)
    entered_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    entered_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    payment_id = db.Column(db.Integer, db.ForeignKey("payment.id"))
    picked_up_at = db.Column(db.DateTime)
    picked_up_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))

    item = db.relationship("Item", back_populates="winning_bid")
    member = db.relationship("EventMember", back_populates="wins")
    entered_by = db.relationship("User", foreign_keys=[entered_by_id])
    picked_up_by = db.relationship("User", foreign_keys=[picked_up_by_id])
    payment = db.relationship("Payment", back_populates="wins")


class Payment(db.Model):
    METHODS = ("cash", "check", "card", "other")

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    member_id = db.Column(db.Integer, db.ForeignKey("event_member.id"), nullable=False)
    receipt_number = db.Column(db.String(30), unique=True)
    subtotal_cents = db.Column(db.Integer, nullable=False)
    tax_rate_bp = db.Column(db.Integer, nullable=False)  # snapshot at time of payment
    tax_exempt = db.Column(db.Boolean, nullable=False, default=False)
    tax_cents = db.Column(db.Integer, nullable=False)
    total_cents = db.Column(db.Integer, nullable=False)
    method = db.Column(db.String(20), nullable=False)
    reference = db.Column(db.String(120))  # check #, last-4, etc.
    recorded_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    paid_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    receipt_email = db.Column(db.String(255))
    receipt_sent_at = db.Column(db.DateTime)
    receipt_error = db.Column(db.String(500))
    voided_at = db.Column(db.DateTime)
    voided_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))

    event = db.relationship("Event")
    member = db.relationship("EventMember")
    recorded_by = db.relationship("User", foreign_keys=[recorded_by_id])
    wins = db.relationship("WinningBid", back_populates="payment")
    lines = db.relationship(
        "PaymentLine", back_populates="payment", cascade="all, delete-orphan", order_by="PaymentLine.sort_key"
    )

    @property
    def fmv_summary(self):
        """(value of goods, amount above value) for items with a known fair market value, else None."""
        known = [ln for ln in self.lines if ln.value_cents is not None]
        if not known:
            return None
        value = sum(ln.value_cents for ln in known)
        excess = sum(max(ln.amount_cents - ln.value_cents, 0) for ln in known)
        return {"value": value, "excess": excess, "complete": len(known) == len(self.lines)}


class PaymentLine(db.Model):
    """What a payment covered, frozen at payment time (survives voids and item edits)."""

    id = db.Column(db.Integer, primary_key=True)
    payment_id = db.Column(db.Integer, db.ForeignKey("payment.id"), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey("item.id"))
    item_number = db.Column(db.String(20), nullable=False)
    sort_key = db.Column(db.String(40), nullable=False, default="")
    title = db.Column(db.String(200), nullable=False)
    amount_cents = db.Column(db.Integer, nullable=False)
    value_cents = db.Column(db.Integer)

    payment = db.relationship("Payment", back_populates="lines")


def event_totals(event):
    """Summary numbers for dashboards."""
    item_count = Item.query.filter_by(event_id=event.id).count()
    won = (
        db.session.query(func.count(WinningBid.id), func.coalesce(func.sum(WinningBid.amount_cents), 0))
        .join(Item)
        .filter(Item.event_id == event.id)
        .one()
    )
    paid = (
        db.session.query(
            func.count(Payment.id),
            func.coalesce(func.sum(Payment.subtotal_cents), 0),
            func.coalesce(func.sum(Payment.tax_cents), 0),
            func.coalesce(func.sum(Payment.total_cents), 0),
        )
        .filter(Payment.event_id == event.id, Payment.voided_at.is_(None))
        .one()
    )
    return {
        "items": item_count,
        "items_won": won[0],
        "won_cents": won[1],
        "payments": paid[0],
        "paid_subtotal_cents": paid[1],
        "paid_tax_cents": paid[2],
        "paid_total_cents": paid[3],
        "outstanding_cents": won[1] - paid[1],
    }
