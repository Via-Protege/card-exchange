from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import current_user
from ..models import CustodyEvent, Item, Scan, User
from ..services.catalog import item_out, item_value_cents, upsert_card
from ..services.grading import GradingUnavailable, get_grading_client
from ..services.storage import read_image, save_image

router = APIRouter(prefix="/cards", tags=["cards"])


@router.post("/scan")
async def scan(front: UploadFile = File(...), back: UploadFile = File(...),
               category: Literal["sports", "pokemon"] = Form(...), hint: str | None = Form(None, max_length=200),
               user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
               grader=Depends(get_grading_client)):
    f, b = await read_image(front, "front"), await read_image(back, "back")
    try:
        pred = await grader.predict(f, b, category, hint, user.id)
    except GradingUnavailable as e:
        raise HTTPException(502, "Dorothy's grading service is unavailable. Please try again shortly.") from e
    s = Scan(user_id=user.id, category=category, prediction=pred, photos={"front": save_image(f), "back": save_image(b)})
    session.add(s)
    await session.commit()
    return {"scan_id": s.id, "prediction": pred}


class AddCardIn(BaseModel):
    scan_id: str
    name: str | None = Field(None, max_length=200)
    set_name: str | None = Field(None, max_length=200)
    year: int | None = Field(None, ge=1860, le=2100)
    number: str | None = Field(None, max_length=40)
    variant: str | None = Field(None, max_length=100)


@router.post("")
async def add_card(body: AddCardIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    s = await session.get(Scan, body.scan_id)
    if s is None:
        raise HTTPException(404, "Scan not found")
    if s.user_id != user.id:
        raise HTTPException(403, "That scan belongs to someone else")
    if s.used:
        raise HTTPException(409, "This scan was already added")
    pred = s.prediction
    if pred.get("status") != "ok":
        raise HTTPException(409, "Dorothy couldn't grade these photos. Please scan again.")
    ident = pred.get("card") or {}
    name = body.name or ident.get("name")
    if not name:
        raise HTTPException(422, "Please enter the card's name")
    card = await upsert_card(session, s.category, name, body.set_name or ident.get("set_name") or "",
                             body.year or ident.get("year") or 0, body.number or ident.get("number") or "",
                             body.variant or ident.get("variant") or "")
    item = Item(owner_id=user.id, original_owner_id=user.id, card_id=card.id, basis="DOROTHY-PSA",
                grade=float(pred["psa"]["grade"]), prediction=pred, photos=s.photos)
    s.used = True
    session.add(item)
    await session.flush()
    session.add(CustodyEvent(item_id=item.id, event="scanned", actor_id=user.id, details={"scan_id": s.id}))
    await session.commit()
    await session.refresh(item)
    return item_out(item)


async def _own_item(session: AsyncSession, item_id: str, user: User) -> Item:
    item = await session.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "Card not found")
    if item.owner_id != user.id and not user.is_admin:
        raise HTTPException(403, "That card belongs to someone else")
    return item


@router.get("/mine")
async def mine(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    items = (await session.scalars(select(Item).where(Item.owner_id == user.id, Item.status != "shipped")
                                   .order_by(Item.created_at.desc()))).all()
    out = [item_out(i, await item_value_cents(session, i)) for i in items]
    totals = {"cost_basis_cents": sum(i["cost_basis_cents"] or 0 for i in out),
              "value_cents": sum(i["value_cents"] or 0 for i in out),
              "count": len(out)}
    return {"items": out, "totals": totals}


class PatchCardIn(BaseModel):
    cost_basis_cents: int | None = Field(None, ge=0, le=100_000_000)


@router.patch("/{item_id}")
async def patch_card(item_id: str, body: PatchCardIn, user: User = Depends(current_user),
                     session: AsyncSession = Depends(get_session)):
    item = await _own_item(session, item_id, user)
    if item.owner_id != user.id:
        raise HTTPException(403, "That card belongs to someone else")
    item.cost_basis_cents = body.cost_basis_cents
    await session.commit()
    return item_out(item, await item_value_cents(session, item))


@router.get("/{item_id}")
async def card_detail(item_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    item = await _own_item(session, item_id, user)
    events = (await session.scalars(select(CustodyEvent).where(CustodyEvent.item_id == item.id)
                                    .order_by(CustodyEvent.id))).all()
    out = item_out(item, await item_value_cents(session, item))
    out["custody"] = [{"event": e.event, "at": e.created_at.isoformat(), "details": e.details} for e in events]
    return out
