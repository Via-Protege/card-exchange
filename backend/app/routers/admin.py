from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_session
from ..deps import admin_user
from ..models import CustodyEvent, Item, Order, Trade, Trigger, User
from ..services.catalog import item_out
from .. import db
from ..services.grading import GradingUnavailable, get_grading_client
from ..services.matching import Exchange, OrderRejected, all_market_locks
from ..services.payments import get_gateway
from ..services.storage import load_image, read_image, save_image
from ..services.vault import decision_deadline, move, put_in_vault, sweep_decisions

router = APIRouter(prefix="/admin", tags=["admin"])

PSA_SCALE = {x / 2 for x in range(2, 18)} | {9.0, 10.0}
SGC_SCALE = {x / 2 for x in range(2, 20)} | {10.0}


def structured_original(item: Item) -> dict:
    """Only identity and grades go back to Dorothy: never free text that came from a seller's scan."""
    p = item.prediction or {}
    c = item.card
    return {"card": {"name": c.name, "set_name": c.set_name, "year": c.year, "number": c.number,
                     "variant": c.variant, "category": c.category},
            "psa": {"grade": (p.get("psa") or {}).get("grade")},
            "sgc": {"grade": (p.get("sgc") or {}).get("grade")}}


@router.get("/vault/queue")
async def queue(admin: User = Depends(admin_user), s: AsyncSession = Depends(get_session)):
    await sweep_decisions(s)
    items = (await s.scalars(select(Item).where(Item.status.in_(("in_transit", "pending_review", "awaiting_seller",
                                                                 "shipping_out"))).order_by(Item.created_at))).all()
    return [item_out(i) | {"owner_id": i.owner_id} for i in items]


@router.post("/vault/checkin")
async def checkin(intake_code: str = Form(...), front: UploadFile = File(...), back: UploadFile = File(...),
                  cert_company: Literal["PSA", "SGC"] | None = Form(None), cert_number: str | None = Form(None),
                  cert_grade: float | None = Form(None), cert_label: str | None = Form(None),
                  admin: User = Depends(admin_user), s: AsyncSession = Depends(get_session),
                  grader=Depends(get_grading_client)):
    item = await s.scalar(select(Item).where(Item.intake_code == intake_code.strip().upper()))
    if item is None:
        raise HTTPException(404, "No card with that intake code")
    f, b = await read_image(front, "front"), await read_image(back, "back")
    slab = bool(cert_number)
    try:
        if slab:
            if not cert_company or cert_grade is None:
                raise HTTPException(422, "A slab needs the grading company, certification number and grade")
            scale = PSA_SCALE if cert_company == "PSA" else SGC_SCALE
            if cert_grade not in scale:
                raise HTTPException(422, f"{cert_grade} isn't a {cert_company} grade")
            record = {"company": cert_company, "cert_number": cert_number.strip(), "grade": cert_grade,
                      "label": cert_label or "", "card": item.card.name, "set": item.card.set_name,
                      "source": "entered by vault staff"}
            result = await grader.verify_slab(f, b, record)
            item.cert_number, item.basis, item.final_grade = record["cert_number"], cert_company, cert_grade
        else:
            seller = (load_image(item.photos["front"]), load_image(item.photos["back"]))
            result = await grader.verify_intake(seller, (f, b), structured_original(item))
            if result.get("status") == "ok":
                psa = (result.get("psa") or {}).get("grade")
                if psa is None:
                    raise HTTPException(502, "Dorothy's check-in answer was incomplete. Please check the card in again.")
                item.final_grade = float(psa)
    except GradingUnavailable as e:
        raise HTTPException(502, "Dorothy's grading service is unavailable. Please try again shortly.") from e
    item.intake_result = result | {"kind": "slab" if slab else "raw"}
    item.photos = item.photos | {"vault_front": save_image(f), "vault_back": save_image(b)}
    move(s, item, "pending_review", admin.id, "checked_in", kind="slab" if slab else "raw",
         status=result.get("status"))
    await s.commit()
    return item_out(item)


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject", "flag"]
    note: str = Field("", max_length=500)


