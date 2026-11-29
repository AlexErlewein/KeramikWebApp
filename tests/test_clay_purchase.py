"""Clay purchase: weigh, tap card, book onto the GroundControl Laufzettel."""

import json

import httpx
import pytest
from sqlmodel import Session, select

from keramik_app import integration
from keramik_app.config import get_settings
from keramik_app.db import engine
from keramik_app.models import ClayPurchase

from conftest import set_weight


class FakeGroundControl:
    """Records requests and answers like GroundControl's /api/service/booking."""

    def __init__(self):
        self.requests: list[dict] = []
        self.mode = "ok"  # ok | unknown | down | error

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "down":
            raise httpx.ConnectError("boom", request=request)
        body = json.loads(request.content)
        self.requests.append({"body": body, "auth": request.headers.get("authorization")})
        if self.mode == "unknown":
            return httpx.Response(404, json={"detail": "Unknown card"})
        if self.mode == "error":
            return httpx.Response(503, json={"detail": "Service API is not configured"})
        return httpx.Response(
            200,
            json={
                "laufzettel_id": 42,
                "owner_name": "Anna Ton",
                "created_laufzettel": False,
                "duplicate": False,
                "material": {"calculated_price": round(body["menge"] * 0.004, 4)},
            },
        )


@pytest.fixture
def gc(monkeypatch):
    fake = FakeGroundControl()
    s = get_settings()
    monkeypatch.setattr(s, "groundcontrol_url", "http://gc.test")
    monkeypatch.setattr(s, "groundcontrol_token", "secret")
    monkeypatch.setattr(s, "groundcontrol_clay_variante_id", 12)
    monkeypatch.setattr(
        integration,
        "_client",
        lambda: httpx.AsyncClient(base_url="http://gc.test", transport=httpx.MockTransport(fake.handler)),
    )
    return fake


def purchases():
    with Session(engine) as db:
        return db.exec(select(ClayPurchase).order_by(ClayPurchase.id)).all()


def buy(client, rfid="04aabbcc"):
    return client.post("/api/clay/purchase", json={"rfid": rfid})


def test_books_onto_laufzettel(client, gc):
    client.app.state.scale.armed = True
    set_weight(client, 512.3)
    r = buy(client)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "status": "booked", "detail": None, "grams": 512.3,
        "laufzettel_id": 42, "owner_name": "Anna Ton", "price": 2.0492,
    }
    req = gc.requests[0]
    assert req["auth"] == "Bearer secret"
    assert req["body"]["uid"] == "04AABBCC"
    assert req["body"]["variante_id"] == 12 and req["body"]["menge"] == 512.3
    assert req["body"]["external_ref"].startswith("keramik-clay-")
    [p] = purchases()
    assert p.synced_at is not None and p.laufzettel_id == 42


def test_second_tap_needs_empty_scale(client, gc):
    client.app.state.scale.armed = True
    set_weight(client, 512.3)
    assert buy(client).status_code == 200
    r = buy(client)
    assert r.status_code == 409 and "leeren" in r.json()["detail"]
    assert len(gc.requests) == 1


@pytest.mark.anyio
async def test_scale_rearms_when_emptied(client):
    scale = client.app.state.scale
    scale.armed = False
    await scale._set_reading(300.0)
    assert scale.armed is False
    await scale._set_reading(1.0)
    assert scale.armed is True


def test_rejects_unstable_or_empty(client, gc):
    scale = client.app.state.scale
    scale.armed = True
    set_weight(client, 2.0)
    assert buy(client).status_code == 409  # below clay_min_grams
    set_weight(client, 500.0)
    scale._recent.append(520.0)  # still settling
    assert buy(client).status_code == 409
    assert purchases() == []


def test_unknown_card_is_rejected_and_rearms(client, gc):
    gc.mode = "unknown"
    client.app.state.scale.armed = True
    set_weight(client, 300.0)
    r = buy(client)
    assert r.status_code == 404 and r.json()["detail"] == "Karte unbekannt"
    assert client.app.state.scale.armed is True
    [p] = purchases()
    assert p.error == "Karte unbekannt" and p.synced_at is None


@pytest.mark.anyio
async def test_queued_when_groundcontrol_down_then_synced(client, gc):
    gc.mode = "down"
    client.app.state.scale.armed = True
    set_weight(client, 400.0)
    r = buy(client)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert purchases()[0].synced_at is None

    gc.mode = "ok"
    await integration.sync_pending()
    [p] = purchases()
    assert p.synced_at is not None and p.owner_name == "Anna Ton"
    # retry used the same idempotency key
    assert gc.requests[0]["body"]["external_ref"] == p.ref


def test_server_error_keeps_purchase_queued(client, gc):
    gc.mode = "error"
    client.app.state.scale.armed = True
    set_weight(client, 400.0)
    r = buy(client)
    assert r.json()["status"] == "queued"
    assert "not configured" in r.json()["detail"]
    [p] = purchases()
    assert p.synced_at is None and p.error is None


def test_local_only_without_groundcontrol(client):
    client.app.state.scale.armed = True
    set_weight(client, 250.0)
    r = buy(client)
    assert r.json()["status"] == "local"
    assert len(purchases()) == 1
