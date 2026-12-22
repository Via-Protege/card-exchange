import pytest
from sqlalchemy import func, select

from app import db
from app.config import settings
from app.models import Item, Order, Trade, Trigger
from app.services.grading import get_grading_client
from app.services.payments import FakeGateway, get_gateway
from tests.fakes import JPEG, StubGrader, get, prediction


def intake_result(psa=8.0, status="ok", same="yes"):
    p = prediction(psa=psa)
    if status != "ok":
        return {"status": status, "basis": "dorothy_estimate", "same_card": None, "match_reasons": [],
                "condition_changes": [], "flags": {}, "psa": None, "sgc": None, "photo_guidance": "Retake"}
    return {"status": "ok", "basis": "dorothy_estimate", "same_card": same, "match_reasons": ["Same print dot"],
            "condition_changes": [], "flags": {}, "psa": p["psa"], "sgc": p["sgc"], "photo_guidance": None}


@pytest.fixture
def grader(app):
    g = StubGrader(predict=prediction(psa=8.0), intake=intake_result(8.0),
                   slab={"status": "ok", "verdict": "consistent", "label_matches_record": True,
                         "card_matches_record": True, "tamper_signs": [], "photo_guidance": None})
    app.dependency_overrides[get_grading_client] = lambda: g
    gw = FakeGateway()
    app.dependency_overrides[get_gateway] = lambda: gw
    return g


async def owned_item(c):
    r = await c.post("/cards/scan", files={"front": ("f.jpg", JPEG, "image/jpeg"), "back": ("b.jpg", JPEG, "image/jpeg")},
                     data={"category": "pokemon"})
    return (await c.post("/cards", json={"scan_id": r.json()["scan_id"]})).json()["id"]


async def checkin(admin, code, **cert):
    return await admin.post("/admin/vault/checkin", data={"intake_code": code, **cert},
                            files={"front": ("f.jpg", JPEG, "image/jpeg"), "back": ("b.jpg", JPEG, "image/jpeg")})


async def test_demo_mail_in_is_admin_only(grader, make_client):
    user, _ = await make_client("u@x.com")
    item = await owned_item(user)
    r = await user.post("/vault/intake", json={"item_id": item})
    assert r.status_code == 403 and "launch" in r.json()["detail"].lower()


async def test_raw_card_full_flow_to_in_vault(grader, make_client):
    admin, _ = await make_client("owner@x.com", admin=True)
    item = await owned_item(admin)
    r = await admin.post("/vault/intake", json={"item_id": item})
    assert r.status_code == 200 and r.json()["status"] == "in_transit"
    code = r.json()["intake_code"]
    r = await checkin(admin, code)
    assert r.status_code == 200 and r.json()["status"] == "pending_review"
    assert any(c[0] == "verify_intake" for c in grader.calls)
    queue = (await admin.get("/admin/vault/queue")).json()
    assert [i["id"] for i in queue] == [item]
    r = await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})
    body = r.json()
    assert body["status"] == "in_vault" and body["class_id"] and body["grade_label"] == "Dorothy estimate · PSA scale 8"


async def test_lower_final_grade_waits_for_seller_then_accept(grader, make_client):
    grader._intake = intake_result(7.0)
    admin, _ = await make_client("owner@x.com", admin=True)
    item = await owned_item(admin)
    code = (await admin.post("/vault/intake", json={"item_id": item})).json()["intake_code"]
    await checkin(admin, code)
    r = await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})
    assert r.json()["status"] == "awaiting_seller" and r.json()["decision_due"]
    r = await admin.post(f"/vault/{item}/accept")
    assert r.json()["status"] == "in_vault" and r.json()["grade"] == 7.0


async def test_seller_can_return_instead(grader, make_client):
    grader._intake = intake_result(7.0)
    admin, _ = await make_client("owner@x.com", admin=True)
    item = await owned_item(admin)
    code = (await admin.post("/vault/intake", json={"item_id": item})).json()["intake_code"]
    await checkin(admin, code)
    await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})
    assert (await admin.post(f"/vault/{item}/return")).json()["status"] == "returned"


async def test_unanswered_decision_auto_returns_after_due(grader, make_client):
    from datetime import timedelta
    from app.models import now
    grader._intake = intake_result(7.0)
    admin, _ = await make_client("owner@x.com", admin=True)
    item = await owned_item(admin)
    code = (await admin.post("/vault/intake", json={"item_id": item})).json()["intake_code"]
    await checkin(admin, code)
    await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})
    async with db.sessionmaker()() as s:
        (await s.get(Item, item)).decision_due = now() - timedelta(minutes=1)
        await s.commit()
    await admin.get("/admin/vault/queue")  # runs the sweep
    assert (await get(Item, item)).status == "returned"


async def test_slab_checkin_uses_cert_record(grader, make_client):
    admin, _ = await make_client("owner@x.com", admin=True)
    item = await owned_item(admin)
    code = (await admin.post("/vault/intake", json={"item_id": item})).json()["intake_code"]
    r = await checkin(admin, code, cert_company="PSA", cert_number="12345678", cert_grade="9")
    assert r.status_code == 200
    assert grader.calls[-1][0] == "verify_slab" and grader.calls[-1][1]["cert_number"] == "12345678"
    body = (await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})).json()
    assert body["status"] == "in_vault" and body["grade_label"] == "PSA 9" and body["cert_number"] == "12345678"


