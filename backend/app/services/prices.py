"""Exchange prices (from our own trades) and external reference prices."""
from datetime import timedelta

import httpx
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Card, Order, PriceReference, Trade, now


async def class_summary(s: AsyncSession, class_id: str) -> dict:
    last = await s.scalar(select(Trade.price_cents).where(Trade.class_id == class_id)
                          .order_by(desc(Trade.created_at), desc(Trade.id)).limit(1))
    day_ago = now() - timedelta(hours=24)
    before = await s.scalar(select(Trade.price_cents).where(Trade.class_id == class_id, Trade.created_at < day_ago)
                            .order_by(desc(Trade.created_at)).limit(1))
    trades_24h = await s.scalar(select(func.count()).select_from(Trade)
                                .where(Trade.class_id == class_id, Trade.created_at >= day_ago))
    bid = await s.scalar(select(func.max(Order.price_cents)).where(
        Order.class_id == class_id, Order.side == "buy", Order.status == "open", Order.expires_at > now()))
    ask = await s.scalar(select(func.min(Order.price_cents)).where(
        Order.class_id == class_id, Order.side == "sell", Order.status == "open", Order.expires_at > now()))
    change = round((last - before) / before * 100, 2) if last and before else None
    return {"last_cents": last, "bid_cents": bid, "ask_cents": ask, "change_24h_pct": change,
            "trades_24h": trades_24h}


async def book(s: AsyncSession, class_id: str) -> dict:
    async def levels(side, order):
        rows = (await s.execute(select(Order.price_cents, func.count()).where(
            Order.class_id == class_id, Order.side == side, Order.status == "open", Order.expires_at > now())
            .group_by(Order.price_cents).order_by(order))).all()
        return [{"price_cents": p, "count": c} for p, c in rows]
    return {"bids": await levels("buy", Order.price_cents.desc()), "asks": await levels("sell", Order.price_cents.asc())}


async def history(s: AsyncSession, class_id: str, limit: int = 200) -> list[dict]:
    rows = (await s.execute(select(Trade.price_cents, Trade.created_at).where(Trade.class_id == class_id)
                            .order_by(desc(Trade.created_at)).limit(limit))).all()
    return [{"price_cents": p, "at": t.isoformat()} for p, t in reversed(rows)]


class NullPriceSource:
    name = "none"

    async def lookup(self, card: Card) -> tuple[int | None, str]:
        return None, "No market reference yet"


class PokemonTCGSource:
    """Raw (ungraded) TCGplayer market prices via the public Pokémon TCG API."""
    name = "pokemontcg"
    URL = "https://api.pokemontcg.io/v2/cards"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport

    async def lookup(self, card: Card) -> tuple[int | None, str]:
        if card.category != "pokemon":
            return None, "No market reference yet"
        safe = lambda v: str(v).replace('"', "")
        q = f'name:"{safe(card.name)}"'
        if card.set_name:
            q += f' set.name:"{safe(card.set_name)}"'
        if card.number:
            q += f' number:"{safe(card.number.split("/")[0])}"'
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=10) as c:
                r = await c.get(self.URL, params={"q": q, "pageSize": 1})
            r.raise_for_status()
            prices = r.json()["data"][0]["tcgplayer"]["prices"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError):
            return None, "No market reference yet"
        markets = [v.get("market") for v in prices.values() if isinstance(v, dict) and v.get("market")]
        if not markets:
            return None, "No market reference yet"
        return round(max(markets) * 100), "Raw (ungraded) market price, TCGplayer via Pokémon TCG API"


def get_price_source():
    return PokemonTCGSource()


async def reference(s: AsyncSession, card: Card, source, max_age_hours: int = 6) -> dict:
    cached = await s.scalar(select(PriceReference).where(PriceReference.card_id == card.id)
                            .order_by(desc(PriceReference.fetched_at)).limit(1))
    if cached is None or cached.fetched_at.replace(tzinfo=None) < (now() - timedelta(hours=max_age_hours)).replace(tzinfo=None):
        price, note = await source.lookup(card)
        cached = PriceReference(card_id=card.id, source=source.name, price_cents=price, note=note)
        s.add(cached)
        await s.commit()
    return {"price_cents": cached.price_cents, "note": cached.note, "source": cached.source,
            "fetched_at": cached.fetched_at.isoformat()}
