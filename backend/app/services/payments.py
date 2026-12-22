"""Payments: Stripe Connect in manual-capture mode, or an in-memory fake for keyless demos and tests.

Money is never held by Via Protego: a buy order is a Stripe authorization capped at the order's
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
        self.fail_next_capture = False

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

    async def capture(self, intent_id: str, amount: int) -> None:
        intent = self.intents.get(intent_id)
        if self.fail_next_capture:
            self.fail_next_capture = False
            raise PaymentError("capture failed (test)")
        if not intent or intent["status"] != "requires_capture" or amount > intent["amount"]:
            raise PaymentError("authorization not capturable")
        intent.update(captured=amount, status="succeeded")

    async def cancel(self, intent_id: str) -> None:
        intent = self.intents.get(intent_id)
        if intent and intent["status"] == "requires_capture":
            intent["status"] = "canceled"

    async def onboarding_link(self, email: str, account_id: str | None) -> tuple[str, str]:
        return account_id or f"acct_fake_{secrets.token_hex(6)}", f"{settings.frontend_url}/account?onboarding=done"

    async def account_ready(self, account_id: str | None) -> bool:
        return bool(account_id)

    async def transfer(self, amount: int, account_id: str, intent_id: str) -> str:
        tr = f"tr_fake_{secrets.token_hex(6)}"
        self.transfers.append({"id": tr, "amount": amount, "destination": account_id, "source": intent_id})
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

    async def capture(self, intent_id: str, amount: int) -> None:
        try:
            await self._call(self.client.v1.payment_intents.capture, intent_id, {"amount_to_capture": amount})
        except stripe.StripeError as e:
            raise PaymentError(str(e)) from e

    async def cancel(self, intent_id: str) -> None:
        try:
            await self._call(self.client.v1.payment_intents.cancel, intent_id)
        except stripe.InvalidRequestError:
            pass  # already captured or cancelled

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

    async def transfer(self, amount: int, account_id: str, intent_id: str) -> str:
        try:
            pi = await self._call(self.client.v1.payment_intents.retrieve, intent_id)
            tr = await self._call(self.client.v1.transfers.create, {
                "amount": amount, "currency": "usd", "destination": account_id,
                "source_transaction": pi.latest_charge, "transfer_group": intent_id,
            })
        except stripe.StripeError as e:
            raise PaymentError(str(e)) from e
        return tr.id


_fake = FakeGateway()


def get_gateway():
    if settings.stripe_secret_key:
        return StripeGateway(settings.stripe_secret_key)
    return _fake