async def test_inconsistent_slab_cannot_be_approved(grader, make_client):
    grader._slab = {"status": "ok", "verdict": "inconsistent", "label_matches_record": False,
                    "card_matches_record": True, "tamper_signs": ["Label font differs"], "photo_guidance": None}
    admin, _ = await make_client("owner@x.com", admin=True)
    item = await owned_item(admin)
    code = (await admin.post("/vault/intake", json={"item_id": item})).json()["intake_code"]
    await checkin(admin, code, cert_company="PSA", cert_number="1", cert_grade="10")
    r = await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})
    assert r.status_code == 409
    assert (await admin.post(f"/admin/vault/{item}/decision", json={"decision": "reject", "note": "fake"})).json()["status"] == "returned"


async def test_illegal_transition_409_and_non_admin_403(grader, make_client):
    admin, _ = await make_client("owner@x.com", admin=True)
    user, _ = await make_client("u@x.com")
    item = await owned_item(admin)
    assert (await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})).status_code == 409
    assert (await user.get("/admin/vault/queue")).status_code == 403
    assert (await admin.post(f"/vault/{item}/accept")).status_code == 409


async def test_ship_out_disabled_in_demo(grader, make_client):
    admin, _ = await make_client("owner@x.com", admin=True)
    item = await owned_item(admin)
    assert (await admin.post(f"/vault/{item}/ship-out")).status_code == 403


async def test_ship_out_when_live_removes_listing(grader, make_client, monkeypatch):
    admin, _ = await make_client("owner@x.com", admin=True)
    await admin.post("/payments/seller-onboarding")
    item = await owned_item(admin)
    code = (await admin.post("/vault/intake", json={"item_id": item})).json()["intake_code"]
    await checkin(admin, code)
    cls = (await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})).json()["class_id"]
    order = (await admin.post("/market/orders", json={"class_id": cls, "side": "sell", "price_cents": 5000,
                                                       "item_id": item})).json()
    monkeypatch.setattr(settings, "demo_mode", False)
    r = await admin.post(f"/vault/{item}/ship-out")
    assert r.json()["status"] == "shipping_out"
    assert (await get(Order, order["id"])).status == "cancelled"


async def test_demo_reset_returns_cards_and_releases_auths(grader, make_client, app):
    gw = FakeGateway()
    app.dependency_overrides[get_gateway] = lambda: gw
    admin, owner = await make_client("owner@x.com", admin=True)
    buyer, _ = await make_client("b@x.com")
    for c in (admin, buyer):
        await c.post("/payments/method", json={"payment_method_id": "pm_fake_visa"})
        await c.post("/payments/seller-onboarding")
    items = [await owned_item(admin) for _ in range(2)]
    classes = []
    for item in items:
        code = (await admin.post("/vault/intake", json={"item_id": item})).json()["intake_code"]
        await checkin(admin, code)
        classes.append((await admin.post(f"/admin/vault/{item}/decision", json={"decision": "approve"})).json()["class_id"])
    cls = classes[0]
    await admin.post("/market/orders", json={"class_id": cls, "side": "sell", "price_cents": 5000, "item_id": items[0]})
    await buyer.post("/market/orders", json={"class_id": cls, "side": "buy", "price_cents": 5000})  # trade
    open_buy = (await buyer.post("/market/orders", json={"class_id": cls, "side": "buy", "price_cents": 4000})).json()
    trig = (await buyer.post("/market/triggers", json={"class_id": cls, "kind": "buy_below", "trigger_cents": 3000,
                                                       "limit_cents": 3000})).json()
    assert (await buyer.post("/admin/reset")).status_code == 403
    r = await admin.post("/admin/reset")
    assert r.status_code == 200
    async with db.sessionmaker()() as s:
        for model in (Order, Trade, Trigger):
            assert await s.scalar(select(func.count()).select_from(model)) == 0
    assert (await get(Item, items[0])).owner_id == owner["id"]
    open_pi = [k for k, v in gw.intents.items() if v["amount"] in (4000, 3000)]
    assert open_pi and all(gw.intents[k]["status"] == "canceled" for k in open_pi)


async def test_checkin_sends_dorothy_only_structured_original(grader, make_client):
    """I8: free text from the seller's scan (reasons, hint echoes) never goes back into Dorothy's prompt."""
    admin, _ = await make_client("owner@x.com", admin=True)
    item = await owned_item(admin)
    code = (await admin.post("/vault/intake", json={"item_id": item})).json()["intake_code"]
    await checkin(admin, code)
    original = next(c[1] for c in grader.calls if c[0] == "verify_intake")
    assert set(original) == {"card", "psa", "sgc"}
    assert set(original["psa"]) == {"grade"} and "reasons" not in str(original)


async def test_portfolio_never_shows_a_bare_vault_grade():
    """Anti-goal: every grade shown carries its label. (Checked in the frontend source.)"""
    from pathlib import Path
    src = (Path(__file__).parents[2] / "frontend/app/portfolio/page.tsx").read_text()
    assert "Vault grade {i.grade}" not in src
