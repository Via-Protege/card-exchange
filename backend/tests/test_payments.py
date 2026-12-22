import hashlib
import hmac
import json
import time
from types import SimpleNamespace

import pytest

from app.config import settings
from app.services.payments import FakeGateway, PaymentDeclined, PaymentError, StripeGateway, get_gateway
from tests.conftest import signup


@pytest.fixture
def gateway(app):
    g = FakeGateway()
    app.dependency_overrides[get_gateway] = lambda: g
    return g


async def test_fake_authorize_capture_less_then_cannot_recapture():
    g = FakeGateway()
    pi = await g.authorize("cus_1", "pm_fake_visa", 5000)
    await g.capture(pi, 4200)
    assert g.intents[pi]["captured"] == 4200
    with pytest.raises(PaymentError):
        await g.capture(pi, 100)


async def test_fake_capture_more_than_authorized_fails():
    g = FakeGateway()
    pi = await g.authorize("cus_1", "pm_fake_visa", 1000)
    with pytest.raises(PaymentError):
        await g.capture(pi, 1001)


async def test_fake_decline():
    with pytest.raises(PaymentDeclined):
        await FakeGateway().authorize("cus_1", "pm_fake_decline", 1000)


async def test_fake_cancel_releases():
    g = FakeGateway()
    pi = await g.authorize("cus_1", "pm_fake_visa", 1000)
    await g.cancel(pi)
    assert g.intents[pi]["status"] == "canceled"
    await g.cancel(pi)  # idempotent


class FakeStripe:
    """Records calls to the Stripe client used by StripeGateway."""
    def __init__(self, decline=False):
        self.calls = []
        self.decline = decline
        outer = self

        class PI:
            def create(self, params):
                outer.calls.append(("pi.create", params))
                if outer.decline:
                    import stripe
                    raise stripe.CardError("Your card was declined.", None, "card_declined")
                return SimpleNamespace(id="pi_1", status="requires_capture")
        self.v1 = SimpleNamespace(payment_intents=PI())


async def test_stripe_authorize_uses_manual_capture_off_session():
    fs = FakeStripe()
    pi = await StripeGateway("sk_test_x", client=fs).authorize("cus_1", "pm_1", 2500)
    name, params = fs.calls[0]
    assert pi == "pi_1"
    assert params["capture_method"] == "manual" and params["off_session"] is True and params["confirm"] is True
    assert params["amount"] == 2500 and params["currency"] == "usd"


async def test_stripe_card_error_becomes_declined():
    with pytest.raises(PaymentDeclined):
        await StripeGateway("sk_test_x", client=FakeStripe(decline=True)).authorize("cus_1", "pm_1", 2500)


async def test_save_payment_method_and_status(client, gateway):
    await signup(client)
    r = await client.post("/payments/setup-intent")
    assert r.json()["mode"] == "fake"
    assert (await client.post("/payments/method", json={"payment_method_id": "pm_fake_visa"})).status_code == 200
    st = (await client.get("/payments/status")).json()
    assert st["has_payment_method"] is True and st["seller_ready"] is False


async def test_fake_mode_rejects_real_looking_method(client, gateway):
    await signup(client)
    r = await client.post("/payments/method", json={"payment_method_id": "pm_1Abc"})
    assert r.status_code == 422


async def test_seller_onboarding_makes_seller_ready_in_fake_mode(client, gateway):
    await signup(client)
    r = await client.post("/payments/seller-onboarding")
    assert r.status_code == 200 and r.json()["url"]
    assert (await client.get("/payments/status")).json()["seller_ready"] is True


def _signed(payload: dict, secret: str) -> tuple[bytes, str]:
    body = json.dumps(payload).encode()
    t = int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return body, f"t={t},v1={sig}"


async def test_webhook_bad_signature_400(client, monkeypatch):
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_test")
    r = await client.post("/payments/webhook", content=b"{}", headers={"Stripe-Signature": "t=1,v1=bad"})
    assert r.status_code == 400


async def test_webhook_processed_once(client, monkeypatch):
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_test")
    event = {"id": "evt_1", "object": "event", "type": "account.updated", "data": {"object": {"id": "acct_1"}}}
    body, sig = _signed(event, "whsec_test")
    first = await client.post("/payments/webhook", content=body, headers={"Stripe-Signature": sig})
    second = await client.post("/payments/webhook", content=body, headers={"Stripe-Signature": sig})
    assert first.json() == {"received": True, "duplicate": False}
    assert second.json() == {"received": True, "duplicate": True}


async def test_webhook_without_secret_configured_400(client):
    r = await client.post("/payments/webhook", content=b"{}", headers={"Stripe-Signature": "x"})
    assert r.status_code == 400
