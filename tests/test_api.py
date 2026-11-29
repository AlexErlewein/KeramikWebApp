import os

os.environ["KERAMIK_DATABASE_URL"] = "sqlite:///data/test.db"
os.environ["KERAMIK_SCALE_SOURCE"] = "off"

import pytest
from fastapi.testclient import TestClient

from keramik_app.db import engine
from keramik_app.main import app
from sqlmodel import SQLModel


@pytest.fixture
def client():
    SQLModel.metadata.drop_all(engine)
    with TestClient(app) as c:
        yield c


def set_weight(client, grams):
    scale = client.app.state.scale
    scale.connected = True
    scale.gross = grams
    scale._recent.clear()
    scale._recent.extend([grams] * scale._recent.maxlen)


def test_six_wheels_free(client):
    wheels = client.get("/api/wheels").json()
    assert len(wheels) == 6 and not any(w["in_use"] for w in wheels)


def test_lock_release_flow(client):
    assert client.post("/api/wheels/2/lock", json={"rfid": "A1B2C3D4"}).status_code == 200
    assert client.get("/api/wheels").json()[1]["in_use"]
    # nobody else can take or free it
    assert client.post("/api/wheels/2/lock", json={"rfid": "OTHER"}).status_code == 409
    assert client.post("/api/wheels/2/release", json={"rfid": "OTHER"}).status_code == 403
    r = client.post("/api/wheels/2/release", json={"rfid": "A1B2C3D4"})
    assert r.status_code == 200 and r.json()["duration_seconds"] >= 0
    assert not client.get("/api/wheels").json()[1]["in_use"]


def test_clay_booking_and_tare(client):
    client.post("/api/wheels/1/lock", json={"rfid": "X"})
    set_weight(client, 1200.0)
    r = client.post("/api/wheels/1/clay", json={"rfid": "X", "kind": "initial"})
    assert r.json()["grams"] == 1200.0
    set_weight(client, 300.0)
    r = client.post("/api/wheels/1/clay", json={"rfid": "X", "kind": "return"})
    assert r.json()["grams"] == -300.0
    assert client.get("/api/wheels").json()[0]["clay_g"] == 900.0
    # tare
    client.post("/api/scale/tare")
    assert client.get("/api/scale").json()["net"] == 0.0


def test_websocket_snapshot(client):
    with client.websocket_connect("/api/ws") as ws:
        assert ws.receive_json()["type"] == "weight"
        assert len(ws.receive_json()["wheels"]) == 6


def test_uid_uppercased(client):
    client.post("/api/wheels/4/lock", json={"rfid": " 04aabbccdd "})
    assert client.post("/api/wheels/4/release", json={"rfid": "04AABBCCDD"}).status_code == 200


def test_parse_uid():
    from keramik_app.scale import parse_uid

    assert parse_uid(b'{"uid": "04aabb", "member_id": "1"}') == "04AABB"
    assert parse_uid(b"04aabb") == "04AABB"
    assert parse_uid(b'{"foo": 1}') is None


def test_parse_scale_factor_kg():
    from keramik_app.config import Settings
    from keramik_app.scale import ScaleService

    svc = ScaleService(Settings(mqtt_scale_factor=1000))
    assert svc._parse(b"-0.003") == -3.0
    assert svc._parse(b"0.512") == 512.0
    assert svc._parse(b"nan-ish") is None
