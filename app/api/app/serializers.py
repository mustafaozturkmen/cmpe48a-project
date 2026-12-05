from datetime import datetime

from .clock import iso
from .models import Broadcast, Match, Ticket, User


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "display_name": u.display_name}


def match_out(m: Match) -> dict:
    return {
        "id": m.id, "slug": m.slug, "title": m.title,
        "home_team": m.home_team, "away_team": m.away_team,
        "home_color": m.home_color, "away_color": m.away_color,
        "competition": m.competition, "duration_s": m.duration_s, "price_cents": m.price_cents,
    }


def broadcast_out(b: Broadcast, now: datetime, has_ticket: bool = False) -> dict:
    return {
        "id": b.id, "match": match_out(b.match), "price_cents": b.price_cents,
        "starts_at": iso(b.starts_at), "ends_at": iso(b.ends_at),
        "status": b.status(now), "has_ticket": has_ticket,
    }


def ticket_out(t: Ticket) -> dict:
    return {"id": t.id, "broadcast_id": t.broadcast_id, "price_cents": t.price_cents, "created_at": iso(t.created_at)}