@router.post("/vault/{item_id}/decision")
async def decision(item_id: str, body: DecisionIn, admin: User = Depends(admin_user),
                   s: AsyncSession = Depends(get_session)):
    item = await s.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "Card not found")
    if item.status != "pending_review":
        raise HTTPException(409, "Only checked-in cards awaiting review can be decided")
    if body.decision == "flag":
        s.add(CustodyEvent(item_id=item.id, event="flagged", actor_id=admin.id, details={"note": body.note}))
    elif body.decision == "reject":
        move(s, item, "returned", admin.id, "rejected", note=body.note)
    else:
        result = item.intake_result or {}
        if result.get("status") != "ok":
            raise HTTPException(409, "Dorothy couldn't judge the check-in photos. Check the card in again.")
        if result.get("kind") == "slab":
            if result.get("verdict") != "consistent":
                raise HTTPException(409, "The slab doesn't match its record. Reject it or flag it for review.")
            await put_in_vault(s, item, item.basis, item.final_grade, admin.id)
        else:
            if result.get("same_card") != "yes":
                raise HTTPException(409, "Dorothy isn't sure this is the same card. Reject it or flag it for review.")
            if item.final_grade < item.grade:
                item.decision_due = decision_deadline()
                move(s, item, "awaiting_seller", admin.id, "lower_grade_offered",
                     predicted=item.grade, final=item.final_grade)
            else:
                await put_in_vault(s, item, "DOROTHY-PSA", item.final_grade, admin.id)
    await s.commit()
    return item_out(item)


class ShippedIn(BaseModel):
    tracking: str = Field(min_length=4, max_length=60)


@router.post("/vault/{item_id}/shipped")
async def shipped(item_id: str, body: ShippedIn, admin: User = Depends(admin_user), s: AsyncSession = Depends(get_session)):
    item = await s.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "Card not found")
    move(s, item, "shipped", admin.id, "shipped", tracking=body.tracking)
    await s.commit()
    return item_out(item)


@router.post("/reset")
async def demo_reset(admin: User = Depends(admin_user), s: AsyncSession = Depends(get_session), gw=Depends(get_gateway)):
    if not settings.demo_mode:
        raise HTTPException(403, "Reset is only available in the demo beta")
    async with all_market_locks():  # no trade can be mid-flight while the market is cleared
        return await _reset(admin, s, gw)


@router.get("/payouts")
async def pending_payouts(admin: User = Depends(admin_user), s: AsyncSession = Depends(get_session)):
    trades = (await s.scalars(select(Trade).where(Trade.payout_status == "pending").order_by(Trade.created_at))).all()
    return [{"trade_id": t.id, "seller_id": t.seller_id, "amount_cents": t.price_cents - t.fee_cents,
             "price_cents": t.price_cents, "at": t.created_at.isoformat()} for t in trades]


@router.post("/payouts/{trade_id}/retry")
async def retry_payout(trade_id: str, admin: User = Depends(admin_user), gw=Depends(get_gateway)):
    try:
        t = await Exchange(db.sessionmaker(), gw).retry_payout(trade_id)
    except OrderRejected as e:
        raise HTTPException(e.status, e.detail) from e
    return {"trade_id": t.id, "payout_status": t.payout_status, "transfer_id": t.transfer_id}


async def _release(gw, pi: str) -> None:
    try:
        await gw.cancel(pi)
    except Exception:  # noqa: BLE001 - an outage must not block the reset; holds lapse within 7 days
        import logging
        logging.getLogger("exchange").error("reset could not release authorization %s", pi)


async def _reset(admin: User, s: AsyncSession, gw) -> dict:
    for o in (await s.scalars(select(Order).where(Order.status == "open", Order.side == "buy"))).all():
        if o.payment_intent_id:
            await _release(gw, o.payment_intent_id)
    for t in (await s.scalars(select(Trigger).where(Trigger.status == "armed"))).all():
        if t.payment_intent_id:
            await _release(gw, t.payment_intent_id)
    returned = 0
    for item in (await s.scalars(select(Item).where(Item.owner_id != Item.original_owner_id))).all():
        s.add(CustodyEvent(item_id=item.id, event="demo_reset", actor_id=admin.id,
                           details={"from": item.owner_id, "to": item.original_owner_id}))
        item.owner_id = item.original_owner_id
        returned += 1
    for model in (Trade, Order, Trigger):
        await s.execute(delete(model))
    await s.commit()
    return {"ok": True, "cards_returned": returned}
