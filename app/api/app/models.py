from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


TS = DateTime(timezone=True)
JSONB_T = JSON().with_variant(JSONB(), "postgresql")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TS, default=_utcnow, nullable=False)


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    home_team: Mapped[str] = mapped_column(Text, nullable=False)
    away_team: Mapped[str] = mapped_column(Text, nullable=False)
    home_color: Mapped[str] = mapped_column(String(7), nullable=False)
    away_color: Mapped[str] = mapped_column(String(7), nullable=False)
    competition: Mapped[str] = mapped_column(Text, nullable=False)
    duration_s: Mapped[int] = mapped_column(Integer, nullable=False)
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    # v2 (spec 15.3): optional match details, null when absent from meta.json
    home_short: Mapped[str | None] = mapped_column(String(3), nullable=True)
    away_short: Mapped[str | None] = mapped_column(String(3), nullable=True)
    venue: Mapped[str | None] = mapped_column(Text, nullable=True)
    attendance: Mapped[int | None] = mapped_column(Integer, nullable=True)
    referee: Mapped[str | None] = mapped_column(Text, nullable=True)
    weather: Mapped[dict | None] = mapped_column(JSONB_T, nullable=True)
    home_form: Mapped[str | None] = mapped_column(String(5), nullable=True)
    away_form: Mapped[str | None] = mapped_column(String(5), nullable=True)
    head_to_head: Mapped[dict | None] = mapped_column(JSONB_T, nullable=True)
    tagline: Mapped[str | None] = mapped_column(Text, nullable=True)
    lineups: Mapped[dict | None] = mapped_column(JSONB_T, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=_utcnow, nullable=False)


class MatchEvent(Base):
    __tablename__ = "match_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True, nullable=False)
    video_t: Mapped[float] = mapped_column(Float, nullable=False)
    minute: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    team: Mapped[str | None] = mapped_column(String(8), nullable=True)
    player: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[dict] = mapped_column(JSONB_T, default=dict, nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)


class Broadcast(Base):
    __tablename__ = "broadcasts"
    __table_args__ = (Index("ix_broadcasts_times", "starts_at", "ends_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    starts_at: Mapped[datetime] = mapped_column(TS, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(TS, nullable=False)
    created_by: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    interrupted_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=_utcnow, nullable=False)

    match: Mapped[Match] = relationship(lazy="joined", innerjoin=True)

    @property
    def effective_end(self) -> datetime:
        """Where the broadcast really ends: interrupted_at if it was interrupted (spec 15.1)."""
        return self.interrupted_at if self.interrupted_at is not None else self.ends_at

    def status(self, now: datetime) -> str:
        if self.interrupted_at is not None:
            return "interrupted"
        if now < self.starts_at:
            return "scheduled"
        if now < self.ends_at:
            return "live"
        return "finished"


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (UniqueConstraint("user_id", "broadcast_id", name="uq_ticket_user_broadcast"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    broadcast_id: Mapped[int] = mapped_column(ForeignKey("broadcasts.id"), index=True, nullable=False)
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TS, default=_utcnow, nullable=False)
    refunded_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    refund_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
