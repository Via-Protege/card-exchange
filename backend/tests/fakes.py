"""Test helpers shared across test files."""
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
SUBS = {"centering_front_lr": 55, "centering_front_tb": 52, "centering_back_lr": 60,
        "centering_back_tb": 58, "corners": 8.5, "edges": 9, "surface": 8}


def prediction(psa=8.0, sgc=8.5, status="ok", name="Charizard"):
    if status != "ok":
        return {"status": status, "basis": "dorothy_estimate", "card": None, "psa": None, "sgc": None,
                "flags": {"photo_quality_too_low": status == "retake_photos"},
                "photo_guidance": "Retake in even light." if status == "retake_photos" else None}
    return {
        "status": "ok", "basis": "dorothy_estimate",
        "card": {"name": name, "set_name": "Base Set", "year": 1999, "number": "4/102", "variant": "Holo", "confidence": 0.9},
        "psa": {"grade": psa, "sub_scores": SUBS, "confidence": 0.8, "reasons": ["Consistent with PSA 8 (estimate)"]},
        "sgc": {"grade": sgc, "label": "PRISTINE" if sgc == 10 else None, "sub_scores": SUBS, "confidence": 0.7, "reasons": ["x"]},
        "flags": {}, "photo_guidance": None,
    }


class StubGrader:
    def __init__(self, predict=None, intake=None, slab=None, error=None):
        self._predict = predict or prediction()
        self._intake = intake
        self._slab = slab
        self.error = error
        self.calls = []

    async def predict(self, front, back, category, hint, seller_id):
        self.calls.append(("predict", category, hint, seller_id))
        if self.error:
            raise self.error
        return self._predict

    async def verify_intake(self, seller, vault, original):
        self.calls.append(("verify_intake", original))
        if self.error:
            raise self.error
        return self._intake

    async def verify_slab(self, front, back, cert_record):
        self.calls.append(("verify_slab", cert_record))
        if self.error:
            raise self.error
        return self._slab


async def make_user(email, payment_method="pm_fake_visa", seller=True, admin=False):
    from app import db
    from app.models import User
    async with db.sessionmaker()() as s:
        u = User(email=email, password_hash="x", is_admin=admin, stripe_customer_id=f"cus_{email}",
                 stripe_payment_method=payment_method, stripe_account_id=f"acct_{email}" if seller else None)
        s.add(u)
        await s.commit()
        return u.id


async def vaulted_item(owner_id, basis="PSA", grade=9.0, name="Charizard"):
    """A card already checked into the vault and tradable. Returns (item_id, class_id)."""
    from app import db
    from app.models import Item
    from app.services.catalog import class_for, upsert_card
    async with db.sessionmaker()() as s:
        card = await upsert_card(s, "pokemon", name, "Base Set", 1999, "4/102", "Holo")
        tc = await class_for(s, card.id, basis, grade, create=True)
        item = Item(owner_id=owner_id, original_owner_id=owner_id, card_id=card.id, basis=basis, grade=grade,
                    final_grade=grade, class_id=tc.id, status="in_vault")
        s.add(item)
        await s.commit()
        return item.id, tc.id


async def get(model, id_):
    from app import db
    async with db.sessionmaker()() as s:
        return await s.get(model, id_)
