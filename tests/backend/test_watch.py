import re

import pytest

import helpers as H
from helpers import T0, at, expected_watch, sec, watch_token


@pytest.fixture
def bc(make_match, make_broadcast):
    m = make_match(duration_s=3600, price_cents=500)
    return make_broadcast(m, T0 + sec(1000))


@pytest.fixture
def owner(make_user, purchase, bc):
    u = make_user()
    assert purchase(u, bc["id"]).status_code == 201
    return u


def test_watch_requires_auth(api, bc):
    assert api.post(f"/api/watch/{bc['id']}/token", headers=at(T0)).status_code == 401


def test_watch_unknown(watch, make_user):
    r = watch(make_user(), 999999)
    assert r.status_code == 404 and "detail" in r.json()


def test_watch_no_ticket_403(watch, make_user, bc):
    r = watch(make_user(), bc["id"], now=T0 + sec(1500))
    assert r.status_code == 403 and r.json()["detail"] == "no_ticket"


def test_other_users_ticket_does_not_help(watch, make_user, bc, owner):
    r = watch(make_user(), bc["id"], now=T0 + sec(1500))
    assert r.status_code == 403 and r.json()["detail"] == "no_ticket"


def test_watch_live_ok_url_and_token(watch, bc, owner):
    r = watch(owner, bc["id"], now=T0 + sec(1500))
    assert r.status_code == 200
    b = r.json()
    assert set(b) == {"url", "expires"} and isinstance(b["expires"], int)
    url, expires = expected_watch(bc["id"], bc["ends_at"])
    assert b["expires"] == expires == int(bc["ends_at"].timestamp()) + H.TOKEN_GRACE_S
    assert b["url"] == url
    assert re.fullmatch(rf"/live/{bc['id']}/index\.m3u8\?md5=[A-Za-z0-9_-]{{22}}&expires={expires}", b["url"])


def test_expires_independent_of_request_time(watch, bc, owner):
    a = watch(owner, bc["id"], now=T0 + sec(1010)).json()
    b = watch(owner, bc["id"], now=T0 + sec(2000)).json()
    assert a == b  # idempotent too


@pytest.mark.parametrize("off,code,detail", [
    (-86400, 409, "not_started"), (-31, 409, "not_started"), (-30, 200, None), (-29, 200, None),
    (0, 200, None), (3599, 200, None), (3600, 410, "broadcast_finished"),
    (3630, 410, "broadcast_finished"), (3659, 410, "broadcast_finished"),
])
def test_watch_boundaries(watch, bc, owner, off, code, detail):
    r = watch(owner, bc["id"], now=bc["starts_at"] + sec(off))
    assert r.status_code == code, r.text
    if detail:
        assert r.json()["detail"] == detail


def test_boundary_sub_second(watch, bc, owner):
    from datetime import timedelta
    assert watch(owner, bc["id"], now=bc["starts_at"] - sec(30) - timedelta(milliseconds=1)).status_code == 409


def test_buy_then_watch_same_instant(watch, purchase, make_user, bc):
    u = make_user()
    t = bc["starts_at"] - sec(10)
    assert purchase(u, bc["id"], now=t).status_code == 201
    assert watch(u, bc["id"], now=t).status_code == 200


def test_non_utc_now_same_result(api, bc, owner):
    from datetime import timezone, timedelta
    t = (bc["starts_at"] - sec(30)).astimezone(timezone(timedelta(hours=3)))
    r = api.post(f"/api/watch/{bc['id']}/token", headers={**owner.h, "X-Test-Now": t.isoformat()})
    assert r.status_code == 200


# ---- order of checks (C8): 401 -> 404 -> 410 -> 403 -> 409 ----
def test_finished_without_ticket_is_410(watch, make_user, bc):
    r = watch(make_user(), bc["id"], now=bc["ends_at"] + sec(10))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_finished"


def test_not_started_without_ticket_is_403(watch, make_user, bc):
    r = watch(make_user(), bc["id"], now=bc["starts_at"] - sec(3600))
    assert r.status_code == 403 and r.json()["detail"] == "no_ticket"


def test_not_started_with_ticket_is_409(watch, owner, bc):
    r = watch(owner, bc["id"], now=bc["starts_at"] - sec(3600))
    assert r.status_code == 409 and r.json()["detail"] == "not_started"


def test_tokens_differ_per_broadcast_and_urlsafe(watch, make_user, purchase, make_match, make_broadcast):
    m = make_match(duration_s=30)
    u = make_user()
    toks = set()
    for i in range(12):
        b = make_broadcast(m, T0 + sec(100 + 60 * i))
        assert purchase(u, b["id"]).status_code == 201
        r = watch(u, b["id"], now=b["starts_at"]).json()
        url, _ = expected_watch(b["id"], b["ends_at"])
        assert r["url"] == url
        tok = re.search(r"md5=([^&]+)", r["url"]).group(1)
        assert re.fullmatch(r"[A-Za-z0-9_-]{22}", tok)
        toks.add(tok)
    assert len(toks) == 12


def test_helper_matches_spec_worked_example():
    # sanity check on our own helper using the worked example from the edge-case notes
    assert watch_token(7, 1796554860, "test-watch-secret") == "0xDwY2zSO4f0Pqh4J2ttwQ"
    assert watch_token(1, 1796554860, "test-watch-secret") != watch_token(7, 1796554860, "test-watch-secret")
