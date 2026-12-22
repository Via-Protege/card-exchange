import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    stripe_customer_id: Mapped[str | None] = mapped_column(String(64))
    stripe_payment_method: Mapped[str | None] = mapped_column(String(64))
    stripe_account_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Card(Base):
    """A catalog entry: one printed card (not a physical copy)."""
    __tablename__ = "cards"
    __table_args__ = (UniqueConstraint("category", "name", "set_name", "year", "number", "variant"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    category: Mapped[str] = mapped_column(String(16))  # sports | pokemon
    name: Mapped[str] = mapped_column(String(200))
    set_name: Mapped[str] = mapped_column(String(200), default="")
    year: Mapped[int] = mapped_column(Integer, default=0)
    number: Mapped[str] = mapped_column(String(40), default="")
    variant: Mapped[str] = mapped_column(String(100), default="")


class TradableClass(Base):
    """Card x grading basis x grade: one order book and one price chart."""
    __tablename__ = "classes"
    __table_args__ = (UniqueConstraint("card_id", "basis", "grade"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id"))
    basis: Mapped[str] = mapped_column(String(16))  # PSA | SGC | DOROTHY-PSA
    grade: Mapped[float] = mapped_column(Float)
    card: Mapped[Card] = relationship(lazy="joined")


class Item(Base):
    """One physical card owned by someone."""
    __tablename__ = "items"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    original_owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id"))
    basis: Mapped[str] = mapped_column(String(16), default="DOROTHY-PSA")
    grade: Mapped[float] = mapped_column(Float)  # predicted until the vault sets the final grade
    class_id: Mapped[str | None] = mapped_column(ForeignKey("classes.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="not_in_vault", index=True)
    cert_number: Mapped[str | None] = mapped_column(String(40))
    prediction: Mapped[dict] = mapped_column(JSON, default=dict)
    intake_result: Mapped[dict | None] = mapped_column(JSON)
    final_grade: Mapped[float | None] = mapped_column(Float)
    photos: Mapped[dict] = mapped_column(JSON, default=dict)
    intake_code: Mapped[str | None] = mapped_column(String(16), unique=True)
    decision_due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cost_basis_cents: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    card: Mapped[Card] = relationship(lazy="joined")


class CustodyEvent(Base):
    __tablename__ = "custody_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"), index=True)
    event: Mapped[str] = mapped_column(String(40))
    actor_id: Mapped[str | None] = mapped_column(String(32))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    class_id: Mapped[str] = mapped_column(ForeignKey("classes.id"), index=True)
    side: Mapped[str] = mapped_column(String(4))  # buy | sell
    price_cents: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("items.id"))  # sell orders
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    # open | filled | cancelled | expired | payment_failed
    payment_intent_id: Mapped[str | None] = mapped_column(String(64))
    trigger_id: Mapped[str | None] = mapped_column(String(32))
    # Set on a buy order while a fill is in progress ("filling"), so a crash can be reconciled.
    fill_order_id: Mapped[str | None] = mapped_column(String(32))
    fill_price_cents: Mapped[int | None] = mapped_column(Integer)
    seq: Mapped[int] = mapped_column(Integer, default=0)  # time priority
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Trigger(Base):
    __tablename__ = "triggers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    class_id: Mapped[str] = mapped_column(ForeignKey("classes.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # buy_below | sell_above | sell_below
    trigger_cents: Mapped[int] = mapped_column(Integer)
    limit_cents: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("items.id"))
    payment_intent_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="armed")  # armed | fired | cancelled | expired
    order_id: Mapped[str | None] = mapped_column(String(32))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Trade(Base):
    __tablename__ = "trades"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    class_id: Mapped[str] = mapped_column(ForeignKey("classes.id"), index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"))
    buyer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    seller_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    buy_order_id: Mapped[str] = mapped_column(String(32))
    sell_order_id: Mapped[str] = mapped_column(String(32))
    price_cents: Mapped[int] = mapped_column(Integer)
    fee_cents: Mapped[int] = mapped_column(Integer)
    transfer_id: Mapped[str | None] = mapped_column(String(64))
    payout_status: Mapped[str] = mapped_column(String(12), default="paid")  # paid | pending
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class PriceReference(Base):
    __tablename__ = "price_references"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id"), index=True)
    source: Mapped[str] = mapped_column(String(40))
    price_cents: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String(200), default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ProcessedEvent(Base):
    """Stripe webhook idempotency."""
    __tablename__ = "processed_events"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Scan(Base):
    """A Dorothy prediction waiting for the user to confirm and add the card."""
    __tablename__ = "scans"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    category: Mapped[str] = mapped_column(String(16))
    prediction: Mapped[dict] = mapped_column(JSON)
    photos: Mapped[dict] = mapped_column(JSON)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
