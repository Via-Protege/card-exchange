"""Payments: Stripe Connect in manual-capture mode, or an in-memory fake for keyless demos and tests.

Money is never held by Storm Cellar Security: a buy order is a Stripe authorization capped at the order's
maximum price; a fill captures the fill price and transfers the seller's share.
"""
import asyncio
import secrets

import stripe

from ..config import settings


class PaymentDeclined(Exception):
    """The buyer's card was declined or needs the buyer to approve (3-D Secure)."""


class PaymentError(Exception):
    """A capture, cancel or transfer failed."""


class FakeGateway:
    mode = "fake"

    def __init__(self):
        self.intents: dict[str, dict] = {}
        self.transfers: list[dict] = []
        self.fail_next_capture = False   # capture fails, nothing captured
        self.fail_after_capture = False  # capture succeeds but the call errors (e.g. timeout)
        self.fail_cancel = False         # cancel hits a payment-service outage
        self.fail_next_transfer = False
        self._keys: dict[str, str] = {}  # idempotency key -> result

    async def ensure_customer(self, email: str, existing: str | None) -> str:
        return existing or f"cus_fake_{secrets.token_hex(6)}"

    async def setup_intent(self, customer: str) -> str | None:
        return None

    def valid_method(self, pm: str) -> bool:
        return pm.startswith("pm_fake_")

    async def authorize(self, customer: str, pm: str, amount: int) -> str:
        if pm == "pm_fake_decline":
            raise PaymentDeclined("Your card was declined (test card).")
        pi = f"pi_fake_{secrets.token_hex(8)}"
        self.intents[pi] = {"amount": amount, "captured": 0, "status": "requires_capture"}
        return pi

    async def capture(self, intent_id: str, amount: int, idempotency_key: str | None = None) -> None:
        intent = self.intents.get(intent_id)
        if idempotency_key and idempotency_key in self._keys:
            return
        if self.fail_next_capture:
            self.fail_next_capture = False
            raise PaymentError("capture failed (test)")
        if not intent or intent["status"] != "requires_capture" or amount > intent["amount"]:
            raise PaymentError("authorization not capturable")
        intent.update(captured=amount, status="succeeded")
        if idempotency_key:
            self._keys[idempotency_key] = intent_id
        if self.fail_after_capture:
            self.fail_after_capture = False
            raise PaymentError("timed out (test)")

    async def intent_status(self, intent_id: str) -> str:
        return self.intents[intent_id]["status"]

    async def cancel(self, intent_id: str) -> None:
        if self.fail_cancel:
            raise PaymentError("payment service unavailable (test)")
        intent = self.intents.get(intent_id)
        if intent and intent["status"] == "requires_capture":
            intent["status"] = "canceled"

    async def find_transfer(self, intent_id: str) -> str | None:
        return next((t["id"] for t in self.transfers if t["source"] == intent_id), None)

    async def onboarding_link(self, email: str, account_id: str | None) -> tuple[str, str]:
        return account_id or f"acct_fake_{secrets.token_hex(6)}", f"{settings.frontend_url}/account?onboarding=done"

    async def account_ready(self, account_id: str | None) -> bool:
        return bool(account_id)

    async def transfer(self, amount: int, account_id: str, intent_id: str, idempotency_key: str | None = None) -> str:
        if idempotency_key and idempotency_key in self._keys:
            return self._keys[idempotency_key]
        if self.fail_next_transfer:
            self.fail_next_transfer = False
            raise PaymentError("transfer failed (test)")
        tr = f"tr_fake_{secrets.token_hex(6)}"
        self.transfers.append({"id": tr, "amount": amount, "destination": account_id, "source": intent_id})
        if idempotency_key:
            self._keys[idempotency_key] = tr
        return tr


