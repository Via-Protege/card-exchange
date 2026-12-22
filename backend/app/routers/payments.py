import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_session
from ..deps import current_user
from ..models import ProcessedEvent, User
from ..services.payments import get_gateway

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("/setup-intent")
async def setup_intent(user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                       gw=Depends(get_gateway)):
    user.stripe_customer_id = await gw.ensure_customer(user.email, user.stripe_customer_id)
    await session.commit()
    return {"mode": gw.mode, "publishable_key": settings.stripe_publishable_key or None,
            "client_secret": await gw.setup_intent(user.stripe_customer_id)}


class MethodIn(BaseModel):
    payment_method_id: str = Field(min_length=4, max_length=64)


@router.post("/method")
async def save_method(body: MethodIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                      gw=Depends(get_gateway)):
    if not gw.valid_method(body.payment_method_id):
        raise HTTPException(422, "That payment method isn't valid here")
    user.stripe_customer_id = await gw.ensure_customer(user.email, user.stripe_customer_id)
    user.stripe_payment_method = body.payment_method_id
    await session.commit()
    return {"ok": True}


@router.post("/seller-onboarding")
async def seller_onboarding(user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                            gw=Depends(get_gateway)):
    user.stripe_account_id, url = await gw.onboarding_link(user.email, user.stripe_account_id)
    await session.commit()
    return {"url": url}


@router.get("/status")
async def status(user: User = Depends(current_user), gw=Depends(get_gateway)):
    return {"mode": gw.mode, "has_payment_method": bool(user.stripe_payment_method),
            "seller_ready": await gw.account_ready(user.stripe_account_id)}


@router.post("/webhook")
async def webhook(request: Request, session: AsyncSession = Depends(get_session)):
    if not settings.stripe_webhook_secret:
        raise HTTPException(400, "Webhooks are not configured")
    payload = await request.body()
    try:
        event = stripe.Webhook.construct_event(payload, request.headers.get("Stripe-Signature", ""),
                                               settings.stripe_webhook_secret)
    except (ValueError, stripe.SignatureVerificationError) as e:
        raise HTTPException(400, "Invalid signature") from e
    session.add(ProcessedEvent(id=event["id"]))
    try:
        await session.commit()
    except IntegrityError:
        return {"received": True, "duplicate": True}
    # Seller readiness and payment state are checked live against Stripe, so events are only recorded.
    return {"received": True, "duplicate": False}
