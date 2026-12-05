"""The single source of "now" for live-stats (spec section 3)."""
from datetime import datetime, timezone

from fastapi import HTTPException, Request

from . import config


def get_now(request: Request) -> datetime:
    header = request.headers.get("x-test-now")
    if config.TEST_MODE and header:
        try:
            dt = datetime.fromisoformat(header)
            now = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        except (ValueError, OverflowError):
            raise HTTPException(422, "invalid X-Test-Now")
        if not 2000 <= now.year <= 2100:  # spec C15
            raise HTTPException(422, "X-Test-Now must be within years 2000-2100")
        return now
    return datetime.now(timezone.utc)
