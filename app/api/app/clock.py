"""The single source of "now" for the api (spec section 3)."""
from datetime import datetime, timezone

from fastapi import HTTPException, Request

from . import config


def parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def get_now(request: Request) -> datetime:
    """FastAPI dependency: real UTC now, or X-Test-Now in test mode."""
    header = request.headers.get("x-test-now")
    if config.TEST_MODE and header:
        try:
            now = parse_dt(header).astimezone(timezone.utc)
        except (ValueError, OverflowError):
            raise HTTPException(422, "invalid X-Test-Now")
        if not 2000 <= now.year <= 2100:  # spec C15
            raise HTTPException(422, "X-Test-Now must be within years 2000-2100")
        return now
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None
