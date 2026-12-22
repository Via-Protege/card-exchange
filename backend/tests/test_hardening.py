"""Fixes from the final review: money safety, trigger races, locking, config, payouts, prompt hygiene."""
import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app import db
from app.config import settings
from app.models import Item, Order, Trade, Trigger, now
from app.services.matching import Exchange, OrderRejected, _locks
from app.services.payments import FakeGateway, PaymentError
from tests.fakes import get, make_user, vaulted_item


@pytest.fixture
def gw():
    return FakeGateway()


@pytest.fixture
def ex(gw):
    return Exchange(db.sessionmaker(), gw)


async def count(model):
    async with db.sessionmaker()() as s:
        return await s.scalar(select(func.count()).select_from(model))


# C2: capture "failed" but Stripe actually captured (timeout after success)
async def test_capture_error_after_real_capture_still_completes_the_trade(ex, gw):
    seller, buyer = await make_user("s@x.com"), await make_user("b@x.com")
    item, cls = await vaulted_item(seller)
    await ex.place_order(seller, cls, "sell", 10000, item)
    gw.fail_after_capture = True
    buy = await ex.place_order(buyer, cls, "buy", 10000)
    assert (await get(Order, buy.id)).status == "filled"
    assert (await get(Item, item)).owner_id == buyer and await count(Trade) == 1


# C2: a genuine capture failure releases the hold instead of leaving it for 7 days
async def test_real_capture_failure_releases_the_hold(ex, gw):
    seller, buyer = await make_user("s@x.com"), await make_user("b@x.com")
    item, cls = await vaulted_item(seller)
    sell = await ex.place_order(seller, cls, "sell", 10000, item)
    gw.fail_next_capture = True
    buy = await ex.place_order(buyer, cls, "buy", 10000)
    pi = (await get(Order, buy.id)).payment_intent_id
    assert (await get(Order, buy.id)).status == "payment_failed" and gw.intents[pi]["status"] == "canceled"
    assert (await get(Order, sell.id)).status == "open"


# C1: the process dies after the capture, before the trade is recorded -> reconcile finishes it
async def test_reconcile_finishes_a_fill_interrupted_after_capture(ex, gw, monkeypatch):
    seller, buyer = await make_user("s@x.com"), await make_user("b@x.com")
    item, cls = await vaulted_item(seller)
    await ex.place_order(seller, cls, "sell", 10000, item)

    async def crash(*a, **k):
        raise RuntimeError("process died")
    monkeypatch.setattr(ex, "_complete_fill", crash)
    with pytest.raises(RuntimeError):
        await ex.place_order(buyer, cls, "buy", 10000)
    monkeypatch.undo()
    assert await count(Trade) == 0
    # restart: a fresh exchange reconciles the half-finished fill
    await Exchange(db.sessionmaker(), gw).reconcile()
    assert await count(Trade) == 1 and (await get(Item, item)).owner_id == buyer
    assert len(gw.transfers) == 1


async def test_reconcile_reopens_a_fill_that_never_captured(ex, gw, monkeypatch):
    seller, buyer = await make_user("s@x.com"), await make_user("b@x.com")
    item, cls = await vaulted_item(seller)
    sell = await ex.place_order(seller, cls, "sell", 10000, item)

    async def crash(*a, **k):
        raise RuntimeError("process died")
    monkeypatch.setattr(gw, "capture", crash)
    with pytest.raises(RuntimeError):
        await ex.place_order(buyer, cls, "buy", 10000)
    monkeypatch.undo()
    await Exchange(db.sessionmaker(), gw).reconcile()
    assert await count(Trade) == 0 and (await get(Order, sell.id)).status == "open"
    assert (await get(Item, item)).owner_id == seller


async def test_transfer_retried_with_same_idempotency_key_pays_once(gw):
    pi = await gw.authorize("cus", "pm_fake_visa", 1000)
    await gw.capture(pi, 1000, idempotency_key="cap-1")
    await gw.capture(pi, 1000, idempotency_key="cap-1")  # replay is a no-op, not an error
    a = await gw.transfer(970, "acct", pi, idempotency_key="tr-1")
    b = await gw.transfer(970, "acct", pi, idempotency_key="tr-1")
    assert a == b and len(gw.transfers) == 1


# I1: two trigger sweeps at once fire a trigger only once
async def test_concurrent_trigger_sweeps_fire_once(ex, gw):
    seller, buyer, watcher = await make_user("s@x.com"), await make_user("b@x.com"), await make_user("w@x.com")
    item, cls = await vaulted_item(seller)
    await ex.place_trigger(watcher, cls, "buy_below", 6000, 6000)
    async with db.sessionmaker()() as s:  # a trade exists below the trigger, recorded directly
        s.add(Trade(class_id=cls, item_id=item, buyer_id=buyer, seller_id=seller, buy_order_id="x",
                    sell_order_id="y", price_cents=5000, fee_cents=150))
        await s.commit()
    await asyncio.gather(ex._fire_one(cls), ex._fire_one(cls), ex._fire_one(cls))
    async with db.sessionmaker()() as s:
        n = await s.scalar(select(func.count()).select_from(Order).where(Order.trigger_id.is_not(None)))
    assert n == 1


async def test_cannot_cancel_a_trigger_that_already_fired(ex):
    watcher = await make_user("w@x.com")
    _, cls = await vaulted_item(await make_user("s@x.com"))
    t = await ex.place_trigger(watcher, cls, "buy_below", 6000, 6000)
    async with db.sessionmaker()() as s:
        (await s.get(Trigger, t.id)).status = "fired"
        await s.commit()
    with pytest.raises(OrderRejected) as e:
        await ex.cancel_trigger(watcher, t.id)
    assert e.value.status == 409 and (await get(Trigger, t.id)).status == "fired"


