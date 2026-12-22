import pytest

from app.services.payments import FakeGateway, get_gateway
from app.services.prices import NullPriceSource, PokemonTCGSource, get_price_source
from tests.conftest import signup
from tests.fakes import make_user, vaulted_item


@pytest.fixture
def gw(app):
    g = FakeGateway()
    app.dependency_overrides[get_gateway] = lambda: g
    app.dependency_overrides[get_price_source] = lambda: NullPriceSource()
    return g


async def ready(client):
    await client.post("/payments/method", json={"payment_method_id": "pm_fake_visa"})
    await client.post("/payments/seller-onboarding")


async def test_place_buy_order_and_see_book(client, gw):
    await signup(client)
    await ready(client)
    _, cls = await vaulted_item(await make_user("s@x.com"))
    r = await client.post("/market/orders", json={"class_id": cls, "side": "buy", "price_cents": 5000})
    assert r.status_code == 200 and r.json()["status"] == "open"
    detail = (await client.get(f"/market/classes/{cls}")).json()
    assert detail["summary"]["bid_cents"] == 5000 and detail["summary"]["ask_cents"] is None
    assert detail["book"]["bids"] == [{"price_cents": 5000, "count": 1}]
    assert detail["grade_label"] == "PSA 9"
    assert len(detail["my_orders"]) == 1


async def test_full_trade_over_http_updates_summary(client, gw, make_client):
    seller, _ = await make_client("seller@x.com")
    await ready(seller)
    await signup(client)
    await ready(client)
    me = (await seller.get("/auth/me")).json()
    item, cls = await vaulted_item(me["id"])
    assert (await seller.post("/market/orders", json={"class_id": cls, "side": "sell", "price_cents": 10000,
                                                      "item_id": item})).status_code == 200
    r = await client.post("/market/orders", json={"class_id": cls, "side": "buy", "price_cents": 10000})
    assert r.json()["status"] == "filled"
    summary = (await client.get("/market/classes")).json()[0]
    assert summary["last_cents"] == 10000 and summary["trades_24h"] == 1
    mine = (await client.get("/cards/mine")).json()["items"]
    assert mine[0]["id"] == item and mine[0]["value_cents"] == 10000


async def test_order_errors_have_clear_status(client, gw):
    await signup(client)
    _, cls = await vaulted_item(await make_user("s@x.com"))
    r = await client.post("/market/orders", json={"class_id": cls, "side": "buy", "price_cents": 5000})
    assert r.status_code == 409 and "payment method" in r.json()["detail"]
    r = await client.post("/market/orders", json={"class_id": cls, "side": "buy", "price_cents": 50})
    assert r.status_code == 422


async def test_cancel_order_over_http(client, gw):
    await signup(client)
    await ready(client)
    _, cls = await vaulted_item(await make_user("s@x.com"))
    oid = (await client.post("/market/orders", json={"class_id": cls, "side": "buy", "price_cents": 5000})).json()["id"]
    assert (await client.delete(f"/market/orders/{oid}")).json()["status"] == "cancelled"
    assert (await client.delete(f"/market/orders/{oid}")).status_code == 409


async def test_trigger_over_http(client, gw):
    await signup(client)
    await ready(client)
    _, cls = await vaulted_item(await make_user("s@x.com"))
    r = await client.post("/market/triggers", json={"class_id": cls, "kind": "buy_below", "trigger_cents": 4000,
                                                    "limit_cents": 4200})
    assert r.status_code == 200 and r.json()["status"] == "armed"
    assert len((await client.get("/market/triggers/mine")).json()) == 1
    assert (await client.delete(f"/market/triggers/{r.json()['id']}")).json()["status"] == "cancelled"


async def test_unknown_market_404(client, gw):
    await signup(client)
    assert (await client.get("/market/classes/nope")).status_code == 404


async def test_pokemon_reference_price_parsed_and_cached(app, client):
    import httpx
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(200, json={"data": [{"name": "Charizard", "tcgplayer": {"prices": {
            "holofoil": {"market": 412.5}, "normal": {"market": 99.0}}}}]})

    src = PokemonTCGSource(transport=httpx.MockTransport(handler))
    app.dependency_overrides[get_price_source] = lambda: src
    app.dependency_overrides[get_gateway] = lambda: FakeGateway()
    await signup(client)
    _, cls = await vaulted_item(await make_user("s@x.com"))
    ref = (await client.get(f"/market/classes/{cls}")).json()["reference"]
    assert ref["price_cents"] == 41250 and "ungraded" in ref["note"].lower()
    await client.get(f"/market/classes/{cls}")
    assert len(calls) == 1  # cached
