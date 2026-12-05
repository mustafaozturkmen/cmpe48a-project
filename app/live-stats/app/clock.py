"""The single source of "now" for live-stats (spec section 3)."""
from datetime import datetime, timezone

from fastapi import HTTPException, Request

from . import config


def get_now(request: Request) -> datetime:
    header = request.headers.get("x-test-now")
    if config.TEST_MODE and header:
        try:
            dt = datetime.fromisoformat(header)
        except ValueError:
            raise HTTPException(422, "invalid X-Test-Now")
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    return datetime.now(timezone.utc)
