import asyncio
from datetime import timedelta

import pytest

from app import db
from app.models import Item, Order, Trade, Trigger, now
from app.services.matching import Exchange, OrderRejected, fee_cents
from app.services.payments import FakeGateway
from tests.fakes import get, make_user, vaulted_item


@pytest.fixture
def gw():
    return FakeGateway()


@pytest.fixture
def ex(gw):
    return Exchange(db.sessionmaker(), gw)


def test_fee_is_3_percent_rounded_half_up():
    assert fee_cents(1050) == 32 and fee_cents(1000) == 30 and fee_cents(1016) == 30 and fee_cents(1017) == 31


async def test_buy_fills_against_ask_at_resting_price(ex, gw):
    seller = await make_user("s@x.com")
    buyer = await make_user("b@x.com")
    item, cls = await vaulted_item(seller)
    sell = await ex.place_order(seller, cls, "sell", 10000, item)
    buy = await ex.place_order(buyer, cls, "buy", 12000)
    assert (await get(Order, sell.id)).status == "filled" and (await get(Order, buy.id)).status == "filled"
    assert (await get(Item, item)).owner_id == buyer
    pi = (await get(Order, buy.id)).payment_intent_id
    assert gw.intents[pi]["captured"] == 10000  # buyer pays the ask, not their higher limit
    assert gw.transfers[0]["amount"] == 10000 - 300 and gw.transfers[0]["destination"] == "acct_s@x.com"


async def test_order_without_counterparty_rests(ex):
    buyer = await make_user("b@x.com")
    _, cls = await vaulted_item(await make_user("s@x.com"))
    o = await ex.place_order(buyer, cls, "buy", 5000)
    assert (await get(Order, o.id)).status == "open"


async def test_two_buyers_race_for_one_card(ex):
    seller = await make_user("s@x.com")
    b1, b2 = await make_user("b1@x.com"), await make_user("b2@x.com")
    item, cls = await vaulted_item(seller)
    await ex.place_order(seller, cls, "sell", 10000, item)
    o1, o2 = await asyncio.gather(ex.place_order(b1, cls, "buy", 10000), ex.place_order(b2, cls, "buy", 10000))
    statuses = sorted([(await get(Order, o1.id)).status, (await get(Order, o2.id)).status])
    assert statuses == ["filled", "open"]
    async with db.sessionmaker()() as s:
        from sqlalchemy import func, select
        assert await s.scalar(select(func.count()).select_from(Trade)) == 1
    assert (await get(Item, item)).owner_id in (b1, b2)


async def test_capture_failure_changes_nothing_and_tries_next_buyer(ex, gw):
    seller = await make_user("s@x.com")
    b1, b2 = await make_user("b1@x.com"), await make_user("b2@x.com")
    item, cls = await vaulted_item(seller)
    first = await ex.place_order(b1, cls, "buy", 10000)
    second = await ex.place_order(b2, cls, "buy", 9000)
    gw.fail_next_capture = True
    sell = await ex.place_order(seller, cls, "sell", 9000, item)
    assert (await get(Order, first.id)).status == "payment_failed"
    assert (await get(Order, second.id)).status == "filled"
    assert (await get(Order, sell.id)).status == "filled"
    assert (await get(Item, item)).owner_id == b2


async def test_capture_failure_with_no_other_buyer_leaves_sell_open(ex, gw):
    seller, b1 = await make_user("s@x.com"), await make_user("b1@x.com")
    item, cls = await vaulted_item(seller)
    await ex.place_order(b1, cls, "buy", 10000)
    gw.fail_next_capture = True
    sell = await ex.place_order(seller, cls, "sell", 10000, item)
    assert (await get(Order, sell.id)).status == "open" and (await get(Item, item)).owner_id == seller


async def test_cannot_sell_item_not_in_vault_or_not_yours(ex):
    seller, other = await make_user("s@x.com"), await make_user("o@x.com")
    item, cls = await vaulted_item(seller)
    with pytest.raises(OrderRejected) as e:
        await ex.place_order(other, cls, "sell", 1000, item)
    assert e.value.status == 403
    async with db.sessionmaker()() as s:
        (await s.get(Item, item)).status = "not_in_vault"
        await s.commit()
    with pytest.raises(OrderRejected) as e:
        await ex.place_order(seller, cls, "sell", 1000, item)
    assert e.value.status == 400


async def test_item_can_only_be_listed_once(ex):
    seller = await make_user("s@x.com")
    item, cls = await vaulted_item(seller)
    await ex.place_order(seller, cls, "sell", 1000, item)
    with pytest.raises(OrderRejected):
        await ex.place_order(seller, cls, "sell", 900, item)


async def test_seller_needs_payout_account(ex):
    seller = await make_user("s@x.com", seller=False)
    item, cls = await vaulted_item(seller)
    with pytest.raises(OrderRejected) as e:
        await ex.place_order(seller, cls, "sell", 1000, item)
    assert e.value.status == 409


