import pytest
from httpx import ASGITransport, AsyncClient

from app import db
from app.config import settings
from app.main import create_app


@pytest.fixture(autouse=True)
async def database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "bcrypt_rounds", 4)
    await db.configure(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    yield
    await db.dispose()


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def signup(client, email="ann@example.com", password="correct-horse-1"):
    r = await client.post("/auth/signup", json={"email": email, "password": password, "confirm_adult": True})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
async def make_client(app):
    """Factory for extra logged-in clients (separate cookie jars)."""
    clients = []

    async def _make(email, admin=False):
        c = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        clients.append(c)
        user = await signup(c, email)
        if admin:
            await db.make_admin(email)
        return c, user

    yield _make
    for c in clients:
        await c.aclose()
