import logging
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select

from . import config
from .clock import get_now
from .db import Broadcast, MatchEvent, SessionLocal, wait_for_tables
from .stats import compute

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

CACHE_HEADERS = {"Cache-Control": f"public, max-age={int(config.CACHE_TTL_S)}"}
CACHE_MAX_ENTRIES = 500
INT32_MAX = 2**31 - 1

# Spec C1: cache the DB data of a broadcast (not the response) per broadcast id, LRU-bounded.
# broadcast_id -> (expires_monotonic, (broadcast, match, events))
_cache: OrderedDict[int, tuple[float, tuple]] = OrderedDict()
_cache_lock = threading.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    wait_for_tables()
    yield


app = FastAPI(title="90+ live-stats", lifespan=lifespan, docs_url="/stats/docs",
              openapi_url="/stats/openapi.json", redoc_url=None)


@app.get("/stats/healthz")
def healthz():
    return {"status": "ok"}


def _snapshot(obj, fields: tuple[str, ...]) -> SimpleNamespace:
    return SimpleNamespace(**{f: getattr(obj, f) for f in fields})


def _load(broadcast_id: int) -> tuple:
    """Plain copies of the broadcast, its match and its events (ordered by video_t)."""
    with SessionLocal() as db:
        b = db.get(Broadcast, broadcast_id)
        if b is None:
            raise HTTPException(404, "not_found")
        events = db.scalars(select(MatchEvent).where(MatchEvent.match_id == b.match_id)
                            .order_by(MatchEvent.video_t, MatchEvent.id)).all()
        return (
            _snapshot(b, ("id", "starts_at", "ends_at", "interrupted_at")),
            _snapshot(b.match, ("id", "title", "home_team", "away_team", "home_color", "away_color")),
            [_snapshot(e, ("video_t", "minute", "type", "team", "player", "detail", "text")) for e in events],
        )


def _get_data(broadcast_id: int) -> tuple:
    if config.CACHE_TTL_S <= 0:
        return _load(broadcast_id)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(broadcast_id)
        if hit and hit[0] > now:
            _cache.move_to_end(broadcast_id)
            return hit[1]
    data = _load(broadcast_id)
    with _cache_lock:
        _cache[broadcast_id] = (now + config.CACHE_TTL_S, data)
        _cache.move_to_end(broadcast_id)
        while len(_cache) > CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)
    return data


@app.get("/stats/broadcasts/{broadcast_id}")
def broadcast_stats(broadcast_id: int, now: datetime = Depends(get_now)):
    if not -INT32_MAX - 1 <= broadcast_id <= INT32_MAX:  # can't exist; avoid a DB error (spec C5)
        raise HTTPException(404, "not_found")
    broadcast, match, events = _get_data(broadcast_id)
    # The response is always computed for the effective now, so X-Test-Now stays exact.
    return JSONResponse(compute(broadcast, match, events, now), headers=CACHE_HEADERS)
