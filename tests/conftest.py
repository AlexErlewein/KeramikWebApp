import os

os.environ["KERAMIK_DATABASE_URL"] = "sqlite:///data/test.db"
os.environ["KERAMIK_SCALE_SOURCE"] = "off"
# Never talk to a real GroundControl from tests, whatever .env says.
os.environ["KERAMIK_GROUNDCONTROL_URL"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from keramik_app.db import engine  # noqa: E402
from keramik_app.main import app  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"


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
