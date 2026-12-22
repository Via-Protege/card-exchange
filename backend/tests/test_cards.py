import pytest

from app.services.grading import GradingUnavailable, get_grading_client
from tests.conftest import signup
from tests.fakes import JPEG, StubGrader, prediction


@pytest.fixture
def grader(app):
    g = StubGrader()
    app.dependency_overrides[get_grading_client] = lambda: g
    return g


async def scan(client, front=JPEG, category="pokemon"):
    return await client.post("/cards/scan", files={"front": ("f.jpg", front, "image/jpeg"),
                                                   "back": ("b.jpg", JPEG, "image/jpeg")},
                             data={"category": category, "hint": "Base Set Charizard"})


async def test_scan_returns_estimate_and_sends_seller_id(client, grader):
    user = await signup(client)
    r = await scan(client)
    assert r.status_code == 200
    body = r.json()
    assert body["prediction"]["basis"] == "dorothy_estimate" and body["scan_id"]
    assert grader.calls[0] == ("predict", "pokemon", "Base Set Charizard", user["id"])


async def test_scan_requires_login(client, grader):
    assert (await scan(client)).status_code == 401


async def test_scan_rejects_non_image_415(client, grader):
    await signup(client)
    assert (await scan(client, front=b"MZ\x90\x00" * 10)).status_code == 415


async def test_add_card_creates_not_in_vault_item(client, grader):
    await signup(client)
    scan_id = (await scan(client)).json()["scan_id"]
    r = await client.post("/cards", json={"scan_id": scan_id})
    assert r.status_code == 200
    item = r.json()
    assert item["status"] == "not_in_vault" and item["grade"] == 8 and item["basis"] == "DOROTHY-PSA"
    assert item["grade_label"] == "Dorothy estimate · PSA scale 8"
    mine = (await client.get("/cards/mine")).json()
    assert [i["id"] for i in mine["items"]] == [item["id"]]


async def test_user_can_correct_identity(client, grader):
    await signup(client)
    scan_id = (await scan(client)).json()["scan_id"]
    item = (await client.post("/cards", json={"scan_id": scan_id, "name": "Blastoise", "number": "2/102"})).json()
    assert item["card"]["name"] == "Blastoise" and item["card"]["number"] == "2/102"


async def test_retake_scan_cannot_be_added(client, app):
    app.dependency_overrides[get_grading_client] = lambda: StubGrader(predict=prediction(status="retake_photos"))
    await signup(client)
    scan_id = (await scan(client)).json()["scan_id"]
    assert (await client.post("/cards", json={"scan_id": scan_id})).status_code == 409


async def test_scan_cannot_be_added_twice(client, grader):
    await signup(client)
    scan_id = (await scan(client)).json()["scan_id"]
    await client.post("/cards", json={"scan_id": scan_id})
    assert (await client.post("/cards", json={"scan_id": scan_id})).status_code == 409


async def test_other_users_scan_and_item_403(client, grader, make_client):
    await signup(client)
    scan_id = (await scan(client)).json()["scan_id"]
    item = (await client.post("/cards", json={"scan_id": scan_id})).json()
    other, _ = await make_client("bob@example.com")
    assert (await other.patch(f"/cards/{item['id']}", json={"cost_basis_cents": 100})).status_code == 403
    scan2 = (await scan(client)).json()["scan_id"]
    assert (await other.post("/cards", json={"scan_id": scan2})).status_code == 403


async def test_cost_basis_and_gain(client, grader):
    await signup(client)
    scan_id = (await scan(client)).json()["scan_id"]
    item = (await client.post("/cards", json={"scan_id": scan_id})).json()
    r = await client.patch(f"/cards/{item['id']}", json={"cost_basis_cents": 12500})
    assert r.status_code == 200 and r.json()["cost_basis_cents"] == 12500
    mine = (await client.get("/cards/mine")).json()
    assert mine["items"][0]["value_cents"] is None and mine["totals"]["cost_basis_cents"] == 12500


async def test_dorothy_down_502(client, app):
    app.dependency_overrides[get_grading_client] = lambda: StubGrader(error=GradingUnavailable("down"))
    await signup(client)
    r = await scan(client)
    assert r.status_code == 502 and "try again" in r.json()["detail"].lower()
