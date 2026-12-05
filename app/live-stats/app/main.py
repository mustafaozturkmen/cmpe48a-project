import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select

from . import config
from .clock import get_now
from .db import Broadcast, MatchEvent, SessionLocal, wait_for_tables
from .stats import compute

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

CACHE_HEADERS = {"Cache-Control": f"public, max-age={int(config.CACHE_TTL_S)}"}
_cache: dict[tuple[int, int], tuple[float, dict]] = {}  # (broadcast_id, now second) -> (expires_monotonic, payload)
INT32_MAX = 2**31 - 1


@asynccontextmanager
async def lifespan(app: FastAPI):
    wait_for_tables()
    yield


app = FastAPI(title="90+ live-stats", lifespan=lifespan, docs_url="/stats/docs",
              openapi_url="/stats/openapi.json", redoc_url=None)


@app.get("/stats/healthz")
def healthz():
    return {"status": "ok"}


def _load(broadcast_id: int, now: datetime) -> dict:
    if not -INT32_MAX - 1 <= broadcast_id <= INT32_MAX:  # can't exist; avoid a DB error (spec C5)
        raise HTTPException(404, "not_found")
    with SessionLocal() as db:
        b = db.get(Broadcast, broadcast_id)
        if b is None:
            raise HTTPException(404, "not_found")
        events = db.scalars(select(MatchEvent).where(MatchEvent.match_id == b.match_id)
                            .order_by(MatchEvent.video_t, MatchEvent.id)).all()
        return compute(b, b.match, events, now)


@app.get("/stats/broadcasts/{broadcast_id}")
def broadcast_stats(broadcast_id: int, now: datetime = Depends(get_now)):
    # Key includes the effective now (to the second) so X-Test-Now requests never share entries (spec C1).
    key = (broadcast_id, int(now.timestamp()))
    if config.CACHE_TTL_S > 0:
        hit = _cache.get(key)
        if hit and hit[0] > time.monotonic():
            return JSONResponse(hit[1], headers=CACHE_HEADERS)
    payload = _load(broadcast_id, now)
    if config.CACHE_TTL_S > 0:
        if len(_cache) > 1000:
            _cache.clear()
        _cache[key] = (time.monotonic() + config.CACHE_TTL_S, payload)
    return JSONResponse(payload, headers=CACHE_HEADERS)
