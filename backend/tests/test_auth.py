from tests.conftest import signup


async def test_signup_sets_cookie_and_me_works(client):
    user = await signup(client)
    assert user["email"] == "ann@example.com" and user["is_admin"] is False
    r = await client.get("/auth/me")
    assert r.status_code == 200 and r.json()["email"] == "ann@example.com"


async def test_duplicate_email_409(client):
    await signup(client)
    r = await client.post("/auth/signup", json={"email": "ANN@example.com", "password": "correct-horse-1", "confirm_adult": True})
    assert r.status_code == 409


async def test_must_confirm_adult_422(client):
    r = await client.post("/auth/signup", json={"email": "kid@example.com", "password": "correct-horse-1", "confirm_adult": False})
    assert r.status_code == 422


async def test_short_password_422(client):
    r = await client.post("/auth/signup", json={"email": "a@example.com", "password": "short", "confirm_adult": True})
    assert r.status_code == 422


async def test_login_wrong_password_401(client):
    await signup(client)
    await client.post("/auth/logout")
    r = await client.post("/auth/login", json={"email": "ann@example.com", "password": "wrong-password-1"})
    assert r.status_code == 401


async def test_login_then_logout(client):
    await signup(client)
    await client.post("/auth/logout")
    assert (await client.get("/auth/me")).status_code == 401
    r = await client.post("/auth/login", json={"email": "ann@example.com", "password": "correct-horse-1"})
    assert r.status_code == 200
    assert (await client.get("/auth/me")).status_code == 200


async def test_me_requires_login_401(client):
    assert (await client.get("/auth/me")).status_code == 401


async def test_health_reports_demo_mode(client):
    r = await client.get("/health")
    assert r.json() == {"status": "ok", "demo_mode": True}