class StripeGateway:
    mode = "stripe"

    def __init__(self, secret_key: str, client=None):
        self.client = client or stripe.StripeClient(secret_key)

    async def _call(self, fn, *args):
        return await asyncio.to_thread(fn, *args)

    def valid_method(self, pm: str) -> bool:
        return pm.startswith("pm_")

    async def ensure_customer(self, email: str, existing: str | None) -> str:
        if existing:
            return existing
        return (await self._call(self.client.v1.customers.create, {"email": email})).id

    async def setup_intent(self, customer: str) -> str | None:
        si = await self._call(self.client.v1.setup_intents.create,
                              {"customer": customer, "usage": "off_session",
                               "automatic_payment_methods": {"enabled": True, "allow_redirects": "never"}})
        return si.client_secret

    async def authorize(self, customer: str, pm: str, amount: int) -> str:
        try:
            pi = await self._call(self.client.v1.payment_intents.create, {
                "amount": amount, "currency": "usd", "customer": customer, "payment_method": pm,
                "capture_method": "manual", "confirm": True, "off_session": True,
            })
        except stripe.CardError as e:
            raise PaymentDeclined(e.user_message or "Your card was declined.") from e
        except stripe.StripeError as e:
            raise PaymentError(str(e)) from e
        if pi.status != "requires_capture":
            raise PaymentDeclined("Your bank needs you to approve this payment. Please update your card.")
        return pi.id

    async def capture(self, intent_id: str, amount: int, idempotency_key: str | None = None) -> None:
        options = {"idempotency_key": idempotency_key} if idempotency_key else {}
        try:
            await self._call(self.client.v1.payment_intents.capture, intent_id, {"amount_to_capture": amount}, options)
        except stripe.StripeError as e:
            raise PaymentError(str(e)) from e

    async def intent_status(self, intent_id: str) -> str:
        try:
            return (await self._call(self.client.v1.payment_intents.retrieve, intent_id)).status
        except stripe.StripeError as e:
            raise PaymentError(str(e)) from e

    async def cancel(self, intent_id: str) -> None:
        try:
            await self._call(self.client.v1.payment_intents.cancel, intent_id)
        except stripe.InvalidRequestError:
            pass  # already captured or cancelled
        except stripe.StripeError as e:
            raise PaymentError(str(e)) from e

    async def onboarding_link(self, email: str, account_id: str | None) -> tuple[str, str]:
        if not account_id:
            acct = await self._call(self.client.v1.accounts.create, {
                "email": email,
                "controller": {"stripe_dashboard": {"type": "express"}, "fees": {"payer": "application"},
                               "losses": {"payments": "application"}},
                "capabilities": {"transfers": {"requested": True}},
            })
            account_id = acct.id
        link = await self._call(self.client.v1.account_links.create, {
            "account": account_id, "type": "account_onboarding",
            "refresh_url": f"{settings.frontend_url}/account?onboarding=retry",
            "return_url": f"{settings.frontend_url}/account?onboarding=done",
        })
        return account_id, link.url

    async def account_ready(self, account_id: str | None) -> bool:
        if not account_id:
            return False
        acct = await self._call(self.client.v1.accounts.retrieve, account_id)
        return getattr(acct.capabilities, "transfers", None) == "active"

    async def transfer(self, amount: int, account_id: str, intent_id: str, idempotency_key: str | None = None) -> str:
        options = {"idempotency_key": idempotency_key} if idempotency_key else {}
        try:
            pi = await self._call(self.client.v1.payment_intents.retrieve, intent_id)
            tr = await self._call(self.client.v1.transfers.create, {
                "amount": amount, "currency": "usd", "destination": account_id,
                "source_transaction": pi.latest_charge, "transfer_group": intent_id,
            }, options)
        except stripe.StripeError as e:
            raise PaymentError(str(e)) from e
        return tr.id

    async def find_transfer(self, intent_id: str) -> str | None:
        """An existing payout for this sale, so a retry never pays twice."""
        try:
            page = await self._call(self.client.v1.transfers.list, {"transfer_group": intent_id, "limit": 1})
        except stripe.StripeError as e:
            raise PaymentError(str(e)) from e
        return page.data[0].id if page.data else None


_fake = FakeGateway()


def get_gateway():
    if settings.stripe_secret_key:
        return StripeGateway(settings.stripe_secret_key)
    return _fake
