from collections.abc import AsyncIterator

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .config import settings
from .models import Base, User

_engine: AsyncEngine | None = None
_sessions: async_sessionmaker[AsyncSession] | None = None


async def configure(url: str | None = None) -> None:
    """Create the engine and tables. Beta uses create_all; migrations come before launch."""
    global _engine, _sessions
    await dispose()
    url = url or settings.database_url
    kwargs = {"connect_args": {"timeout": 30}} if url.startswith("sqlite") else {}
    _engine = create_async_engine(url, **kwargs)
    _sessions = async_sessionmaker(_engine, expire_on_commit=False)
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def dispose() -> None:
    global _engine, _sessions
    if _engine is not None:
        await _engine.dispose()
    _engine = _sessions = None


def sessionmaker() -> async_sessionmaker[AsyncSession]:
    if _sessions is None:
        raise RuntimeError("database not configured")
    return _sessions


async def get_session() -> AsyncIterator[AsyncSession]:
    async with sessionmaker()() as session:
        yield session


async def make_admin(email: str) -> None:
    async with sessionmaker()() as s:
        await s.execute(update(User).where(User.email == email.lower()).values(is_admin=True))
        await s.commit()
