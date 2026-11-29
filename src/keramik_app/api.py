"""REST + WebSocket endpoints."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session

from . import integration, wheels
from .db import engine, get_session
from .events import broadcaster
from .config import get_settings
from .models import ClayBookingKind, ClayPurchase
from .scale import ScaleService

router = APIRouter(prefix="/api")


def get_scale(request: Request) -> ScaleService:
    return request.app.state.scale


class RfidIn(BaseModel):
    rfid: str = Field(min_length=1, max_length=64)

    @field_validator("rfid")
    @classmethod
    def normalize(cls, v: str) -> str:
        # Same convention as GroundControl: UIDs are always uppercased.
        v = v.strip().upper()
        if not v:
            raise ValueError("leere UID")
        return v


class ClayIn(RfidIn):
    kind: ClayBookingKind


def _raise(exc: wheels.WheelError):
    raise HTTPException(exc.status_code, exc.message)


# --- Scale ----------------------------------------------------------------
@router.get("/scale")
def scale_state(scale: ScaleService = Depends(get_scale)):
    return scale.snapshot()


@router.post("/scale/tare")
async def scale_tare(scale: ScaleService = Depends(get_scale)):
    try:
        await scale.tare()
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    return scale.snapshot()


# --- Wheels ---------------------------------------------------------------
@router.get("/wheels")
def list_wheels(db: Session = Depends(get_session)):
    return wheels.wheel_status(db)


@router.post("/wheels/{wheel_id}/lock")
async def lock_wheel(wheel_id: int, body: RfidIn):
    try:
        s = await wheels.lock(wheel_id, body.rfid)
    except wheels.WheelError as exc:
        _raise(exc)
    return {"ok": True, "session_id": s.id}


@router.post("/wheels/{wheel_id}/verify")
def verify_wheel(wheel_id: int, body: RfidIn):
    try:
        return wheels.verify(wheel_id, body.rfid)
    except wheels.WheelError as exc:
        _raise(exc)


@router.post("/wheels/{wheel_id}/release")
async def release_wheel(wheel_id: int, body: RfidIn):
    try:
        s = await wheels.release(wheel_id, body.rfid)
    except wheels.WheelError as exc:
        _raise(exc)
    return {"ok": True, "session_id": s.id, "duration_seconds": s.duration_seconds}


@router.post("/wheels/{wheel_id}/clay")
async def book_clay(wheel_id: int, body: ClayIn, scale: ScaleService = Depends(get_scale)):
    # The weight is taken from the scale on the server, not from the client.
    if not scale.connected or scale.net is None:
        raise HTTPException(503, "Waage nicht verbunden")
    if not scale.stable:
        raise HTTPException(409, "Gewicht noch nicht stabil")
    try:
        b = await wheels.book_clay(wheel_id, body.rfid, body.kind, scale.net)
    except wheels.WheelError as exc:
        _raise(exc)
    return {"ok": True, "booking_id": b.id, "grams": b.grams}


# --- Clay purchase (weigh, tap card -> GroundControl Laufzettel) ----------
# Serialises the weight check + "disarm" so one weighing can't be booked twice.
_purchase_lock = asyncio.Lock()


@router.post("/clay/purchase")
async def purchase_clay(body: RfidIn, scale: ScaleService = Depends(get_scale)):
    """Book the clay currently on the scale onto the card holder's Laufzettel."""
    min_g = get_settings().clay_min_grams
    async with _purchase_lock:
        if not scale.connected or scale.net is None:
            raise HTTPException(503, "Waage nicht verbunden")
        if not scale.armed:
            raise HTTPException(409, "Schon gebucht – bitte erst die Waage leeren")
        if scale.net < min_g:
            raise HTTPException(409, "Kein Ton auf der Waage")
        if not scale.stable:
            raise HTTPException(409, "Gewicht noch nicht stabil")
        with Session(engine) as db:
            purchase = ClayPurchase(rfid=body.rfid, grams=round(scale.net, 1))
            db.add(purchase)
            db.commit()
            db.refresh(purchase)
        scale.armed = False
    await broadcaster.broadcast(scale.snapshot())

    result = await integration.push_purchase(purchase.id)
    with Session(engine) as db:
        purchase = db.get(ClayPurchase, purchase.id)
    if result.status == "rejected":
        scale.armed = True  # nothing was booked; let them retry with another card
        await broadcaster.broadcast(scale.snapshot())
        raise HTTPException(404, result.detail or "Karte unbekannt")
    return {
        "status": result.status,
        "detail": result.detail,
        "grams": purchase.grams,
        "laufzettel_id": purchase.laufzettel_id,
        "owner_name": purchase.owner_name,
        "price": purchase.price,
    }


# --- Live updates ---------------------------------------------------------
@router.websocket("/ws")
async def websocket(ws: WebSocket):
    await broadcaster.connect(ws)
    await broadcaster.send(ws, ws.app.state.scale.snapshot())
    with Session(engine) as db:
        await broadcaster.send(ws, {"type": "wheels", "wheels": wheels.wheel_status(db)})
    try:
        while True:
            await ws.receive_text()  # keep-alive pings from the client
    except WebSocketDisconnect:
        broadcaster.disconnect(ws)
