from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from .. import db
from ..config import settings
from ..db import get_session
from ..deps import current_user
from ..models import Item, User
from ..services.catalog import item_out
from ..services.matching import Exchange, OrderRejected
from ..services.payments import get_gateway
from ..services.vault import move, new_intake_code, put_in_vault

router = APIRouter(prefix="/vault", tags=["vault"])


async def _owned(s: AsyncSession, item_id: str, user: User) -> Item:
    item = await s.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "Card not found")
    if item.owner_id != user.id:
        raise HTTPException(403, "That card belongs to someone else")
    return item


class IntakeIn(BaseModel):
    item_id: str


@router.post("/intake")
async def request_intake(body: IntakeIn, user: User = Depends(current_user), s: AsyncSession = Depends(get_session)):
    if settings.demo_mode and not user.is_admin:
        raise HTTPException(403, "Mail-in opens at launch. During the demo beta only Storm Cellar Security's own cards are vaulted.")
    item = await _owned(s, body.item_id, user)
    move(s, item, "in_transit", user.id, "mail_in_requested")
    item.intake_code = new_intake_code()
    await s.commit()
    return item_out(item) | {"instructions": "Write the intake code on a note inside the package, and mail the "
                                             "card in a toploader and a rigid mailer to the Storm Cellar Security vault."}


@router.post("/{item_id}/accept")
async def accept_grade(item_id: str, user: User = Depends(current_user), s: AsyncSession = Depends(get_session)):
    item = await _owned(s, item_id, user)
    if item.status != "awaiting_seller":
        raise HTTPException(409, "There's no grade decision waiting for this card")
    await put_in_vault(s, item, item.basis, item.final_grade, user.id)
    await s.commit()
    return item_out(item)


@router.post("/{item_id}/return")
async def return_card(item_id: str, user: User = Depends(current_user), s: AsyncSession = Depends(get_session)):
    item = await _owned(s, item_id, user)
    if item.status != "awaiting_seller":
        raise HTTPException(409, "There's no grade decision waiting for this card")
    move(s, item, "returned", user.id, "seller_chose_return")
    await s.commit()
    return item_out(item)


@router.post("/{item_id}/ship-out")
async def ship_out(item_id: str, user: User = Depends(current_user), s: AsyncSession = Depends(get_session),
                   gw=Depends(get_gateway)):
    if settings.demo_mode:
        raise HTTPException(403, "Shipping out is available at launch. Demo ownership can't be shipped.")
    try:  # ownership and status are checked under the market lock, so a sale can't slip in between
        item = await Exchange(db.sessionmaker(), gw).ship_out(user.id, item_id)
    except OrderRejected as e:
        raise HTTPException(e.status, e.detail) from e
    item = await s.get(Item, item.id)
    await s.refresh(item)
    return item_out(item)
