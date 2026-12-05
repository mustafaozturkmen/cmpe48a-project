import base64
import hashlib
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import config
from ..clock import get_now
from ..db import get_db
from ..models import Broadcast, Ticket, User
from ..schemas import PurchaseIn
from ..security import check_id, current_user
from ..serializers import broadcasts_out, current_price_cents, ticket_out

router = APIRouter(prefix="/api")

WATCH_EARLY = timedelta(seconds=30)


@router.post("/broadcasts/{broadcast_id}/purchase", status_code=201)
def purchase(broadcast_id: int, body: PurchaseIn, user: User = Depends(current_user),
             db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    # Row lock: a concurrent /interrupted waits for this purchase (and then refunds it) or vice versa.
    b = db.scalar(select(Broadcast).where(Broadcast.id == check_id(broadcast_id)).with_for_update(of=Broadcast))
    if b is None:
        raise HTTPException(404, "not_found")
    if b.status(now) == "interrupted":
        raise HTTPException(410, "broadcast_interrupted")
    if b.status(now) == "finished":
        raise HTTPException(410, "broadcast_finished")
    ticket = Ticket(user_id=user.id, broadcast_id=b.id, price_cents=current_price_cents(b, now), created_at=now)
    db.add(ticket)
    try:
        db.commit()  # unique(user_id, broadcast_id) makes this safe under concurrency
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "already_owned")
    return ticket_out(ticket)


@router.get("/me/tickets")
def my_tickets(user: User = Depends(current_user), db: Session = Depends(get_db),
               now: datetime = Depends(get_now)):
    rows = db.execute(
        select(Ticket, Broadcast).join(Broadcast, Ticket.broadcast_id == Broadcast.id)
        .where(Ticket.user_id == user.id).order_by(Ticket.created_at.desc(), Ticket.id.desc()))
    rows = rows.all()
    outs = broadcasts_out(db, [b for _, b in rows], now, {b.id for _, b in rows})
    return [{"ticket": ticket_out(t), "broadcast": bo} for (t, _), bo in zip(rows, outs)]


def sign_watch_url(broadcast_id: int, expires: int) -> str:
    raw = f"{expires}/live/{broadcast_id}/ {config.WATCH_TOKEN_SECRET}".encode()
    token = base64.urlsafe_b64encode(hashlib.md5(raw).digest()).decode().rstrip("=")
    return f"/live/{broadcast_id}/index.m3u8?md5={token}&expires={expires}"


@router.post("/watch/{broadcast_id}/token")
def watch_token(broadcast_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                now: datetime = Depends(get_now)):
    # Order of checks (spec C8): 404 -> 410 -> 403 -> 409
    b = db.get(Broadcast, check_id(broadcast_id))
    if b is None:
        raise HTTPException(404, "not_found")
    if b.status(now) == "interrupted":
        raise HTTPException(410, "broadcast_interrupted")
    if b.status(now) == "finished":
        raise HTTPException(410, "broadcast_finished")
    has_ticket = db.scalar(
        select(Ticket.id).where(Ticket.user_id == user.id, Ticket.broadcast_id == b.id)) is not None
    if not has_ticket:
        raise HTTPException(403, "no_ticket")
    if now < b.starts_at - WATCH_EARLY:
        raise HTTPException(409, "not_started")
    expires = int(b.ends_at.timestamp()) + config.TOKEN_GRACE_S
    return {"url": sign_watch_url(b.id, expires), "expires": expires}
