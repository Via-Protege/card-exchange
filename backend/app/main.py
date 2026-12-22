import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import db
from .config import settings
from .services.matching import Exchange
from .services.payments import get_gateway
from .routers import admin, auth, cards, market, payments, vault


DEV_SECRET = "dev-only-insecure-secret-change-me"


def check_settings() -> None:
    """Refuse to run with development security settings once real accounts or real Stripe keys are involved."""
    serious = not settings.demo_mode or bool(settings.stripe_secret_key)
    if serious and (settings.session_secret == DEV_SECRET or len(settings.session_secret) < 32):
        raise RuntimeError("Set SESSION_SECRET to a long random value (see backend/.env.example)")
    if not settings.demo_mode and not settings.session_cookie_secure:
        raise RuntimeError("Set SESSION_COOKIE_SECURE=true and serve the app over HTTPS before leaving demo mode")


def create_app() -> FastAPI:
    check_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if db._engine is None:  # tests configure their own database
            await db.configure()
        settled = await Exchange(db.sessionmaker(), get_gateway()).reconcile()
        if settled:
            logging.getLogger("exchange").warning("reconciled %d interrupted fills at startup", settled)
        yield

    app = FastAPI(title="Storm Cellar Security Card Exchange", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins_list, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])
    app.include_router(auth.router)
    app.include_router(cards.router)
    app.include_router(payments.router)
    app.include_router(market.router)
    app.include_router(market.ws_router)
    app.include_router(vault.router)
    app.include_router(admin.router)

    @app.get("/health")
    async def health():
        return {"status": "ok", "demo_mode": settings.demo_mode}

    return app


app = create_app()
