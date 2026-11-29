"""Connection to MakerPi GroundControl (members, Laufzettel, billing).

Placeholder for now: finished wheel sessions and clay bookings are stored locally with
``synced_at = NULL``; :func:`sync_pending` is meant to push them and mark them as synced.

Plan, based on what GroundControl offers today:

* Wheel time: GroundControl already bills time per device. If a ``DevicePricing`` entry
  exists for e.g. ``toepferscheibe_1``, a scan on MQTT ``toepferscheibe_1/scan`` with
  ``{"uid": ...}`` starts a ``DeviceSession`` on the member's Laufzettel, and a second
  scan ends and bills it. The reply comes back on ``toepferscheibe_1/user_info``.
  This app could publish those scans on lock/release, so no REST login is needed.
* Clay: ``POST /api/laufzettel/{id}/material`` with ``variante_id`` of a catalog entry
  that uses ``pricing_model = per_gram``. A return booking would be a negative ``menge``.
  This needs authentication, which GroundControl only offers via a session cookie
  (no API token for services yet).
* Member names: the scan reply on ``{device_id}/user_info`` contains ``owner_name``.
"""

import logging

import httpx
from sqlmodel import Session, col, select

from .config import get_settings
from .db import engine
from .models import ClayBooking, WheelSession, utcnow

log = logging.getLogger(__name__)


async def lookup_user(rfid: str) -> dict | None:
    """TODO: fetch member info (name, allowed?) for an RFID token from the external app."""
    return None


async def sync_pending() -> None:
    settings = get_settings()
    if not settings.external_api_url:
        return
    with Session(engine) as db:
        sessions = db.exec(
            select(WheelSession).where(
                col(WheelSession.ended_at).is_not(None), col(WheelSession.synced_at).is_(None)
            )
        ).all()
        bookings = db.exec(select(ClayBooking).where(col(ClayBooking.synced_at).is_(None))).all()
        if not sessions and not bookings:
            return
        payload = {
            "sessions": [
                {
                    "id": s.id,
                    "wheel_id": s.wheel_id,
                    "rfid": s.rfid,
                    "started_at": s.started_at.isoformat(),
                    "ended_at": s.ended_at.isoformat(),
                    "duration_seconds": s.duration_seconds,
                }
                for s in sessions
            ],
            "clay_bookings": [
                {"id": b.id, "session_id": b.session_id, "kind": b.kind, "grams": b.grams,
                 "created_at": b.created_at.isoformat()}
                for b in bookings
            ],
        }
        headers = {"Authorization": f"Bearer {settings.external_api_token}"} if settings.external_api_token else {}
        try:
            async with httpx.AsyncClient(base_url=settings.external_api_url, timeout=10) as client:
                resp = await client.post("/keramik/sync", json=payload, headers=headers)  # TODO: real endpoint
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("Sync to external app failed: %s", exc)
            return
        now = utcnow()
        for item in [*sessions, *bookings]:
            item.synced_at = now
            db.add(item)
        db.commit()
