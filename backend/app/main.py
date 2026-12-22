from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import db
from .config import settings
from .routers import admin, auth, cards, market, payments, vault


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if db._engine is None:  # tests configure their own database
            await db.configure()
        yield

    app = FastAPI(title="Via Protego Card Exchange", version="0.1.0", lifespan=lifespan)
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
