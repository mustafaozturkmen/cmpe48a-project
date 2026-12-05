from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import get_now, iso
from ..db import get_db
from ..models import Broadcast, Match, Ticket, User
from ..security import check_id, optional_user
from ..serializers import broadcasts_out, match_out

router = APIRouter(prefix="/api")

UPCOMING_WINDOW = timedelta(minutes=20)
MIN_UPCOMING = 3


@router.get("/matches")
def list_matches(db: Session = Depends(get_db)):
    rows = db.scalars(select(Match).where(Match.status == "ready").order_by(Match.id))
    return [match_out(m) for m in rows]


@router.get("/matches/{match_id}")
def get_match(match_id: int, db: Session = Depends(get_db)):
    m = db.get(Match, check_id(match_id))
    if m is None or m.status != "ready":
        raise HTTPException(404, "not_found")
    return match_out(m)


@router.get("/schedule")
def schedule(db: Session = Depends(get_db), now: datetime = Depends(get_now),
             user: User | None = Depends(optional_user)):
    order = (Broadcast.starts_at, Broadcast.id)
    active = Broadcast.interrupted_at.is_(None)  # interrupted broadcasts are listed nowhere (spec 15.1)
    live = list(db.scalars(
        select(Broadcast).where(active, Broadcast.starts_at <= now, Broadcast.ends_at > now).order_by(*order)))
    upcoming = list(db.scalars(
        select(Broadcast).where(active, Broadcast.starts_at > now, Broadcast.starts_at <= now + UPCOMING_WINDOW)
        .order_by(*order)))
    if len(upcoming) < MIN_UPCOMING:
        upcoming += db.scalars(
            select(Broadcast).where(active, Broadcast.starts_at > now + UPCOMING_WINDOW)
            .order_by(*order).limit(MIN_UPCOMING - len(upcoming)))

    owned: set[int] = set()
    ids = [b.id for b in live + upcoming]
    if user is not None and ids:
        owned = set(db.scalars(
            select(Ticket.broadcast_id).where(Ticket.user_id == user.id, Ticket.broadcast_id.in_(ids))))
    return {
        "now": iso(now),
        "live": broadcasts_out(db, live, now, owned),
        "upcoming": broadcasts_out(db, upcoming, now, owned),
    }
