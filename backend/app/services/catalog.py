from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Card, Item, TradableClass, Trade

BASIS_LABEL = {"DOROTHY-PSA": "Dorothy estimate · PSA scale", "PSA": "PSA", "SGC": "SGC"}


def grade_label(basis: str, grade: float) -> str:
    g = int(grade) if float(grade).is_integer() else grade
    return f"{BASIS_LABEL[basis]} {g}"


async def upsert_card(s: AsyncSession, category: str, name: str, set_name: str = "", year: int = 0,
                      number: str = "", variant: str = "") -> Card:
    key = dict(category=category, name=name.strip(), set_name=(set_name or "").strip(), year=year or 0,
               number=(number or "").strip(), variant=(variant or "").strip())
    card = await s.scalar(select(Card).filter_by(**key))
    if card is None:
        card = Card(**key)
        s.add(card)
        await s.flush()
    return card


async def class_for(s: AsyncSession, card_id: str, basis: str, grade: float, create: bool = False) -> TradableClass | None:
    tc = await s.scalar(select(TradableClass).filter_by(card_id=card_id, basis=basis, grade=grade))
    if tc is None and create:
        tc = TradableClass(card_id=card_id, basis=basis, grade=grade)
        s.add(tc)
        await s.flush()
    return tc


async def last_trade_cents(s: AsyncSession, class_id: str) -> int | None:
    return await s.scalar(select(Trade.price_cents).where(Trade.class_id == class_id)
                          .order_by(desc(Trade.created_at)).limit(1))


async def item_value_cents(s: AsyncSession, item: Item) -> int | None:
    tc = await class_for(s, item.card_id, item.basis, item.final_grade or item.grade)
    return await last_trade_cents(s, tc.id) if tc else None


def card_out(c: Card) -> dict:
    return {"id": c.id, "category": c.category, "name": c.name, "set_name": c.set_name, "year": c.year or None,
            "number": c.number, "variant": c.variant}


def item_out(item: Item, value_cents: int | None = None) -> dict:
    grade = item.final_grade or item.grade
    gain = value_cents - item.cost_basis_cents if value_cents is not None and item.cost_basis_cents is not None else None
    return {"id": item.id, "card": card_out(item.card), "status": item.status, "basis": item.basis,
            "grade": grade, "grade_label": grade_label(item.basis, grade), "class_id": item.class_id,
            "cert_number": item.cert_number, "cost_basis_cents": item.cost_basis_cents,
            "value_cents": value_cents, "gain_cents": gain, "intake_code": item.intake_code,
            "decision_due": item.decision_due.isoformat() if item.decision_due else None,
            "prediction": item.prediction, "intake_result": item.intake_result}
