import random
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from .. import config
from ..clock import get_now, iso
from ..db import get_db
from ..models import Broadcast, Match, MatchEvent, Ticket
from ..schemas import ExtendIn, MatchReadyIn
from ..security import check_id, fits_int32, require_internal
from ..serializers import broadcasts_out

router = APIRouter(prefix="/api/internal")

MAX_CONCURRENT = 3
IN_PAST_SLACK = timedelta(seconds=60)
STATE_LOOKBACK = timedelta(hours=1)
ORIGIN_LOOKAHEAD = timedelta(minutes=10)
SCHEDULE_LOCK = 90001  # pg advisory lock id guarding broadcast creation
# Effective end for scheduling: an interrupted broadcast ends at interrupted_at (spec 15.1).
EFFECTIVE_END = func.coalesce(Broadcast.interrupted_at, Broadcast.ends_at)


def _lock_schedule(db: Session) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SCHEDULE_LOCK})


# ---------- test hook ----------

def _test_mode_only() -> None:
    if not config.TEST_MODE:
        raise HTTPException(404, "Not Found")


# The test-mode check runs before the secret check, so outside test mode this is a plain 404.
@router.post("/test/reset", dependencies=[Depends(_test_mode_only), Depends(require_internal)])
def test_reset(db: Session = Depends(get_db)):
    db.execute(text("TRUNCATE tickets, broadcasts, match_events, matches, users RESTART IDENTITY CASCADE"))
    db.commit()
    return {"status": "ok"}


# ---------- everything below needs X-Internal-Secret ----------

