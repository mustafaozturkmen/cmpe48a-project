"""Fixtures for the 90+ backend suite. Black-box over HTTP; written from docs/backend-spec.md."""
import sys
from pathlib import Path

import httpx
import pytest

import helpers as H
from helpers import INTERNAL, T0, at, bearer, iso, merge, parse, sec, uniq, valid_meta

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "functions" / "broadcast-scheduler"))


def pytest_collection_modifyitems(items):
    for item in items:
        if item.module.__name__.endswith(("test_scheduler_unit", "test_functions")):
            item.add_marker(pytest.mark.unit)


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=H.API_URL, timeout=30) as c:
        yield c


@pytest.fixture(scope="session")
def stats_client():
    with httpx.Client(base_url=H.STATS_URL, timeout=30) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset(request):
    """Reset DB before each stack test (skipped for pure unit tests)."""
    if request.node.get_closest_marker("unit"):
        yield
        return
    c = request.getfixturevalue("api")
    r = c.post("/api/internal/test/reset", headers=INTERNAL)
    assert r.status_code == 200, f"reset failed: {r.status_code} {r.text}"
    yield


class User:
    def __init__(self, id, email, password, display_name, token):
        self.id, self.email, self.password = id, email, password
        self.display_name, self.token = display_name, token

    @property
    def h(self):
        return bearer(self.token)


@pytest.fixture
def register(api):
    def _register(email=None, password="password123", display_name="Tester"):
        email = email or f"{uniq('u')}@example.com"
        return api.post("/api/auth/register",
                        json={"email": email, "password": password, "display_name": display_name})
    return _register


@pytest.fixture
def login(api):
    def _login(email, password):
        return api.post("/api/auth/login", json={"email": email, "password": password})
    return _login


@pytest.fixture
def make_user(api):
    def _make(email=None, password="password123", display_name="Tester"):
        email = (email or f"{uniq('u')}@example.com")
        r = api.post("/api/auth/register",
                     json={"email": email, "password": password, "display_name": display_name})
        assert r.status_code == 201, r.text
        l = api.post("/api/auth/login", json={"email": email, "password": password})
        assert l.status_code == 200, l.text
        return User(r.json()["id"], r.json()["email"], password, display_name, l.json()["access_token"])
    return _make


@pytest.fixture
def match_ready(api):
    """Raw POST /api/internal/match-ready (returns the response)."""
    def _post(meta=None, events=None, headers=None):
        body = {"meta": meta if meta is not None else valid_meta(),
                "events": events if events is not None else []}
        return api.post("/api/internal/match-ready", json=body,
                        headers=INTERNAL if headers is None else headers)
    return _post


@pytest.fixture
def make_match(match_ready):
    """Create/upsert a ready match; returns dict with id, slug, duration_s, price_cents."""
    def _make(slug=None, duration_s=90, price_cents=500, events=None, **over):
        meta = valid_meta(slug, duration_s, price_cents, **over)
        r = match_ready(meta, events or [])
        assert r.status_code == 200, r.text
        return {"id": r.json()["match_id"], **meta}
    return _make


@pytest.fixture
def extend(api):
    def _extend(items, now=T0, headers=None):
        """items: list of (match_id, starts_at datetime)."""
        body = {"broadcasts": [{"match_id": m, "starts_at": iso(s)} for m, s in items]}
        return api.post("/api/internal/schedule/extend", json=body,
                        headers=merge(INTERNAL if headers is None else headers, at(now)))
    return _extend


@pytest.fixture
def make_broadcast(extend):
    """Create one broadcast of `match` (dict from make_match) starting at `start`. Returns
    {id, match_id, starts_at(dt), ends_at(dt)}."""
    def _make(match, start, now=None):
        now = now or min(T0, start)
        r = extend([(match["id"], start)], now=now)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["rejected"] == [], body
        c = body["created"][0]
        return {"id": c["id"], "match_id": c["match_id"],
                "starts_at": parse(c["starts_at"]), "ends_at": parse(c["ends_at"])}
    return _make


@pytest.fixture
def start_now(api):
    def _sn(now=T0, headers=None):
        return api.post("/api/internal/broadcasts/start-now",
                        headers=merge(INTERNAL if headers is None else headers, at(now)))
    return _sn


@pytest.fixture
def purchase(api):
    def _buy(user, bid, now=T0, card="4242424242424242"):
        return api.post(f"/api/broadcasts/{bid}/purchase", json={"card_number": card},
                        headers=merge(user.h if user else {}, at(now)))
    return _buy


@pytest.fixture
def watch(api):
    def _watch(user, bid, now=T0):
        return api.post(f"/api/watch/{bid}/token", headers=merge(user.h if user else {}, at(now)))
    return _watch


@pytest.fixture
def get_stats(stats_client):
    def _stats(bid, now=T0):
        return stats_client.get(f"/stats/broadcasts/{bid}", headers=at(now))
    return _stats


@pytest.fixture
def state(api):
    def _state(now=T0):
        r = api.get("/api/internal/schedule/state", headers=merge(INTERNAL, at(now)))
        assert r.status_code == 200, r.text
        return r.json()
    return _state


@pytest.fixture
def schedule(api):
    def _sched(now=T0, user=None):
        return api.get("/api/schedule", headers=merge(user.h if user else {}, at(now)))
    return _sched
