"""Database engine and session helpers."""

from collections.abc import Iterator
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine, select

from .config import get_settings
from .models import Wheel

_settings = get_settings()

if _settings.database_url.startswith("sqlite:///"):
    Path(_settings.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    _settings.database_url,
    connect_args={"check_same_thread": False} if _settings.database_url.startswith("sqlite") else {},
)


def init_db() -> None:
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        existing = {w.id for w in session.exec(select(Wheel))}
        for i in range(1, _settings.wheel_count + 1):
            if i not in existing:
                session.add(Wheel(id=i, name=f"Scheibe {i}"))
        session.commit()


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
