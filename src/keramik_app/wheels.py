"""Business logic for pottery wheels: locking, releasing and clay bookings."""

import asyncio
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, select

from .db import engine
from .events import broadcaster
from .models import ClayBooking, ClayBookingKind, Wheel, WheelSession, utcnow


class WheelError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# Serialises lock/release so two taps at the same time can't both win.
_lock = asyncio.Lock()


def _ms(dt: datetime | None) -> int | None:
    # Epoch milliseconds (UTC) – unambiguous for old Safari's Date parsing.
    return None if dt is None else int(dt.timestamp() * 1000)


def _mask(rfid: str) -> str:
    return "…" + rfid[-4:] if len(rfid) > 4 else rfid


def _open_session(db: Session, wheel_id: int) -> WheelSession | None:
    return db.exec(
        select(WheelSession).where(WheelSession.wheel_id == wheel_id, col(WheelSession.ended_at).is_(None))
    ).first()


def _clay_sum(db: Session, session_id: int) -> float:
    return sum(b.grams for b in db.exec(select(ClayBooking).where(ClayBooking.session_id == session_id)))


def wheel_status(db: Session) -> list[dict[str, Any]]:
    result = []
    for wheel in db.exec(select(Wheel).order_by(Wheel.id)):
        s = _open_session(db, wheel.id)
        result.append(
            {
                "id": wheel.id,
                "name": wheel.name,
                "in_use": s is not None,
                "user": _mask(s.rfid) if s else None,  # later: real name from external app
                "since": _ms(s.started_at) if s else None,
                "clay_g": round(_clay_sum(db, s.id), 1) if s else None,
            }
        )
    return result


async def broadcast_status() -> None:
    with Session(engine) as db:
        await broadcaster.broadcast({"type": "wheels", "wheels": wheel_status(db)})


def _get_wheel(db: Session, wheel_id: int) -> Wheel:
    wheel = db.get(Wheel, wheel_id)
    if wheel is None:
        raise WheelError("Scheibe nicht gefunden", 404)
    return wheel


def _require_owner(db: Session, wheel_id: int, rfid: str) -> WheelSession:
    s = _open_session(db, wheel_id)
    if s is None:
        raise WheelError("Scheibe ist nicht belegt", 409)
    if s.rfid != rfid:
        raise WheelError("Scheibe ist von jemand anderem belegt", 403)
    return s


async def lock(wheel_id: int, rfid: str) -> WheelSession:
    async with _lock:
        with Session(engine) as db:
            _get_wheel(db, wheel_id)
            if _open_session(db, wheel_id):
                raise WheelError("Scheibe ist bereits belegt", 409)
            # TODO: validate rfid against the external web app (member exists, allowed, ...)
            s = WheelSession(wheel_id=wheel_id, rfid=rfid)
            db.add(s)
            db.commit()
            db.refresh(s)
    await broadcast_status()
    return s


def verify(wheel_id: int, rfid: str) -> dict[str, Any]:
    """Check that ``rfid`` owns the wheel; returns session info for the UI."""
    with Session(engine) as db:
        _get_wheel(db, wheel_id)
        s = _require_owner(db, wheel_id, rfid)
        return {"session_id": s.id, "since": _ms(s.started_at), "clay_g": round(_clay_sum(db, s.id), 1)}


async def release(wheel_id: int, rfid: str) -> WheelSession:
    async with _lock:
        with Session(engine) as db:
            _get_wheel(db, wheel_id)
            s = _require_owner(db, wheel_id, rfid)
            s.ended_at = utcnow()
            db.add(s)
            db.commit()
            db.refresh(s)
    await broadcast_status()
    return s


async def book_clay(wheel_id: int, rfid: str, kind: ClayBookingKind, grams: float) -> ClayBooking:
    if grams <= 0:
        raise WheelError("Kein Gewicht auf der Waage")
    async with _lock:
        with Session(engine) as db:
            _get_wheel(db, wheel_id)
            s = _require_owner(db, wheel_id, rfid)
            signed = grams if kind is ClayBookingKind.INITIAL else -grams
            if kind is ClayBookingKind.RETURN and _clay_sum(db, s.id) + signed < 0:
                raise WheelError("Rückbuchung größer als gebuchte Tonmenge")
            booking = ClayBooking(session_id=s.id, kind=kind, grams=round(signed, 1))
            db.add(booking)
            db.commit()
            db.refresh(booking)
    await broadcast_status()
    return booking
