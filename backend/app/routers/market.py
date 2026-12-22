from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import db, realtime
from ..db import get_session
from ..deps import current_user
from ..models import Order, TradableClass, Trade, Trigger, User
from ..services.catalog import card_out, grade_label
from ..services.matching import Exchange, OrderRejected
from ..services.payments import get_gateway
from ..services.prices import book, class_summary, get_price_source, history, reference

router = APIRouter(prefix="/market", tags=["market"])


def get_exchange(gw=Depends(get_gateway)) -> Exchange:
    return Exchange(db.sessionmaker(), gw, on_trade=realtime.broadcast)


def order_out(o: Order) -> dict:
    return {"id": o.id, "class_id": o.class_id, "side": o.side, "price_cents": o.price_cents, "item_id": o.item_id,
            "status": o.status, "trigger_id": o.trigger_id, "expires_at": o.expires_at.isoformat(),
            "created_at": o.created_at.isoformat()}


def trigger_out(t: Trigger) -> dict:
    return {"id": t.id, "class_id": t.class_id, "kind": t.kind, "trigger_cents": t.trigger_cents,
            "limit_cents": t.limit_cents, "item_id": t.item_id, "status": t.status, "order_id": t.order_id,
            "expires_at": t.expires_at.isoformat()}


def _rejected(e: OrderRejected):
    return HTTPException(e.status, e.detail)


def class_out(tc: TradableClass) -> dict:
    return {"id": tc.id, "card": card_out(tc.card), "basis": tc.basis, "grade": tc.grade,
            "grade_label": grade_label(tc.basis, tc.grade)}


@router.get("/classes")
async def classes(user: User = Depends(current_user), s: AsyncSession = Depends(get_session)):
    out = []
    for tc in (await s.scalars(select(TradableClass))).all():
        out.append(class_out(tc) | await class_summary(s, tc.id))
    out.sort(key=lambda c: (-(c["trades_24h"] or 0), c["card"]["name"]))
    return out


@router.get("/classes/{class_id}")
async def class_detail(class_id: str, user: User = Depends(current_user), s: AsyncSession = Depends(get_session),
                       source=Depends(get_price_source)):
    tc = await s.get(TradableClass, class_id)
    if tc is None:
        raise HTTPException(404, "Market not found")
    mine = (await s.scalars(select(Order).where(Order.class_id == class_id, Order.user_id == user.id,
                                                Order.status == "open"))).all()
    return class_out(tc) | {"summary": await class_summary(s, class_id), "book": await book(s, class_id),
                            "history": await history(s, class_id), "reference": await reference(s, tc.card, source),
                            "my_orders": [order_out(o) for o in mine]}


class OrderIn(BaseModel):
    class_id: str
    side: Literal["buy", "sell"]
    price_cents: int
    item_id: str | None = None


@router.post("/orders")
async def place_order(body: OrderIn, user: User = Depends(current_user), ex: Exchange = Depends(get_exchange)):
    try:
        return order_out(await ex.place_order(user.id, body.class_id, body.side, body.price_cents, body.item_id))
    except OrderRejected as e:
        raise _rejected(e) from e


@router.delete("/orders/{order_id}")
async def cancel_order(order_id: str, user: User = Depends(current_user), ex: Exchange = Depends(get_exchange)):
    try:
        return order_out(await ex.cancel_order(user.id, order_id))
    except OrderRejected as e:
        raise _rejected(e) from e


@router.get("/orders/mine")
async def my_orders(user: User = Depends(current_user), s: AsyncSession = Depends(get_session)):
    rows = (await s.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc())
                            .limit(200))).all()
    return [order_out(o) for o in rows]


@router.get("/trades/mine")
async def my_trades(user: User = Depends(current_user), s: AsyncSession = Depends(get_session)):
    rows = (await s.scalars(select(Trade).where((Trade.buyer_id == user.id) | (Trade.seller_id == user.id))
                            .order_by(Trade.created_at.desc()).limit(200))).all()
    return [{"id": t.id, "class_id": t.class_id, "item_id": t.item_id, "price_cents": t.price_cents,
             "fee_cents": t.fee_cents if t.seller_id == user.id else 0,
             "side": "buy" if t.buyer_id == user.id else "sell", "at": t.created_at.isoformat()} for t in rows]


class TriggerIn(BaseModel):
    class_id: str
    kind: Literal["buy_below", "sell_above", "sell_below"]
    trigger_cents: int
    limit_cents: int
    item_id: str | None = None


@router.post("/triggers")
async def place_trigger(body: TriggerIn, user: User = Depends(current_user), ex: Exchange = Depends(get_exchange)):
    try:
        return trigger_out(await ex.place_trigger(user.id, body.class_id, body.kind, body.trigger_cents,
                                                  body.limit_cents, body.item_id))
    except OrderRejected as e:
        raise _rejected(e) from e


@router.delete("/triggers/{trigger_id}")
async def cancel_trigger(trigger_id: str, user: User = Depends(current_user), ex: Exchange = Depends(get_exchange)):
    try:
        return trigger_out(await ex.cancel_trigger(user.id, trigger_id))
    except OrderRejected as e:
        raise _rejected(e) from e


@router.get("/triggers/mine")
async def my_triggers(user: User = Depends(current_user), s: AsyncSession = Depends(get_session)):
    rows = (await s.scalars(select(Trigger).where(Trigger.user_id == user.id).order_by(Trigger.created_at.desc())
                            .limit(200))).all()
    return [trigger_out(t) for t in rows]


ws_router = APIRouter()


@ws_router.websocket("/ws/market/{class_id}")
async def market_ws(ws: WebSocket, class_id: str):
    await realtime.subscribe(class_id, ws)
    try:
        while True:
            await ws.receive_text()  # keepalive pings from the client
    except WebSocketDisconnect:
        realtime.unsubscribe(class_id, ws)
