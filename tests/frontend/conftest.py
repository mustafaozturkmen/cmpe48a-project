"""Fixtures for the 90+ browser tests: headless Chrome (Playwright) against the RUNNING local stack
(scripts/up-local.sh), through the gateway on :8080. Does not reset the DB; every test uses fresh users and
fresh broadcasts from the internal start-now endpoint."""
import os
import re
import time
import uuid
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
BASE = os.environ.get("E2E_BASE_URL", "http://localhost:8080")
CARD = "4242 4242 4242 4242"
TOKEN_KEY = "ninetyplus.jwt"  # app/frontend/src/api.ts
SHOTS = os.environ.get("FRONTEND_SHOTS")  # optional dir for failure screenshots


def _internal_secret() -> str:
    if os.environ.get("INTERNAL_SECRET"):
        return os.environ["INTERNAL_SECRET"]
    for line in (REPO / "local" / ".env").read_text().splitlines():
        if line.startswith("INTERNAL_SECRET="):
            return line.split("=", 1)[1]
    raise RuntimeError("INTERNAL_SECRET not found (run scripts/up-local.sh first)")


@pytest.fixture(scope="session")
def gw():
    with httpx.Client(base_url=BASE, timeout=30) as c:
        if c.get("/api/healthz").status_code != 200:
            pytest.exit(f"local stack not reachable at {BASE} (run scripts/up-local.sh)", returncode=3)
        yield c


@pytest.fixture(scope="session")
def internal():
    return {"X-Internal-Secret": _internal_secret()}


@pytest.fixture()
def start_now(gw, internal):
    """Create 2 live broadcasts right now; returns the longer one (Broadcast dict)."""
    def make() -> dict:
        r = gw.post("/api/internal/broadcasts/start-now", headers=internal)
        assert r.status_code == 201, r.text
        return max(r.json()["created"], key=lambda b: b["match"]["duration_s"])
    return make


@pytest.fixture()
def api_user(gw):
    """A fresh user registered + logged in over the API: {email, token, headers}."""
    email = f"fe-{uuid.uuid4().hex[:10]}@example.com"
    r = gw.post("/api/auth/register", json={"email": email, "password": "password123", "display_name": "FE"})
    assert r.status_code == 201, r.text
    tok = gw.post("/api/auth/login", json={"email": email, "password": "password123"}).json()["access_token"]
    return {"email": email, "token": tok, "headers": {"Authorization": f"Bearer {tok}"}}


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        # system Chrome (no browser download); FRONTEND_BROWSER=chromium uses Playwright's bundled one
        chan = os.environ.get("FRONTEND_BROWSER", "chrome")
        b = p.chromium.launch(channel=None if chan == "chromium" else chan, headless=True)
        yield b
        b.close()


class Tab:
    """A page plus what it saw: console errors and responses of interest."""

    def __init__(self, page):
        self.page = page
        self.errors: list[str] = []
        self.responses: list[tuple[int, str]] = []
        page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.on("response", lambda r: self.responses.append((r.status, r.url))
                if any(s in r.url for s in ("/api/", "/live/", "/stats/")) else None)

    def bad(self, allow=()):
        """4xx/5xx responses, minus expected ones (regexes matched against 'STATUS URL')."""
        return [(s, u) for s, u in self.responses if s >= 400 and not any(re.search(a, f"{s} {u}") for a in allow)]

    def video_time(self) -> float:
        return self.page.evaluate("() => { const v = document.querySelector('video'); return v ? v.currentTime : -1 }")

    def wait_playing(self, timeout: float = 45, advance: float = 2.0) -> float:
        """Wait until the <video> exists and its currentTime has advanced by `advance` seconds."""
        deadline = time.monotonic() + timeout
        first = None
        while time.monotonic() < deadline:
            t = self.video_time()
            if t > 0 and first is None:
                first = t
            if first is not None and t >= first + advance:
                return t
            self.page.wait_for_timeout(500)
        raise AssertionError(f"video did not play within {timeout}s (currentTime={self.video_time()})")

    def pay(self):
        dlg = self.page.get_by_role("dialog")
        dlg.locator("input[name=card_number]").fill(CARD)
        dlg.locator("input[name=cc-name]").fill("FE Tester")
        label = dlg.locator("button[type=submit]").inner_text()
        dlg.locator("button[type=submit]").click()
        return label


@pytest.fixture()
def tab(browser, request):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, base_url=BASE)
    t = Tab(ctx.new_page())
    yield t
    rep = getattr(request.node, "rep_call", None)
    if SHOTS and rep is not None and rep.failed:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        t.page.screenshot(path=f"{SHOTS}/FAIL-{request.node.name}.png")
    ctx.close()


@pytest.fixture()
def logged_in(tab, api_user):
    """`tab` with api_user's token in localStorage (as the app stores it after login)."""
    tab.page.goto("/")
    tab.page.evaluate("([k, v]) => localStorage.setItem(k, v)", [TOKEN_KEY, api_user["token"]])
    return tab


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    rep = (yield).get_result()
    setattr(item, f"rep_{rep.when}", rep)
