"""Read-only access to the api's tables (the api owns the schema)."""
import logging
import time
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, inspect
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from . import config

log = logging.getLogger("live-stats.db")

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_timeout=10)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    home_team: Mapped[str] = mapped_column(Text)
    away_team: Mapped[str] = mapped_column(Text)
    home_color: Mapped[str] = mapped_column(String(7))
    away_color: Mapped[str] = mapped_column(String(7))
    duration_s: Mapped[int] = mapped_column(Integer)


class MatchEvent(Base):
    __tablename__ = "match_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"))
    video_t: Mapped[float] = mapped_column(Float)
    minute: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(32))
    team: Mapped[str | None] = mapped_column(String(8))
    player: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    text: Mapped[str | None] = mapped_column(Text)


class Broadcast(Base):
    __tablename__ = "broadcasts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    interrupted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    match: Mapped[Match] = relationship(lazy="joined", innerjoin=True)


def wait_for_tables(timeout_s: float = 120) -> None:
    """The api creates the schema; wait for it (and for Postgres) before serving."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if all(inspect(engine).has_table(t) for t in ("matches", "match_events", "broadcasts")):
                return
            log.warning("tables not created yet, waiting")
        except Exception as exc:  # noqa: BLE001
            log.warning("database not ready (%s), waiting", exc.__class__.__name__)
        time.sleep(2)
    log.error("tables still missing after %ss, starting anyway", timeout_s)
