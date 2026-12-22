"""The matching engine: price-time priority, one writer per tradable class.

Each card is unique, so every order is for quantity 1. A fill happens at the resting order's
price. A fill is recorded before any money moves:
  1. both orders -> "filling" (committed), 2. capture the buyer (idempotent),
  3. pay the seller (idempotent) + ownership + trade + custody in one commit.
If the process dies part-way, reconcile() asks Stripe what happened and finishes or unwinds it.
"""
import asyncio
import logging
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import timedelta

from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import settings
from ..models import CustodyEvent, Item, Order, TradableClass, Trade, Trigger, User, now
from .payments import PaymentDeclined, PaymentError

log = logging.getLogger("exchange")
_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
MIN_PRICE, MAX_PRICE = 100, 10_000_000  # $1 to $100,000
SELL_KINDS = ("sell_above", "sell_below")


def fee_cents(price: int) -> int:
    """Platform fee, paid by the seller, rounded half up."""
    return (price * settings.platform_fee_bps + 5000) // 10000


class OrderRejected(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


@asynccontextmanager
async def all_market_locks(sessions=None):
    """Hold every market's lock (in a fixed order), e.g. for the demo reset."""
    from .. import db
    async with (sessions or db.sessionmaker())() as s:
        ids = sorted((await s.scalars(select(TradableClass.id))).all())
    held = []
    try:
        for i in ids:
            await _locks[i].acquire()
            held.append(i)
        yield
    finally:
        for i in reversed(held):
            _locks[i].release()


def _aware(dt):
    from datetime import timezone
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Exchange:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], gateway, on_trade=None):
        self.sessions = sessions
        self.gw = gateway
        self.on_trade = on_trade  # async callback(class_id), e.g. websocket broadcast

    # ---------- validation helpers ----------

    async def _check_price(self, price: int) -> None:
        if not (MIN_PRICE <= price <= MAX_PRICE):
            raise OrderRejected(422, "Price must be between $1 and $100,000")

    async def _check_seller_item(self, s: AsyncSession, user: User, class_id: str, item_id: str | None) -> Item:
        if not item_id:
            raise OrderRejected(422, "Choose which of your cards to sell")
        item = await s.get(Item, item_id)
        if item is None:
            raise OrderRejected(404, "Card not found")
        if item.owner_id != user.id:
            raise OrderRejected(403, "That card belongs to someone else")
        if item.status != "in_vault" or item.class_id != class_id:
            raise OrderRejected(400, "Only cards checked into the vault can be sold, in their own market")
        if not await self.gw.account_ready(user.stripe_account_id):
            raise OrderRejected(409, "Set up payouts before selling")
        listed = await s.scalar(select(Order.id).where(Order.item_id == item_id, Order.status == "open"))
        if listed:
            raise OrderRejected(409, "That card is already listed")
        return item

    async def _authorize(self, user: User, amount: int) -> str:
        if not (user.stripe_customer_id and user.stripe_payment_method):
            raise OrderRejected(409, "Add a payment method before buying")
        try:
            return await self.gw.authorize(user.stripe_customer_id, user.stripe_payment_method, amount)
        except PaymentDeclined as e:
            raise OrderRejected(402, str(e)) from e
        except PaymentError as e:
            raise OrderRejected(502, "The payment service is unavailable. Please try again.") from e

    # ---------- orders ----------

    async def place_order(self, user_id: str, class_id: str, side: str, price_cents: int,
                          item_id: str | None = None, *, payment_intent_id: str | None = None,
                          trigger_id: str | None = None, expires_at=None) -> Order:
        if side not in ("buy", "sell"):
            raise OrderRejected(422, "side must be buy or sell")
        await self._check_price(price_cents)
        async with _locks[class_id]:
            order = await self._place_locked(user_id, class_id, side, price_cents, item_id,
                                             payment_intent_id, trigger_id, expires_at)
        await self._after_trades(class_id)
        return order

    async def _place_locked(self, user_id, class_id, side, price, item_id, pi, trigger_id, expires_at) -> Order:
        async with self.sessions() as s:
            user = await s.get(User, user_id)
            if user is None or await s.get(TradableClass, class_id) is None:
                raise OrderRejected(404, "Market not found")
            if side == "sell":
                await self._check_seller_item(s, user, class_id, item_id)
            else:
                item_id = None
                pi = pi or await self._authorize(user, price)
            seq = (await s.scalar(select(func.max(Order.seq)))) or 0
            order = Order(user_id=user_id, class_id=class_id, side=side, price_cents=price, item_id=item_id,
                          payment_intent_id=pi, trigger_id=trigger_id, seq=seq + 1,
                          # a trigger's order lives no longer than the authorization it carries
                          expires_at=expires_at or now() + timedelta(days=settings.order_max_days))
            s.add(order)
            await s.commit()
            order_id = order.id
        await self._match(order_id)
        async with self.sessions() as s:
            return await s.get(Order, order_id)

    async def _safe_cancel(self, pi: str | None) -> None:
        """Release a hold. If the payment service is down, the hold lapses by itself within 7 days."""
        if not pi:
            return
        try:
            await self.gw.cancel(pi)
        except PaymentError:
            log.error("could not release authorization %s; it will lapse on its own", pi)

    async def _intent_status(self, pi: str) -> str:
        try:
            return await self.gw.intent_status(pi)
        except PaymentError:
            return "unknown"

    async def _expire(self, s: AsyncSession, o: Order) -> None:
        o.status = "expired"
        if o.side == "buy":
            await self._safe_cancel(o.payment_intent_id)

    async def _match(self, order_id: str) -> None:
        """Match one incoming order against the book. Caller holds the class lock."""
        while True:
            async with self.sessions() as s:
                incoming = await s.get(Order, order_id)
                if incoming.status != "open":
                    return
                opp = "sell" if incoming.side == "buy" else "buy"
                crosses = (Order.price_cents <= incoming.price_cents) if incoming.side == "buy" \
                    else (Order.price_cents >= incoming.price_cents)
                best = (Order.price_cents.asc() if opp == "sell" else Order.price_cents.desc())
                candidates = (await s.scalars(select(Order).where(and_(
                    Order.class_id == incoming.class_id, Order.side == opp, Order.status == "open",
                    Order.user_id != incoming.user_id, crosses)).order_by(best, Order.seq.asc()))).all()
                resting = None
                for c in candidates:
                    if _aware(c.expires_at) <= now():
                        await self._expire(s, c)
                        continue
                    resting = c
                    break
                await s.commit()
                if resting is None:
                    return
                resting_id = resting.id
            buy_id, sell_id = (order_id, resting_id) if incoming.side == "buy" else (resting_id, order_id)
            result = await self._fill(buy_id, sell_id, price=resting.price_cents)
            if result == "filled":
                return
            if result == "pending" or (result == "buy_failed" and incoming.side == "buy"):
                return  # payment unresolved (reconcile settles it) or the incoming buyer's payment failed
            # resting buyer's payment failed: try the next best buyer

    async def _fill(self, buy_id: str, sell_id: str, price: int) -> str:
        async with self.sessions() as s:
            buy, sell = await s.get(Order, buy_id), await s.get(Order, sell_id)
            item = await s.get(Item, sell.item_id)
            if item.owner_id != sell.user_id or item.status != "in_vault":
                sell.status = "cancelled"
                await s.commit()
                return "sell_invalid"
            buy.status = sell.status = "filling"
            buy.fill_order_id, buy.fill_price_cents = sell.id, price
            await s.commit()
            pi = buy.payment_intent_id
        try:
            await self.gw.capture(pi, price, idempotency_key=f"cap-{buy_id}")
        except PaymentError:
            status = await self._intent_status(pi)  # did it actually go through?
            if status == "unknown":
                log.error("capture for order %s unresolved; reconcile will settle it", buy_id)
                return "pending"
            if status != "succeeded":
                log.warning("capture failed for order %s (%s)", buy_id, status)
                if status == "requires_capture":
                    await self._safe_cancel(pi)
                await self._unwind(buy_id, "payment_failed")
                return "buy_failed"
        await self._complete_fill(buy_id)
        return "filled"

    async def _unwind(self, buy_id: str, buy_status: str) -> None:
        """Undo a 'filling' pair that never captured: the seller's listing goes back on the book."""
        async with self.sessions() as s:
            buy = await s.get(Order, buy_id)
            sell = await s.get(Order, buy.fill_order_id)
            buy.status, buy.fill_order_id, buy.fill_price_cents = buy_status, None, None
            if sell.status == "filling":
                sell.status = "open"
            await s.commit()

    async def _complete_fill(self, buy_id: str) -> None:
        """The buyer has paid: pay the seller and record the trade. Safe to run twice."""
        async with self.sessions() as s:
            buy = await s.get(Order, buy_id)
            if buy.status != "filling":
                return
            sell = await s.get(Order, buy.fill_order_id)
            item = await s.get(Item, sell.item_id)
            seller = await s.get(User, sell.user_id)
            price = buy.fill_price_cents
            fee = fee_cents(price)
            transfer_id = None
            try:
                transfer_id = await self.gw.transfer(price - fee, seller.stripe_account_id, buy.payment_intent_id,
                                                     idempotency_key=f"tr-{buy.id}")
            except PaymentError:
                log.error("payout to seller failed for sell order %s; listed for staff retry", sell.id)
            buy.status = sell.status = "filled"
            item.owner_id = buy.user_id
            s.add(Trade(class_id=sell.class_id, item_id=item.id, buyer_id=buy.user_id, seller_id=sell.user_id,
                        buy_order_id=buy.id, sell_order_id=sell.id, price_cents=price, fee_cents=fee,
                        transfer_id=transfer_id, payout_status="paid" if transfer_id else "pending"))
            s.add(CustodyEvent(item_id=item.id, event="traded", actor_id=None, details={
                "from": sell.user_id, "to": buy.user_id, "price_cents": price, "fee_cents": fee,
                "payout_pending": transfer_id is None}))
            await self._release_item(s, item.id, keep_order=sell.id)
            await s.commit()

    async def reconcile(self) -> int:
        """Settle fills interrupted by a crash or an unanswered payment call. Run at startup."""
        async with self.sessions() as s:
            rows = [(o.id, o.class_id, o.payment_intent_id) for o in (await s.scalars(
                select(Order).where(Order.status == "filling", Order.side == "buy"))).all()]
        settled = 0
        for buy_id, class_id, pi in rows:
            async with _locks[class_id]:
                status = await self._intent_status(pi)
                if status == "unknown":
                    continue
                if status == "succeeded":
                    await self._complete_fill(buy_id)
                else:
                    await self._unwind(buy_id, "open" if status == "requires_capture" else "payment_failed")
                settled += 1
        return settled

    async def retry_payout(self, trade_id: str) -> Trade:
        async with self.sessions() as s:
            trade = await s.get(Trade, trade_id)
            if trade is None:
                raise OrderRejected(404, "Trade not found")
            if trade.payout_status != "pending":
                raise OrderRejected(409, "That seller has already been paid")
            buy = await s.get(Order, trade.buy_order_id)
            seller = await s.get(User, trade.seller_id)
            try:
                tr = await self.gw.find_transfer(buy.payment_intent_id) or await self.gw.transfer(
                    trade.price_cents - trade.fee_cents, seller.stripe_account_id, buy.payment_intent_id,
                    idempotency_key=f"tr-{buy.id}-retry-{int(now().timestamp())}")
            except PaymentError as e:
                raise OrderRejected(502, f"Payout failed again: {e}") from e
            trade.transfer_id, trade.payout_status = tr, "paid"
            await s.commit()
            return trade

    async def ship_out(self, user_id: str, item_id: str) -> Item:
        """Take a card off the market and start shipping it, checked under the market lock."""
        from .vault import move
        async with self.sessions() as s:
            item = await s.get(Item, item_id)
            if item is None:
                raise OrderRejected(404, "Card not found")
            lock = _locks[item.class_id] if item.class_id else asyncio.Lock()
        async with lock:
            async with self.sessions() as s:
                item = await s.get(Item, item_id)
                if item.owner_id != user_id:
                    raise OrderRejected(403, "That card belongs to someone else")
                if item.status != "in_vault":
                    raise OrderRejected(409, "Only cards in the vault can be shipped out")
                await self._release_item(s, item_id)
                move(s, item, "shipping_out", user_id, "ship_out_requested")
                await s.commit()
                return item

    async def _release_item(self, s: AsyncSession, item_id: str, keep_order: str | None = None) -> None:
        """Take a card off the market: cancel its open sell orders and armed sell triggers."""
        for o in (await s.scalars(select(Order).where(Order.item_id == item_id, Order.status == "open"))).all():
            if o.id != keep_order:
                o.status = "cancelled"
        for t in (await s.scalars(select(Trigger).where(Trigger.item_id == item_id, Trigger.status == "armed"))).all():
            t.status = "cancelled"

    async def release_item(self, item_id: str) -> None:
        async with self.sessions() as s:
            item = await s.get(Item, item_id)
            lock = _locks[item.class_id] if item and item.class_id else asyncio.Lock()
        async with lock:
            async with self.sessions() as s:
                await self._release_item(s, item_id)
                await s.commit()

    async def cancel_order(self, user_id: str, order_id: str) -> Order:
        async with self.sessions() as s:
            o = await s.get(Order, order_id)
            if o is None or o.user_id != user_id:
                raise OrderRejected(404, "Order not found")
            class_id = o.class_id
        async with _locks[class_id]:
            async with self.sessions() as s:
                o = await s.get(Order, order_id)
                if o.status != "open":
                    raise OrderRejected(409, "That order is no longer open")
                o.status = "cancelled"
                await s.commit()
            if o.side == "buy":
                await self._safe_cancel(o.payment_intent_id)
            return o

    # ---------- triggers ----------

    async def place_trigger(self, user_id: str, class_id: str, kind: str, trigger_cents: int, limit_cents: int,
                            item_id: str | None = None) -> Trigger:
        if kind not in ("buy_below", *SELL_KINDS):
            raise OrderRejected(422, "kind must be buy_below, sell_above or sell_below")
        await self._check_price(trigger_cents)
        await self._check_price(limit_cents)
        async with _locks[class_id]:
            async with self.sessions() as s:
                user = await s.get(User, user_id)
                if user is None or await s.get(TradableClass, class_id) is None:
                    raise OrderRejected(404, "Market not found")
                pi = None
                if kind in SELL_KINDS:
                    await self._check_seller_item(s, user, class_id, item_id)
                    armed = await s.scalar(select(Trigger.id).where(Trigger.item_id == item_id,
                                                                    Trigger.status == "armed"))
                    if armed:
                        raise OrderRejected(409, "That card already has a price trigger")
                else:
                    item_id = None
                    pi = await self._authorize(user, limit_cents)  # auto-buy can never spend more than this
                t = Trigger(user_id=user_id, class_id=class_id, kind=kind, trigger_cents=trigger_cents,
                            limit_cents=limit_cents, item_id=item_id, payment_intent_id=pi,
                            expires_at=now() + timedelta(days=settings.order_max_days))
                s.add(t)
                await s.commit()
                return t

    async def cancel_trigger(self, user_id: str, trigger_id: str) -> Trigger:
        async with self.sessions() as s:
            t = await s.get(Trigger, trigger_id)
            if t is None or t.user_id != user_id:
                raise OrderRejected(404, "Trigger not found")
            claimed = await self._claim(s, trigger_id, "cancelled")
            await s.commit()
            if not claimed:
                raise OrderRejected(409, "That trigger is no longer armed")
            await self._safe_cancel(t.payment_intent_id)
            await s.refresh(t)
            return t

    @staticmethod
    async def _claim(s: AsyncSession, trigger_id: str, status: str) -> bool:
        """Move an armed trigger to `status`; False if someone else already did."""
        res = await s.execute(update(Trigger).where(Trigger.id == trigger_id, Trigger.status == "armed")
                              .values(status=status).execution_options(synchronize_session=False))
        return res.rowcount == 1

    async def _after_trades(self, class_id: str) -> None:
        """Notify listeners and fire triggers crossed by the last exchange trade (repeat until quiet)."""
        if self.on_trade:
            await self.on_trade(class_id)
        for _ in range(50):
            fired = await self._fire_one(class_id)
            if not fired:
                return

    async def _fire_one(self, class_id: str) -> bool:
        async with self.sessions() as s:
            last = await s.scalar(select(Trade.price_cents).where(Trade.class_id == class_id)
                                  .order_by(Trade.created_at.desc(), Trade.id.desc()).limit(1))
            if last is None:
                return False
            armed = (await s.scalars(select(Trigger).where(Trigger.class_id == class_id, Trigger.status == "armed")
                                     .order_by(Trigger.created_at))).all()
            for t in armed:
                tid, pi, kind, exp = t.id, t.payment_intent_id, t.kind, t.expires_at
                if _aware(exp) <= now():
                    if await self._claim(s, tid, "expired"):
                        await s.commit()
                        await self._safe_cancel(pi)
                    continue
                hit = (last <= t.trigger_cents) if kind in ("buy_below", "sell_below") else (last >= t.trigger_cents)
                if not hit:
                    continue
                if not await self._claim(s, tid, "fired"):
                    continue  # another sweep fired it
                await s.commit()
                side = "buy" if kind == "buy_below" else "sell"
                try:
                    order = await self.place_order(t.user_id, class_id, side, t.limit_cents, t.item_id,
                                                   payment_intent_id=pi, trigger_id=tid, expires_at=_aware(exp))
                except OrderRejected as e:
                    log.info("trigger %s could not place its order: %s", tid, e.detail)
                    await self._safe_cancel(pi)
                    return True
                async with self.sessions() as s2:
                    (await s2.get(Trigger, tid)).order_id = order.id
                    await s2.commit()
                return True
            await s.commit()
            return False
