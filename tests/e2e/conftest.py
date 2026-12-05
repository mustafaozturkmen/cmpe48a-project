"""Fixtures for the 90+ end-to-end suite: black-box over the RUNNING local stack (scripts/up-local.sh),
through the gateway on :8080 exactly like a browser would. Does not reset the DB; every test uses fresh users."""
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parents[2]
BASE = os.environ.get("E2E_BASE_URL", "http://localhost:8080")
SCHEDULER = os.environ.get("E2E_SCHEDULER_URL", "http://localhost:8091")
CARD = "4242 4242 4242 4242"


def _internal_secret() -> str:
    if os.environ.get("INTERNAL_SECRET"):
        return os.environ["INTERNAL_SECRET"]
    for line in (REPO / "local" / ".env").read_text().splitlines():
        if line.startswith("INTERNAL_SECRET="):
            return line.split("=", 1)[1]
    raise RuntimeError("INTERNAL_SECRET not found (run scripts/up-local.sh first)")


def parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def now() -> datetime:
    return datetime.now(timezone.utc)


def wait_until(fn, timeout: float, step: float = 1.0, what: str = "condition"):
    deadline = time.monotonic() + timeout
    while True:
        val = fn()
        if val:
            return val
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout}s waiting for {what}")
        time.sleep(step)


@pytest.fixture(scope="session")
def gw():
    with httpx.Client(base_url=BASE, timeout=30) as c:
        r = c.get("/api/healthz")
        if r.status_code != 200:
            pytest.exit(f"local stack not reachable at {BASE} (run scripts/up-local.sh)", returncode=3)
        yield c


@pytest.fixture(scope="session")
def internal():
    return {"X-Internal-Secret": _internal_secret()}


@pytest.fixture()
def user(gw):
    """A fresh registered + logged-in user: returns auth headers."""
    email = f"e2e-{uuid.uuid4().hex[:10]}@example.com"
    r = gw.post("/api/auth/register", json={"email": email, "password": "password123", "display_name": "E2E"})
    assert r.status_code == 201, r.text
    r = gw.post("/api/auth/login", json={"email": email, "password": "password123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def ffmpeg():
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed on the host")
    return shutil.which("ffmpeg")


def signed_playlist(gw, url: str, timeout: float = 40) -> str:
    """Poll the signed playlist until the origin has produced segments."""
    def ready():
        r = gw.get(url)
        return r.text if r.status_code == 200 and "#EXTINF" in r.text else None
    return wait_until(ready, timeout, what=f"segments at {url}")
