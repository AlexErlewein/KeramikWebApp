"""Database models."""

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import Index, text
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    # SQLModel stores/loads timezone-aware datetimes as UTC.
    return datetime.now(UTC)


class Wheel(SQLModel, table=True):
    """A pottery wheel (Töpferscheibe)."""

    id: int = Field(primary_key=True)
    name: str


class WheelSession(SQLModel, table=True):
    """A user occupying a wheel. ``ended_at is None`` means the wheel is in use."""

    __table_args__ = (
        # Guarantees at most one open session per wheel at database level.
        Index(
            "ux_open_session_per_wheel",
            "wheel_id",
            unique=True,
            sqlite_where=text("ended_at IS NULL"),
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    wheel_id: int = Field(foreign_key="wheel.id", index=True)
    rfid: str = Field(index=True)
    started_at: datetime = Field(default_factory=utcnow)
    ended_at: datetime | None = None
    # Set once the session was reported to the external web app.
    synced_at: datetime | None = None

    @property
    def duration_seconds(self) -> int | None:
        if self.ended_at is None:
            return None
        return int((self.ended_at - self.started_at).total_seconds())


class ClayBookingKind(StrEnum):
    INITIAL = "initial"  # clay taken before throwing -> charged
    RETURN = "return"  # leftover clay brought back -> credited (negative)


class ClayBooking(SQLModel, table=True):
    """Weighed clay linked to a wheel session."""

    id: int | None = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="wheelsession.id", index=True)
    kind: ClayBookingKind
    # Signed amount: positive for INITIAL, negative for RETURN.
    grams: float
    created_at: datetime = Field(default_factory=utcnow)
    synced_at: datetime | None = None


class ClayPurchase(SQLModel, table=True):
    """Clay weighed on the scale and paid via the card holder's GroundControl Laufzettel.

    Independent of wheel sessions. ``synced_at`` is set once GroundControl accepted it;
    ``error`` is set when it was rejected for good (e.g. unknown card) and won't be retried.
    """

    id: int | None = Field(default=None, primary_key=True)
    # Idempotency key sent to GroundControl as external_ref (unique across DB resets).
    ref: str = Field(default_factory=lambda: f"keramik-clay-{uuid4().hex}", unique=True)
    rfid: str = Field(index=True)
    grams: float
    created_at: datetime = Field(default_factory=utcnow)
    synced_at: datetime | None = None
    error: str | None = None
    laufzettel_id: int | None = None
    owner_name: str | None = None
    price: float | None = None
