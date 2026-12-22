"""Vault custody: mail-in, check-in with Dorothy, staff decision, seller accept/return, ship-out."""
import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models import CustodyEvent, Item, now
from .catalog import class_for

ALLOWED = {  # from-status -> to-statuses
    "not_in_vault": {"in_transit"},
    "in_transit": {"pending_review"},
    "pending_review": {"pending_review", "in_vault", "awaiting_seller", "returned"},
    "awaiting_seller": {"in_vault", "returned"},
    "in_vault": {"shipping_out"},
    "shipping_out": {"shipped"},
}


def move(s: AsyncSession, item: Item, to: str, actor_id: str | None, event: str, **details) -> None:
    if to not in ALLOWED.get(item.status, set()):
        raise HTTPException(409, f"A card that is {item.status.replace('_', ' ')} can't move to {to.replace('_', ' ')}")
    item.status = to
    s.add(CustodyEvent(item_id=item.id, event=event, actor_id=actor_id, details=details))


def new_intake_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no look-alikes
    return "VP-" + "".join(secrets.choice(alphabet) for _ in range(6))


async def put_in_vault(s: AsyncSession, item: Item, basis: str, grade: float, actor_id: str | None) -> None:
    item.basis, item.final_grade = basis, grade
    tc = await class_for(s, item.card_id, basis, grade, create=True)
    item.class_id = tc.id
    move(s, item, "in_vault", actor_id, "vaulted", basis=basis, grade=grade)


async def sweep_decisions(s: AsyncSession) -> int:
    """Return cards whose sellers didn't accept or return within the deadline."""
    due = (await s.scalars(select(Item).where(Item.status == "awaiting_seller", Item.decision_due <= now()))).all()
    for item in due:
        move(s, item, "returned", None, "auto_returned", reason="No answer before the deadline")
    if due:
        await s.commit()
    return len(due)


def decision_deadline():
    return now() + timedelta(days=settings.seller_decision_days)