async def test_buyer_needs_payment_method_and_decline_rejects(ex):
    _, cls = await vaulted_item(await make_user("s@x.com"))
    with pytest.raises(OrderRejected) as e:
        await ex.place_order(await make_user("n@x.com", payment_method=None), cls, "buy", 1000)
    assert e.value.status == 409
    with pytest.raises(OrderRejected) as e:
        await ex.place_order(await make_user("d@x.com", payment_method="pm_fake_decline"), cls, "buy", 1000)
    assert e.value.status == 402


async def test_no_self_trade(ex):
    seller = await make_user("s@x.com")
    item, cls = await vaulted_item(seller)
    await ex.place_order(seller, cls, "sell", 1000, item)
    o = await ex.place_order(seller, cls, "buy", 2000)
    assert (await get(Order, o.id)).status == "open" and (await get(Item, item)).owner_id == seller


async def test_cancel_releases_authorization(ex, gw):
    buyer = await make_user("b@x.com")
    _, cls = await vaulted_item(await make_user("s@x.com"))
    o = await ex.place_order(buyer, cls, "buy", 1000)
    await ex.cancel_order(buyer, o.id)
    assert (await get(Order, o.id)).status == "cancelled"
    assert gw.intents[o.payment_intent_id]["status"] == "canceled"


async def test_expired_order_is_skipped_and_released(ex, gw):
    seller, buyer = await make_user("s@x.com"), await make_user("b@x.com")
    item, cls = await vaulted_item(seller)
    old = await ex.place_order(buyer, cls, "buy", 1000)
    async with db.sessionmaker()() as s:
        (await s.get(Order, old.id)).expires_at = now() - timedelta(minutes=1)
        await s.commit()
    sell = await ex.place_order(seller, cls, "sell", 1000, item)
    assert (await get(Order, old.id)).status == "expired" and (await get(Order, sell.id)).status == "open"
    assert gw.intents[old.payment_intent_id]["status"] == "canceled"


async def test_sell_below_trigger_fires_when_price_crosses(ex):
    """Stop-loss at 1000 fires on a 900 trade, not only at exactly 1000."""
    a, b, c = await make_user("a@x.com"), await make_user("b@x.com"), await make_user("c@x.com")
    item_a, cls = await vaulted_item(a)
    item_c, _ = await vaulted_item(c)
    t = await ex.place_trigger(c, cls, "sell_below", 1000, 800, item_c)
    standing_buy = await ex.place_order(b, cls, "buy", 900)
    await ex.place_order(a, cls, "sell", 900, item_a)  # trade at 900 -> trigger fires
    trig = await get(Trigger, t.id)
    assert trig.status == "fired"
    fired = await get(Order, trig.order_id)
    assert fired.side == "sell" and fired.price_cents == 800 and fired.status == "open"
    assert (await get(Order, standing_buy.id)).status == "filled"


async def test_auto_buy_trigger_authorizes_up_front_and_fills(ex, gw):
    a, b, c = await make_user("a@x.com"), await make_user("b@x.com"), await make_user("c@x.com")
    item1, cls = await vaulted_item(a)
    item2, _ = await vaulted_item(a)
    t = await ex.place_trigger(c, cls, "buy_below", 1000, 1000)
    assert gw.intents[t.payment_intent_id]["amount"] == 1000  # capped authorization at arming time
    await ex.place_order(a, cls, "sell", 950, item1)
    await ex.place_order(b, cls, "buy", 950)  # trade at 950 -> auto-buy fires
    await ex.place_order(a, cls, "sell", 990, item2)  # meets the resting auto-buy order: fills at its 1000
    trig = await get(Trigger, t.id)
    assert trig.status == "fired" and (await get(Order, trig.order_id)).status == "filled"
    assert (await get(Item, item2)).owner_id == c
    assert gw.intents[t.payment_intent_id]["captured"] == 1000  # resting price, within the capped authorization


async def test_trigger_expires_after_7_days(ex, gw):
    c = await make_user("c@x.com")
    _, cls = await vaulted_item(await make_user("a@x.com"))
    t = await ex.place_trigger(c, cls, "buy_below", 1000, 1000)
    assert (t.expires_at - now()) <= timedelta(days=7, seconds=5)


async def test_trade_cancels_other_listings_and_triggers_on_that_item(ex):
    a, b = await make_user("a@x.com"), await make_user("b@x.com")
    item, cls = await vaulted_item(a)
    trig = await ex.place_trigger(a, cls, "sell_above", 5000, 5000, item)
    await ex.place_order(a, cls, "sell", 1000, item)
    await ex.place_order(b, cls, "buy", 1000)
    assert (await get(Trigger, trig.id)).status == "cancelled"
