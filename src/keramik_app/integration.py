"""Connection to MakerPi GroundControl (members, Laufzettel, billing).

Clay purchases are stored locally first (:class:`ClayPurchase`) and then pushed to
GroundControl's service API (``POST /api/service/booking``). GroundControl resolves the
card UID to a member, finds or creates today's open Laufzettel and prices the clay from
its catalog. Each purchase carries a unique ``ref`` that GroundControl uses as an
idempotency key, so retries can never book twice.

Outcomes of a push:

* ``booked``   – accepted; ``synced_at``, Laufzettel id, name and price are stored.
* ``rejected`` – card unknown to GroundControl; ``error`` is set, never retried.
* ``queued``   – GroundControl unreachable or misconfigured; retried by :func:`sync_pending`.
* ``local``    – no GroundControl configured; stays pending until it is.

Wheel sessions and wheel clay bookings are still local only.
"""

import asyncio
import logging
from dataclasses import dataclass

import httpx
from sqlmodel import Session, col, select

from .config import get_settings
from .db import engine
from .models import ClayPurchase, utcnow

log = logging.getLogger(__name__)

# Serialises pushes so the background loop and a fresh purchase don't send the same row twice.
_push_lock = asyncio.Lock()


@dataclass
class PushResult:
    status: str  # booked | rejected | queued | local
    detail: str | None = None


def _configured() -> bool:
    s = get_settings()
    return bool(s.groundcontrol_url and s.groundcontrol_token and s.groundcontrol_clay_variante_id)


async def _post(client: httpx.AsyncClient, purchase: ClayPurchase) -> httpx.Response:
    s = get_settings()
    return await client.post(
        "/api/service/booking",
        json={
            "uid": purchase.rfid,
            "variante_id": s.groundcontrol_clay_variante_id,
            "menge": purchase.grams,
            "external_ref": purchase.ref,
            "source": s.groundcontrol_source,
        },
        headers={"Authorization": f"Bearer {s.groundcontrol_token}"},
    )


async def _push(client: httpx.AsyncClient, db: Session, purchase: ClayPurchase) -> PushResult:
    try:
        resp = await _post(client, purchase)
    except httpx.HTTPError as exc:
        log.warning("GroundControl unreachable for %s: %s", purchase.ref, exc)
        return PushResult("queued", "GroundControl nicht erreichbar")

    detail = None
    try:
        detail = resp.json().get("detail")
    except ValueError:
        pass

    if resp.status_code == 200:
        data = resp.json()
        purchase.synced_at = utcnow()
        purchase.laufzettel_id = data.get("laufzettel_id")
        purchase.owner_name = data.get("owner_name")
        purchase.price = (data.get("material") or {}).get("calculated_price")
        db.add(purchase)
        db.commit()
        return PushResult("booked")
    if resp.status_code == 404 and detail == "Unknown card":
        purchase.error = "Karte unbekannt"
        db.add(purchase)
        db.commit()
        return PushResult("rejected", purchase.error)

    # Auth/config/server problems: keep it and retry later.
    log.error("GroundControl rejected %s: %s %s", purchase.ref, resp.status_code, detail)
    return PushResult("queued", f"GroundControl: {detail or resp.status_code}")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=get_settings().groundcontrol_url, timeout=5)


async def push_purchase(purchase_id: int) -> PushResult:
    """Push one purchase right away (called after weighing)."""
    if not _configured():
        return PushResult("local")
    async with _push_lock:
        with Session(engine) as db:
            purchase = db.get(ClayPurchase, purchase_id)
            if purchase is None or purchase.synced_at or purchase.error:
                return PushResult("booked" if purchase and purchase.synced_at else "rejected")
            async with _client() as client:
                return await _push(client, db, purchase)


async def sync_pending() -> None:
    """Retry purchases that weren't accepted yet (runs periodically)."""
    if not _configured():
        return
    async with _push_lock:
        with Session(engine) as db:
            pending = db.exec(
                select(ClayPurchase)
                .where(col(ClayPurchase.synced_at).is_(None), col(ClayPurchase.error).is_(None))
                .order_by(ClayPurchase.id)
            ).all()
            if not pending:
                return
            async with _client() as client:
                for purchase in pending:
                    result = await _push(client, db, purchase)
                    if result.status == "queued":
                        break  # GroundControl down: don't hammer it, try again next round