# I2: an order placed by a trigger expires with the trigger's authorization
async def test_trigger_order_expires_with_its_authorization(ex):
    seller, buyer, watcher = await make_user("s@x.com"), await make_user("b@x.com"), await make_user("w@x.com")
    item, cls = await vaulted_item(seller)
    t = await ex.place_trigger(watcher, cls, "buy_below", 6000, 6000)
    async with db.sessionmaker()() as s:
        (await s.get(Trigger, t.id)).expires_at = now() + timedelta(days=1)
        s.add(Trade(class_id=cls, item_id=item, buyer_id=buyer, seller_id=seller, buy_order_id="x",
                    sell_order_id="y", price_cents=5000, fee_cents=150))
        await s.commit()
    await ex._fire_one(cls)
    order = await get(Order, (await get(Trigger, t.id)).order_id)
    assert abs((order.expires_at.replace(tzinfo=None) - (now() + timedelta(days=1)).replace(tzinfo=None))
               .total_seconds()) < 60


# I1 (minor folded in): a fired buy trigger whose order is rejected releases its hold
async def test_rejected_trigger_order_releases_hold(ex, gw, monkeypatch):
    seller, buyer, watcher = await make_user("s@x.com"), await make_user("b@x.com"), await make_user("w@x.com")
    item, cls = await vaulted_item(seller)
    t = await ex.place_trigger(watcher, cls, "buy_below", 6000, 6000)
    async with db.sessionmaker()() as s:
        s.add(Trade(class_id=cls, item_id=item, buyer_id=buyer, seller_id=seller, buy_order_id="x",
                    sell_order_id="y", price_cents=5000, fee_cents=150))
        await s.commit()

    async def reject(*a, **k):
        raise OrderRejected(404, "Market not found")
    monkeypatch.setattr(ex, "place_order", reject)
    await ex._fire_one(cls)
    assert gw.intents[t.payment_intent_id]["status"] == "canceled"


# I3: ship-out rechecks ownership while holding the market lock
async def test_ship_out_rejected_for_a_card_already_sold(ex, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", False)
    seller, buyer = await make_user("s@x.com"), await make_user("b@x.com")
    item, cls = await vaulted_item(seller)
    await ex.place_order(seller, cls, "sell", 10000, item)
    await ex.place_order(buyer, cls, "buy", 10000)
    with pytest.raises(OrderRejected) as e:
        await ex.ship_out(seller, item)
    assert e.value.status == 403
    await ex.ship_out(buyer, item)
    assert (await get(Item, item)).status == "shipping_out"


# I4: demo reset waits for in-flight matching
async def test_reset_waits_for_market_locks(ex):
    _, cls = await vaulted_item(await make_user("s@x.com"))
    from app.services.matching import all_market_locks
    await _locks[cls].acquire()
    entered = asyncio.Event()

    async def resetter():
        async with all_market_locks():
            entered.set()
    task = asyncio.create_task(resetter())
    await asyncio.sleep(0.05)
    assert not entered.is_set()
    _locks[cls].release()
    await asyncio.wait_for(task, 2)
    assert entered.is_set()


# I5: a Stripe outage while expiring a stale order doesn't fail the new order
async def test_cancel_outage_during_expiry_does_not_500(ex, gw):
    seller, b1, b2 = await make_user("s@x.com"), await make_user("b1@x.com"), await make_user("b2@x.com")
    item, cls = await vaulted_item(seller)
    stale = await ex.place_order(b1, cls, "buy", 10000)
    async with db.sessionmaker()() as s:
        (await s.get(Order, stale.id)).expires_at = now() - timedelta(minutes=1)
        await s.commit()
    gw.fail_cancel = True
    sell = await ex.place_order(seller, cls, "sell", 10000, item)
    assert (await get(Order, stale.id)).status == "expired" and (await get(Order, sell.id)).status == "open"


# I6: refuse to run for real with the development session secret
def test_refuses_insecure_secret_outside_demo(monkeypatch):
    from app.main import check_settings
    monkeypatch.setattr(settings, "demo_mode", False)
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        check_settings()
    monkeypatch.setattr(settings, "session_secret", "x" * 64)
    with pytest.raises(RuntimeError, match="SESSION_COOKIE_SECURE"):
        check_settings()
    monkeypatch.setattr(settings, "session_cookie_secure", True)
    check_settings()


def test_refuses_insecure_secret_with_real_stripe_keys(monkeypatch):
    from app.main import check_settings
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_x")
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        check_settings()


# I7: failed payouts are tracked and can be retried by staff
async def test_failed_payout_is_listed_and_retryable(gw, app, make_client):
    from app.services.payments import get_gateway
    app.dependency_overrides[get_gateway] = lambda: gw
    from app.routers.market import get_exchange
    app.dependency_overrides[get_exchange] = lambda: Exchange(db.sessionmaker(), gw)
    admin, _ = await make_client("owner@x.com", admin=True)
    seller, buyer = await make_user("s@x.com"), await make_user("b@x.com")
    item, cls = await vaulted_item(seller)
    ex = Exchange(db.sessionmaker(), gw)
    await ex.place_order(seller, cls, "sell", 10000, item)
    gw.fail_next_transfer = True
    await ex.place_order(buyer, cls, "buy", 10000)
    pending = (await admin.get("/admin/payouts")).json()
    assert len(pending) == 1 and pending[0]["amount_cents"] == 9700
    r = await admin.post(f"/admin/payouts/{pending[0]['trade_id']}/retry")
    assert r.status_code == 200 and r.json()["payout_status"] == "paid"
    assert (await admin.get("/admin/payouts")).json() == [] and len(gw.transfers) == 1