@router.post("/match-ready", dependencies=[Depends(require_internal)])
def match_ready(body: MatchReadyIn, db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    meta = body.meta
    # Serialise uploads of the same slug, so concurrent calls for a NEW slug don't race on INSERT (spec C16).
    db.execute(text("SELECT pg_advisory_xact_lock(90002, hashtext(:slug))"), {"slug": meta.slug})
    match = db.scalar(select(Match).where(Match.slug == meta.slug).with_for_update())
    if match is None:
        match = Match(slug=meta.slug, created_at=now)
        db.add(match)
    for field, value in meta.model_dump().items():
        setattr(match, field, value)
    match.status = "ready"
    db.flush()
    db.execute(delete(MatchEvent).where(MatchEvent.match_id == match.id))
    db.add_all(MatchEvent(match_id=match.id, **ev.model_dump()) for ev in body.events)
    db.commit()
    return {"match_id": match.id, "events": len(body.events)}


@router.get("/schedule/state", dependencies=[Depends(require_internal)])
def schedule_state(db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    matches = db.scalars(select(Match).where(Match.status == "ready").order_by(Match.id))
    broadcasts = db.scalars(
        select(Broadcast).where(EFFECTIVE_END > now - STATE_LOOKBACK).order_by(Broadcast.starts_at, Broadcast.id))
    return {
        "now": iso(now),
        "matches": [{"id": m.id, "slug": m.slug, "duration_s": m.duration_s} for m in matches],
        "broadcasts": [{"id": b.id, "match_id": b.match_id, "starts_at": iso(b.starts_at),
                        "ends_at": iso(b.effective_end), "created_by": b.created_by} for b in broadcasts],
    }


def _max_overlap(db: Session, start: datetime, end: datetime) -> int:
    """Most existing broadcasts live at the same instant within [start, end)."""
    rows = db.execute(select(Broadcast.starts_at, EFFECTIVE_END)
                      .where(Broadcast.starts_at < end, EFFECTIVE_END > start)).all()
    instants = [start] + [s for s, _ in rows if s > start]
    return max((sum(1 for s, e in rows if s <= t < e) for t in instants), default=0)


@router.post("/schedule/extend", dependencies=[Depends(require_internal)])
def schedule_extend(body: ExtendIn, db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    _lock_schedule(db)
    created, rejected = [], []
    for index, item in enumerate(body.broadcasts):
        starts_at = item.starts_at if item.starts_at.tzinfo else item.starts_at.replace(tzinfo=timezone.utc)
        match = db.get(Match, item.match_id) if fits_int32(item.match_id) else None
        if match is None or match.status != "ready":
            rejected.append({"index": index, "reason": "unknown_match"})
            continue
        if starts_at < now - IN_PAST_SLACK:
            rejected.append({"index": index, "reason": "in_past"})
            continue
        ends_at = starts_at + timedelta(seconds=match.duration_s)
        if _max_overlap(db, starts_at, ends_at) + 1 > MAX_CONCURRENT:
            rejected.append({"index": index, "reason": "over_capacity"})
            continue
        b = Broadcast(match_id=match.id, price_cents=match.price_cents, starts_at=starts_at, ends_at=ends_at,
                      created_by="scheduler", created_at=now)
        db.add(b)
        db.flush()  # later items see this one
        created.append({"id": b.id, "match_id": b.match_id, "starts_at": iso(b.starts_at), "ends_at": iso(b.ends_at)})
    db.commit()
    return {"created": created, "rejected": rejected}


@router.get("/broadcasts/upcoming", dependencies=[Depends(require_internal)])
def broadcasts_upcoming(db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    rows = db.scalars(
        select(Broadcast).where(Broadcast.ends_at > now, Broadcast.interrupted_at.is_(None),
                                Broadcast.starts_at <= now + ORIGIN_LOOKAHEAD)
        .order_by(Broadcast.starts_at, Broadcast.id))
    return [{"id": b.id, "match_id": b.match_id, "slug": b.match.slug, "starts_at": iso(b.starts_at),
             "ends_at": iso(b.ends_at), "duration_s": b.match.duration_s} for b in rows]


def _mark(db: Session, broadcast_id: int, field: str, now: datetime) -> dict:
    b = db.get(Broadcast, check_id(broadcast_id))
    if b is None:
        raise HTTPException(404, "not_found")
    column = getattr(Broadcast, field)
    # Atomic "first report wins": only set it while it is still NULL.
    db.execute(update(Broadcast).where(Broadcast.id == b.id, column.is_(None)).values({field: now}))
    db.commit()
    db.refresh(b)
    return {"id": b.id, field: iso(getattr(b, field))}


@router.post("/broadcasts/{broadcast_id}/started", dependencies=[Depends(require_internal)])
def broadcast_started(broadcast_id: int, db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    return _mark(db, broadcast_id, "started_at", now)


@router.post("/broadcasts/{broadcast_id}/finished", dependencies=[Depends(require_internal)])
def broadcast_finished(broadcast_id: int, db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    return _mark(db, broadcast_id, "finished_at", now)


@router.post("/broadcasts/{broadcast_id}/interrupted", dependencies=[Depends(require_internal)])
def broadcast_interrupted(broadcast_id: int, db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    """Spec 15.1: mark interrupted (first report wins) and refund every ticket of the broadcast."""
    b = db.scalar(select(Broadcast).where(Broadcast.id == check_id(broadcast_id)).with_for_update(of=Broadcast))
    if b is None:
        raise HTTPException(404, "not_found")
    if b.interrupted_at is None:
        if now >= b.ends_at:
            raise HTTPException(409, "broadcast_finished")
        b.interrupted_at = now
        db.execute(update(Ticket).where(Ticket.broadcast_id == b.id, Ticket.refunded_at.is_(None))
                   .values(refunded_at=now, refund_cents=Ticket.price_cents))
        db.commit()
    return {"id": b.id, "interrupted_at": iso(b.interrupted_at)}


@router.post("/broadcasts/start-now", status_code=201, dependencies=[Depends(require_internal)])
def start_now(db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    _lock_schedule(db)
    matches = list(db.scalars(select(Match).where(Match.status == "ready").order_by(Match.id)))
    if not matches:
        raise HTTPException(409, "no_ready_matches")
    recent = set(db.scalars(select(Broadcast.match_id).order_by(Broadcast.starts_at.desc(), Broadcast.id.desc())
                            .limit(2)))
    preferred = [m for m in matches if m.id not in recent]
    others = [m for m in matches if m.id in recent]
    random.shuffle(preferred)
    random.shuffle(others)
    picks = (preferred + others)[:2]

    created = []
    for m in picks:
        b = Broadcast(match=m, price_cents=m.price_cents, starts_at=now,
                      ends_at=now + timedelta(seconds=m.duration_s), created_by="start-now", created_at=now)
        db.add(b)
        created.append(b)
    db.commit()
    return {"created": broadcasts_out(db, created, now)}
