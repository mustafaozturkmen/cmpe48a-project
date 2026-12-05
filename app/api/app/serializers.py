import math
from datetime import datetime, timedelta
from fractions import Fraction

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .clock import iso
from .models import Broadcast, Match, MatchEvent, Ticket, User

MATCH_V2_FIELDS = ("home_short", "away_short", "venue", "attendance", "referee", "weather",
                   "home_form", "away_form", "head_to_head", "tagline", "lineups")


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "display_name": u.display_name}


def match_out(m: Match) -> dict:
    out = {
        "id": m.id, "slug": m.slug, "title": m.title,
        "home_team": m.home_team, "away_team": m.away_team,
        "home_color": m.home_color, "away_color": m.away_color,
        "competition": m.competition, "duration_s": m.duration_s, "price_cents": m.price_cents,
    }
    out.update({f: getattr(m, f) for f in MATCH_V2_FIELDS})
    return out


def _elapsed_s(b: Broadcast, now: datetime) -> float:
    duration = (b.ends_at - b.starts_at).total_seconds()
    return min(max((now - b.starts_at).total_seconds(), 0.0), duration)


def current_price_cents(b: Broadcast, now: datetime) -> int | None:
    """Spec 15.2: full price before kickoff, drops linearly to 50 % over the first half, null once over."""
    status = b.status(now)
    if status == "scheduled":
        return b.price_cents
    if status != "live":
        return None
    us = timedelta(microseconds=1)
    factor = max(Fraction(1, 2), 1 - Fraction((now - b.starts_at) // us, (b.ends_at - b.starts_at) // us))
    return math.floor(b.price_cents * factor)


def broadcast_extras(db: Session, broadcasts: list[Broadcast], now: datetime) -> dict[int, dict]:
    """tickets_sold for every broadcast and the `live` block (minute + score) for live ones (spec 15.3)."""
    ids = [b.id for b in broadcasts]
    if not ids:
        return {}
    sold = dict(db.execute(select(Ticket.broadcast_id, func.count()).where(Ticket.broadcast_id.in_(ids))
                           .group_by(Ticket.broadcast_id)).all())
    live = [b for b in broadcasts if b.status(now) == "live"]
    goals: dict[int, list] = {}
    if live:
        rows = db.execute(select(MatchEvent.match_id, MatchEvent.video_t, MatchEvent.team)
                          .where(MatchEvent.match_id.in_({b.match_id for b in live}), MatchEvent.type == "goal"))
        for mid, t, team in rows:
            goals.setdefault(mid, []).append((t, team))
    out = {}
    for b in broadcasts:
        block = None
        if b.status(now) == "live":
            elapsed = _elapsed_s(b, now)
            duration = (b.ends_at - b.starts_at).total_seconds()
            minute = min(max(math.floor(elapsed * 90 / duration), 0), 90) if duration > 0 else 0
            score = {"home": 0, "away": 0}
            for t, team in goals.get(b.match_id, []):
                if t <= elapsed and team in score:
                    score[team] += 1
            block = {"minute": minute, "score": score}
        out[b.id] = {"tickets_sold": sold.get(b.id, 0), "live": block}
    return out


def broadcast_out(b: Broadcast, now: datetime, has_ticket: bool = False, extras: dict | None = None) -> dict:
    extras = extras or {}
    return {
        "id": b.id, "match": match_out(b.match), "price_cents": b.price_cents,
        "starts_at": iso(b.starts_at), "ends_at": iso(b.ends_at),
        "status": b.status(now), "has_ticket": has_ticket,
        "current_price_cents": current_price_cents(b, now),
        "tickets_sold": extras.get("tickets_sold", 0),
        "live": extras.get("live"),
    }


def broadcasts_out(db: Session, broadcasts: list[Broadcast], now: datetime, owned=frozenset()) -> list[dict]:
    extras = broadcast_extras(db, broadcasts, now)
    return [broadcast_out(b, now, b.id in owned, extras.get(b.id)) for b in broadcasts]


def ticket_out(t: Ticket) -> dict:
    return {"id": t.id, "broadcast_id": t.broadcast_id, "price_cents": t.price_cents, "created_at": iso(t.created_at),
            "refunded_at": iso(t.refunded_at), "refund_cents": t.refund_cents}
