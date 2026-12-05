from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

import helpers as H
from helpers import (valid_meta, ALL_TYPES, INTERNAL, T0, TEAM_NULL, TEAM_REQUIRED, at, ev, iso, merge, parse, poss,
                     sec, uniq)

BC_KEYS = {"id", "match", "price_cents", "starts_at", "ends_at", "status", "has_ticket",
           "current_price_cents", "live", "tickets_sold"}  # v2 (spec 15.2/15.3)


# ===================== health & test hooks =====================
def test_healthz(api):
    for p in ("/healthz", "/api/healthz"):
        r = api.get(p)
        assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_stats_healthz(stats_client):
    r = stats_client.get("/stats/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_docs_served_in_test_mode(api):
    r = api.get("/api/openapi.json")
    assert r.status_code == 200 and r.json()["info"]["title"] == "90+ api"
    r = api.get("/api/docs")
    assert r.status_code == 200 and "swagger" in r.text.lower()


def test_reset_needs_secret(api):
    assert api.post("/api/internal/test/reset").status_code == 401
    assert api.post("/api/internal/test/reset", headers={"X-Internal-Secret": "nope"}).status_code == 401


def test_reset_clears_everything_and_idempotent(api, make_user, make_match, login):
    u = make_user()
    make_match()
    assert api.get("/api/matches").json() != []
    assert api.post("/api/internal/test/reset", headers=INTERNAL).status_code == 200
    assert api.post("/api/internal/test/reset", headers=INTERNAL).status_code == 200
    assert api.get("/api/matches").json() == []
    assert login(u.email, u.password).status_code == 401
    assert api.get("/api/schedule", headers=at(T0)).json()["upcoming"] == []


def test_reset_makes_stats_404(api, stats_client, make_match, make_broadcast):
    b = make_broadcast(make_match(), T0 + sec(10))
    assert stats_client.get(f"/stats/broadcasts/{b['id']}", headers=at(T0)).status_code == 200
    api.post("/api/internal/test/reset", headers=INTERNAL)
    assert stats_client.get(f"/stats/broadcasts/{b['id']}", headers=at(T0)).status_code == 404


def test_test_now_header_on_stats_service(stats_client, make_match, make_broadcast):
    b = make_broadcast(make_match(duration_s=90), T0 + sec(100))
    assert stats_client.get(f"/stats/broadcasts/{b['id']}", headers=at(T0)).json()["status"] == "scheduled"
    assert stats_client.get(f"/stats/broadcasts/{b['id']}", headers=at(T0 + sec(150))).json()["status"] == "live"


# ===================== secret handling =====================
ENDPOINTS = [
    ("post", "/api/internal/match-ready", {"meta": valid_meta(), "events": []}),
    ("get", "/api/internal/schedule/state", None),
    ("post", "/api/internal/schedule/extend", {"broadcasts": []}),
    ("get", "/api/internal/broadcasts/upcoming", None),
    ("post", "/api/internal/broadcasts/1/started", None),
    ("post", "/api/internal/broadcasts/1/finished", None),
    ("post", "/api/internal/broadcasts/start-now", None),
    ("post", "/api/internal/test/reset", None),
]
BAD_SECRETS = {
    "missing": None, "wrong": "wrong-secret", "empty": "",
    "upper": H.INTERNAL_SECRET.upper(), "suffix": H.INTERNAL_SECRET + "x", "prefix": "x" + H.INTERNAL_SECRET,
    "truncated": H.INTERNAL_SECRET[:-1],
}


@pytest.mark.parametrize("which", list(BAD_SECRETS))
@pytest.mark.parametrize("method,path,body", ENDPOINTS, ids=[e[1] for e in ENDPOINTS])
def test_internal_bad_secret_401(api, method, path, body, which):
    hdr = {} if BAD_SECRETS[which] is None else {"X-Internal-Secret": BAD_SECRETS[which]}
    r = api.request(method.upper(), path, json=body, headers=hdr)
    assert r.status_code == 401, (path, which, r.status_code)
    assert "detail" in r.json()


@pytest.mark.parametrize("method,path,body", ENDPOINTS, ids=[e[1] for e in ENDPOINTS])
def test_internal_user_jwt_is_not_enough(api, make_user, method, path, body):
    u = make_user()
    assert api.request(method.upper(), path, json=body, headers=u.h).status_code == 401


def test_secret_checked_before_body_validation(api):
    r = api.post("/api/internal/match-ready", json={"garbage": True}, headers={"X-Internal-Secret": "bad"})
    assert r.status_code == 401
    r = api.post("/api/internal/schedule/extend", json={"garbage": True})
    assert r.status_code == 401


def test_secret_checked_before_404(api):
    assert api.post("/api/internal/broadcasts/999999/started").status_code == 401


# ===================== match-ready =====================
def test_mr_create(api, match_ready):
    meta = valid_meta()
    r = match_ready(meta, [ev(1, "goal"), ev(2, "kickoff"), poss(3, 60)])
    assert r.status_code == 200
    b = r.json()
    assert set(b) == {"match_id", "events"} and b["events"] == 3 and isinstance(b["match_id"], int)
    assert [m["id"] for m in api.get("/api/matches").json()] == [b["match_id"]]


def test_mr_empty_events(match_ready):
    r = match_ready(valid_meta(), [])
    assert r.status_code == 200 and r.json()["events"] == 0


def test_mr_upsert_same_id_and_replaces(api, match_ready):
    meta = valid_meta(duration_s=100)
    a = match_ready(meta, [ev(i, "shot") for i in range(5)]).json()
    b = match_ready({**meta, "title": "Changed"}, [ev(1, "goal"), ev(2, "goal")]).json()
    assert a["match_id"] == b["match_id"] and b["events"] == 2
    lst = api.get("/api/matches").json()
    assert len(lst) == 1 and lst[0]["title"] == "Changed"


def test_mr_upsert_replaces_events_visible_in_stats(match_ready, make_broadcast, get_stats, make_match):
    meta = valid_meta(duration_s=100)
    m = match_ready(meta, [ev(i, "goal") for i in range(5)]).json()
    bc = make_broadcast({"id": m["match_id"], **meta}, T0 + sec(10))
    end = bc["ends_at"] + sec(10)
    assert len(get_stats(bc["id"], end).json()["events"]) == 5
    match_ready(meta, [ev(1, "shot")])
    s = get_stats(bc["id"], end).json()
    assert [e["type"] for e in s["events"]] == ["shot"] and s["score"] == {"home": 0, "away": 0}
    match_ready(meta, [])
    assert get_stats(bc["id"], end).json()["events"] == []


def test_mr_upsert_keeps_broadcasts_and_tickets(api, match_ready, make_broadcast, make_user, purchase, schedule):
    meta = valid_meta(duration_s=100)
    m = match_ready(meta, []).json()
    bc = make_broadcast({"id": m["match_id"], **meta}, T0 + sec(100))
    u = make_user()
    assert purchase(u, bc["id"]).status_code == 201
    match_ready({**meta, "title": "T2"}, [])
    up = schedule(user=u).json()["upcoming"]
    assert [b["id"] for b in up] == [bc["id"]] and up[0]["has_ticket"] is True


@pytest.mark.parametrize("slug", ["a", "a" * 64, "a-b-1", "0", "---"])
def test_mr_slug_valid(match_ready, slug):
    assert match_ready(valid_meta(slug=slug)).status_code == 200


@pytest.mark.parametrize("slug", ["", "a" * 65, "Upper", "a_b", "a b", "é", "a/b", "../x", "abc\n", " a", "a" * 64 + "\n"])
def test_mr_slug_invalid(match_ready, slug):
    assert match_ready(valid_meta(slug=slug)).status_code == 422


@pytest.mark.parametrize("field,val,code", [
    ("duration_s", 0, 422), ("duration_s", -1, 422), ("duration_s", 1, 200), ("duration_s", None, 422),
    ("duration_s", 90.5, 422), ("price_cents", 0, 422), ("price_cents", -1, 422), ("price_cents", 1, 200),
    ("price_cents", None, 422),
])
def test_mr_numeric_bounds(match_ready, field, val, code):
    assert match_ready(valid_meta(**{field: val})).status_code == code


@pytest.mark.parametrize("color,code", [
    ("#000000", 200), ("#ffffff", 200), ("#AbCdEf", 200), ("#fff", 422), ("000000", 422), ("#00000", 422),
    ("#0000000", 422), ("#GGGGGG", 422), ("red", 422), (" #000000", 422), ("#000000 ", 422), ("", 422),
    (None, 422), ("#00000000", 422), ("#ffffff\n", 422), ("#000000\n", 422),
])
@pytest.mark.parametrize("which", ["home_color", "away_color"])
def test_mr_colors(match_ready, which, color, code):
    assert match_ready(valid_meta(**{which: color})).status_code == code


@pytest.mark.parametrize("field", ["slug", "title", "home_team", "away_team", "home_color", "away_color",
                                   "duration_s", "price_cents"])
def test_mr_meta_missing_field(match_ready, field):
    meta = valid_meta()
    del meta[field]
    assert match_ready(meta).status_code == 422


def test_mr_extra_meta_ignored(match_ready):
    assert match_ready(valid_meta(extra="x")).status_code == 200


def test_mr_bad_bodies(api):
    for body in ({}, {"events": []}, {"meta": None, "events": []}, [], "x"):
        assert api.post("/api/internal/match-ready", json=body, headers=INTERNAL).status_code == 422
    r = api.post("/api/internal/match-ready", content=b"nope",
                 headers={**INTERNAL, "Content-Type": "application/json"})
    assert r.status_code == 422


def test_mr_event_video_t_bounds(match_ready):
    d = 90
    meta = lambda: valid_meta(duration_s=d)
    assert match_ready(meta(), [ev(-0.001, "goal")]).status_code == 422
    assert match_ready(meta(), [ev(d + 0.001, "goal")]).status_code == 422
    assert match_ready(meta(), [ev(0, "goal"), ev(d, "goal")]).status_code == 200


@pytest.mark.parametrize("bad", [None, "abc"])
def test_mr_event_video_t_types(match_ready, bad):
    e = ev(1, "goal")
    e["video_t"] = bad
    assert match_ready(valid_meta(), [e]).status_code == 422


def test_mr_event_video_t_missing(match_ready):
    e = ev(1, "goal")
    del e["video_t"]
    assert match_ready(valid_meta(), [e]).status_code == 422


@pytest.mark.parametrize("minute,code", [(-1, 422), (0, 200), (130, 200), (131, 422)])
def test_mr_event_minute_bounds(match_ready, minute, code):
    assert match_ready(valid_meta(), [ev(1, "goal", minute=minute)]).status_code == code


@pytest.mark.parametrize("t", ALL_TYPES)
def test_mr_each_type_valid(match_ready, t):
    assert match_ready(valid_meta(), [ev(1, t)]).status_code == 200


@pytest.mark.parametrize("t", ["penalty", "", "GOAL", None])
def test_mr_type_invalid(match_ready, t):
    e = ev(1, "goal")
    e["type"] = t
    assert match_ready(valid_meta(), [e]).status_code == 422


@pytest.mark.parametrize("t", TEAM_REQUIRED)
def test_mr_team_required(match_ready, t):
    assert match_ready(valid_meta(), [ev(1, t, team=None)]).status_code == 422
    e = ev(1, t)
    del e["team"]
    assert match_ready(valid_meta(), [e]).status_code == 422


@pytest.mark.parametrize("t", TEAM_REQUIRED)
@pytest.mark.parametrize("team", ["home", "away"])
def test_mr_team_valid_values(match_ready, t, team):
    assert match_ready(valid_meta(), [ev(1, t, team=team)]).status_code == 200


@pytest.mark.parametrize("t", TEAM_NULL)
def test_mr_team_must_be_null(match_ready, t):
    assert match_ready(valid_meta(), [ev(1, t, team="home")]).status_code == 422


@pytest.mark.parametrize("team", ["draw", "HOME", ""])
def test_mr_team_invalid_value(match_ready, team):
    assert match_ready(valid_meta(), [ev(1, "goal", team=team)]).status_code == 422


@pytest.mark.parametrize("home,code", [(-1, 422), (101, 422), (0, 200), (100, 200), (55, 200)])
def test_mr_possession_bounds(match_ready, home, code):
    assert match_ready(valid_meta(), [poss(1, home)]).status_code == code


@pytest.mark.parametrize("detail", [{}, None, {"away": 40}, {"home": "abc"}, "str", {"home": None}])
def test_mr_possession_bad_detail(match_ready, detail):
    e = ev(1, "possession", team=None)
    e["detail"] = detail
    assert match_ready(valid_meta(), [e]).status_code == 422


def test_mr_player_null_or_missing_ok(match_ready):
    a = ev(1, "goal", player=None)
    b = ev(2, "goal")
    del b["player"]
    assert match_ready(valid_meta(), [a, b]).status_code == 200


def test_mr_atomic_on_invalid_event(api, match_ready, make_broadcast, get_stats):
    meta = valid_meta(duration_s=100)
    m = match_ready(meta, [ev(1, "goal"), ev(2, "shot")]).json()
    bc = make_broadcast({"id": m["match_id"], **meta}, T0 + sec(10))
    bad = [ev(1, "corner"), ev(2, "corner"), ev(3, "corner"), ev(4, "goal", team=None)]
    assert match_ready({**meta, "title": "SHOULD-NOT-STICK"}, bad).status_code == 422
    s = get_stats(bc["id"], bc["ends_at"] + sec(1)).json()
    assert len(s["events"]) == 2 and s["match"]["title"] != "SHOULD-NOT-STICK"
    # a brand-new slug with an invalid event must not be created
    fresh = valid_meta()
    assert match_ready(fresh, [ev(1, "goal", team=None)]).status_code == 422
    assert [x["slug"] for x in api.get("/api/matches").json()] == [meta["slug"]]


@pytest.mark.slow
def test_mr_large_event_list(match_ready):
    evs = [ev(i % 90, "shot", minute=i % 90) for i in range(2000)]
    r = match_ready(valid_meta(duration_s=90), evs)
    assert r.status_code == 200 and r.json()["events"] == 2000


def test_mr_huge_numbers_not_500(match_ready):
    assert match_ready(valid_meta(price_cents=2**40)).status_code in (200, 422)
    assert match_ready(valid_meta(duration_s=10**9)).status_code in (200, 422)


# ===================== schedule/state =====================
def test_state_empty(state):
    s = state()
    assert set(s) == {"now", "matches", "broadcasts"} and s["matches"] == [] and s["broadcasts"] == []
    assert parse(s["now"]) == T0


def test_state_shapes_and_created_by(state, make_match, make_broadcast):
    m = make_match(duration_s=60)
    b = make_broadcast(m, T0 + sec(100))
    s = state()
    assert s["matches"] == [{"id": m["id"], "slug": m["slug"], "duration_s": 60}]
    assert len(s["broadcasts"]) == 1
    x = s["broadcasts"][0]
    assert set(x) == {"id", "match_id", "starts_at", "ends_at", "created_by"}
    assert x["id"] == b["id"] and x["created_by"] == "scheduler"
    assert parse(x["ends_at"]) - parse(x["starts_at"]) == sec(60)


def test_state_window_boundaries(state, make_match, make_broadcast):
    m = make_match(duration_s=100)
    b = make_broadcast(m, T0)
    E = b["ends_at"]
    assert state(E + sec(3600))["broadcasts"] == []                       # ends_at == now-1h excluded
    assert len(state(E + sec(3599))["broadcasts"]) == 1                   # just inside
    assert state(E + sec(7200))["broadcasts"] == []                       # old
    far = make_broadcast(m, T0 + timedelta(days=3650))
    assert far["id"] in [x["id"] for x in state()["broadcasts"]]          # future included


def test_state_ordered_by_start_and_uses_now(state, make_match, make_broadcast):
    m = make_match(duration_s=30)
    b2 = make_broadcast(m, T0 + sec(200))
    b1 = make_broadcast(m, T0 + sec(100))
    s = state()
    assert [x["id"] for x in s["broadcasts"]] == [b1["id"], b2["id"]]
    assert parse(state(T0 + sec(5))["now"]) == T0 + sec(5)


# ===================== schedule/extend =====================
@pytest.fixture
def m3600(make_match):
    return make_match(duration_s=3600)


def test_extend_ok(extend, m3600, state, schedule):
    r = extend([(m3600["id"], T0 + sec(60))])
    assert r.status_code == 200
    b = r.json()
    assert set(b) == {"created", "rejected"} and b["rejected"] == []
    c = b["created"][0]
    assert set(c) == {"id", "match_id", "starts_at", "ends_at"}
    assert c["match_id"] == m3600["id"] and parse(c["starts_at"]) == T0 + sec(60)
    assert parse(c["ends_at"]) == T0 + sec(3660)
    st = state()["broadcasts"]
    assert [x["id"] for x in st] == [c["id"]] and st[0]["created_by"] == "scheduler"
    assert schedule().json()["upcoming"][0]["id"] == c["id"]


def test_extend_empty_list(extend):
    r = extend([])
    assert r.status_code == 200 and r.json() == {"created": [], "rejected": []}


def test_extend_price_copied(extend, make_match, schedule):
    m = make_match(price_cents=4321)
    extend([(m["id"], T0 + sec(60))])
    assert schedule().json()["upcoming"][0]["price_cents"] == 4321


def test_extend_unknown_match(extend):
    r = extend([(999999, T0 + sec(60))])
    assert r.json() == {"created": [], "rejected": [{"index": 0, "reason": "unknown_match"}]}


@pytest.mark.parametrize("off,ok", [(-61, False), (-60, True), (-59, True), (0, True), (60, True)])
def test_extend_in_past_boundary(extend, m3600, off, ok):
    b = extend([(m3600["id"], T0 + sec(off))]).json()
    if ok:
        assert len(b["created"]) == 1 and b["rejected"] == []
    else:
        assert b["created"] == [] and b["rejected"] == [{"index": 0, "reason": "in_past"}]


def test_extend_in_past_subsecond(extend, m3600):
    t = T0 - sec(60) - timedelta(microseconds=1000)
    assert extend([(m3600["id"], t)]).json()["rejected"][0]["reason"] == "in_past"


def test_extend_precedence(extend, m3600):
    b = extend([(999999, T0 - sec(500))]).json()
    assert b["rejected"] == [{"index": 0, "reason": "unknown_match"}]


def test_extend_capacity_4th_rejected(extend, m3600):
    s = T0 + sec(100)
    b = extend([(m3600["id"], s)] * 4).json()
    assert len(b["created"]) == 3
    assert b["rejected"] == [{"index": 3, "reason": "over_capacity"}]


def test_extend_capacity_counts_existing(extend, m3600):
    s = T0 + sec(100)
    assert len(extend([(m3600["id"], s)] * 3).json()["created"]) == 3
    b = extend([(m3600["id"], s + sec(1000))]).json()
    assert b["rejected"] == [{"index": 0, "reason": "over_capacity"}]


def test_extend_touching_end_start_accepted(extend, m3600):
    s = T0 + sec(100)
    extend([(m3600["id"], s)] * 3)
    b = extend([(m3600["id"], s + sec(3600))]).json()  # starts exactly where the three end
    assert len(b["created"]) == 1 and b["rejected"] == []


def test_extend_overlap_by_1s_rejected(extend, m3600):
    s = T0 + sec(100)
    extend([(m3600["id"], s)] * 3)
    b = extend([(m3600["id"], s + sec(3599))]).json()
    assert b["rejected"] == [{"index": 0, "reason": "over_capacity"}]


def test_extend_new_ends_exactly_when_three_start(extend, make_match):
    m = make_match(duration_s=100)
    long = make_match(duration_s=1000)
    s = T0 + sec(1000)
    extend([(long["id"], s)] * 3)
    b = extend([(m["id"], s - sec(100))]).json()  # [s-100, s) touches [s, ...)
    assert len(b["created"]) == 1 and b["rejected"] == []


def test_extend_peak_not_count(extend, make_match):
    """New interval overlaps 4 existing intervals, but never more than 2 of them at once."""
    m = make_match(duration_s=100)
    base = T0 + sec(1000)
    r = extend([(m["id"], base), (m["id"], base), (m["id"], base + sec(100)), (m["id"], base + sec(100))])
    assert len(r.json()["created"]) == 4
    b = extend([(m["id"], base + sec(50))]).json()    # peak = 2 + itself = 3
    assert len(b["created"]) == 1 and b["rejected"] == []
    b = extend([(m["id"], base + sec(50))]).json()    # now peak would be 4
    assert b["rejected"] == [{"index": 0, "reason": "over_capacity"}]


def test_extend_peak_with_staggered_existing(extend, make_match):
    m = make_match(duration_s=100)
    s = T0 + sec(1000)
    # A[0,100) B[50,150) C[100,200) -> at most 2 at once
    assert len(extend([(m["id"], s), (m["id"], s + sec(50)), (m["id"], s + sec(100))]).json()["created"]) == 3
    short = make_match(duration_s=20)
    assert len(extend([(short["id"], s + sec(90))]).json()["created"]) == 1   # peak 3: ok
    b = extend([(short["id"], s + sec(90))]).json()                           # peak would be 4
    assert b["rejected"] == [{"index": 0, "reason": "over_capacity"}]


def test_extend_batch_mixed_indexes(extend, m3600):
    s = T0 + sec(100)
    items = [(m3600["id"], s), (999999, s), (m3600["id"], T0 - sec(500)), (m3600["id"], s),
             (m3600["id"], s), (m3600["id"], s)]
    b = extend(items).json()
    assert len(b["created"]) == 3
    assert b["rejected"] == [{"index": 1, "reason": "unknown_match"}, {"index": 2, "reason": "in_past"},
                             {"index": 5, "reason": "over_capacity"}]


def test_extend_rejected_items_do_not_count(extend, m3600):
    s = T0 + sec(100)
    items = [(m3600["id"], T0 - sec(500))] + [(m3600["id"], s)] * 3
    b = extend(items).json()
    assert len(b["created"]) == 3 and b["rejected"] == [{"index": 0, "reason": "in_past"}]


def test_extend_checked_in_given_order(extend, m3600):
    s = T0 + sec(100)
    b = extend([(m3600["id"], s + sec(10)), (m3600["id"], s), (m3600["id"], s + sec(5)), (m3600["id"], s)]).json()
    assert [c["starts_at"] for c in b["created"]] and len(b["created"]) == 3
    assert b["rejected"][0]["index"] == 3


def test_extend_different_durations_touching(extend, make_match):
    short, long = make_match(duration_s=100), make_match(duration_s=500)
    s = T0 + sec(1000)
    assert len(extend([(long["id"], s)] * 3).json()["created"]) == 3
    assert len(extend([(short["id"], s + sec(500))]).json()["created"]) == 1
    assert extend([(short["id"], s + sec(499))]).json()["rejected"][0]["reason"] == "over_capacity"


def test_extend_after_start_now_cap_ignored_then_enforced(extend, start_now, make_match):
    ms = [make_match(duration_s=100) for _ in range(3)]
    for _ in range(3):
        assert start_now().status_code == 201     # 6 concurrent, cap ignored
    b = extend([(ms[0]["id"], T0 + sec(10))]).json()
    assert b["rejected"] == [{"index": 0, "reason": "over_capacity"}]


def test_extend_tz_offset(extend, m3600, state):
    from datetime import timezone
    t = (T0 + sec(100)).astimezone(timezone(timedelta(hours=5, minutes=30)))
    b = extend([(m3600["id"], t)]).json()
    assert parse(b["created"][0]["starts_at"]) == T0 + sec(100)
    assert parse(b["created"][0]["starts_at"]).utcoffset() == timedelta(0)


@pytest.mark.parametrize("body", [
    {}, {"broadcasts": [{"match_id": 1}]}, {"broadcasts": [{"starts_at": "2030-01-01T12:00:00Z"}]},
    {"broadcasts": [{"match_id": 1, "starts_at": "tomorrow"}]},
    {"broadcasts": [{"match_id": "x", "starts_at": "2030-01-01T12:00:00Z"}]}, {"broadcasts": "x"},
])
def test_extend_malformed_422(api, body):
    r = api.post("/api/internal/schedule/extend", json=body, headers=merge(INTERNAL, at(T0)))
    assert r.status_code == 422


def test_extend_naive_datetime_not_500(api, m3600):
    r = api.post("/api/internal/schedule/extend", headers=merge(INTERNAL, at(T0)),
                 json={"broadcasts": [{"match_id": m3600["id"], "starts_at": "2030-01-01T12:05:00"}]})
    assert r.status_code < 500


def test_extend_far_future(extend, m3600):
    assert len(extend([(m3600["id"], T0 + timedelta(days=365 * 70))]).json()["created"]) == 1


# ===================== broadcasts/upcoming (origin agent) =====================
@pytest.fixture
def upcoming(api):
    def _u(now=T0):
        r = api.get("/api/internal/broadcasts/upcoming", headers=merge(INTERNAL, at(now)))
        assert r.status_code == 200
        return r.json()
    return _u


def test_upcoming_empty(upcoming):
    assert upcoming() == []


def test_upcoming_shape(upcoming, make_match, make_broadcast):
    m = make_match(duration_s=60)
    b = make_broadcast(m, T0 + sec(100))
    u = upcoming()
    assert len(u) == 1 and set(u[0]) == {"id", "match_id", "slug", "starts_at", "ends_at", "duration_s"}
    assert u[0]["id"] == b["id"] and u[0]["slug"] == m["slug"] and u[0]["duration_s"] == 60


def test_upcoming_start_window(upcoming, make_match, make_broadcast):
    m = make_match(duration_s=30)
    inside = make_broadcast(m, T0 + sec(600))
    outside = make_broadcast(m, T0 + sec(601))
    ids = [x["id"] for x in upcoming()]
    assert inside["id"] in ids and outside["id"] not in ids


def test_upcoming_live_in_and_end_equals_now_out(upcoming, make_match, make_broadcast):
    m = make_match(duration_s=100)
    b = make_broadcast(m, T0)
    assert [x["id"] for x in upcoming(T0 + sec(99))] == [b["id"]]
    assert upcoming(T0 + sec(100)) == []


def test_upcoming_order(upcoming, make_match, make_broadcast):
    m = make_match(duration_s=30)
    b2 = make_broadcast(m, T0 + sec(300))
    b1 = make_broadcast(m, T0 + sec(100))
    assert [x["id"] for x in upcoming()] == [b1["id"], b2["id"]]


# ===================== started / finished =====================
@pytest.fixture
def mark(api):
    def _m(kind, bid, now=T0):
        return api.post(f"/api/internal/broadcasts/{bid}/{kind}", headers=merge(INTERNAL, at(now)))
    return _m


@pytest.mark.parametrize("kind,key", [("started", "started_at"), ("finished", "finished_at")])
def test_mark_ok_and_idempotent_first_wins(mark, make_match, make_broadcast, kind, key):
    b = make_broadcast(make_match(), T0 + sec(100))
    r1 = mark(kind, b["id"], T0 + sec(1))
    assert r1.status_code == 200 and set(r1.json()) == {"id", key} and r1.json()["id"] == b["id"]
    assert parse(r1.json()[key]) == T0 + sec(1)
    r2 = mark(kind, b["id"], T0 + sec(50))
    assert r2.status_code == 200 and parse(r2.json()[key]) == T0 + sec(1)


@pytest.mark.parametrize("kind", ["started", "finished"])
def test_mark_unknown_404(mark, kind):
    assert mark(kind, 999999).status_code == 404


def test_mark_does_not_change_derived_status(mark, schedule, make_match, make_broadcast):
    b = make_broadcast(make_match(duration_s=1000), T0)
    mark("finished", b["id"], T0 + sec(10))
    r = schedule(T0 + sec(20)).json()
    assert [x["id"] for x in r["live"]] == [b["id"]]
    b2 = make_broadcast(make_match(duration_s=30), T0 + sec(5000))
    mark("started", b2["id"], T0)
    assert schedule(T0).json()["upcoming"][-1]["status"] == "scheduled"


@pytest.mark.slow
def test_mark_concurrent_same_timestamp(api, make_match, make_broadcast):
    b = make_broadcast(make_match(), T0 + sec(100))

    def go(i):
        r = api.post(f"/api/internal/broadcasts/{b['id']}/started",
                     headers=merge(INTERNAL, at(T0 + sec(i))))
        return r.status_code, r.json().get("started_at")
    with ThreadPoolExecutor(5) as ex:
        res = list(ex.map(go, range(5)))
    assert all(c == 200 for c, _ in res)
    assert len({parse(t) for _, t in res}) == 1


# ===================== start-now =====================
def test_start_now_none_409(start_now):
    r = start_now()
    assert r.status_code == 409 and r.json()["detail"] == "no_ready_matches"


def test_start_now_one_ready(start_now, make_match):
    make_match()
    r = start_now()
    assert r.status_code == 201 and len(r.json()["created"]) == 1


@pytest.mark.parametrize("n", [2, 3, 5])
def test_start_now_two_distinct(start_now, make_match, n):
    ids = {make_match()["id"] for _ in range(n)}
    c = start_now().json()["created"]
    assert len(c) == 2
    mids = [x["match"]["id"] for x in c]
    assert len(set(mids)) == 2 and set(mids) <= ids


def test_start_now_shape_times_and_state(start_now, make_match, state, schedule):
    m1, m2 = make_match(duration_s=90, price_cents=111), make_match(duration_s=120, price_cents=222)
    c = start_now().json()["created"]
    for x in c:
        assert set(x) == BC_KEYS and x["has_ticket"] is False and x["status"] == "live"
        assert parse(x["starts_at"]) == T0
        d = x["match"]["duration_s"]
        assert parse(x["ends_at"]) == T0 + sec(d)
        assert x["price_cents"] == x["match"]["price_cents"]
    st = {b["id"]: b for b in state()["broadcasts"]}
    assert {x["id"] for x in c} == set(st) and all(b["created_by"] == "start-now" for b in st.values())
    assert {x["id"] for x in schedule().json()["live"]} == set(st)


def test_start_now_ignores_cap(start_now, make_match):
    for _ in range(3):
        make_match()
    for _ in range(3):
        assert start_now().status_code == 201


def test_start_now_avoids_recent_two(start_now, make_match, make_broadcast, api):
    """4 ready; last 2 broadcasts = A,B -> created must be exactly {C,D}. Repeated with fresh state."""
    for trial in range(6):
        api.post("/api/internal/test/reset", headers=INTERNAL)
        A, B, C, D = (make_match() for _ in range(4))
        make_broadcast(A, T0 - sec(300))
        make_broadcast(B, T0 - sec(200))
        got = {x["match"]["id"] for x in start_now().json()["created"]}
        assert got == {C["id"], D["id"]}, (trial, got)


def test_start_now_three_ready_includes_the_nonrecent(start_now, make_match, make_broadcast, api):
    for trial in range(6):
        api.post("/api/internal/test/reset", headers=INTERNAL)
        A, B, C = (make_match() for _ in range(3))
        make_broadcast(A, T0 - sec(300))
        make_broadcast(B, T0 - sec(200))
        got = [x["match"]["id"] for x in start_now().json()["created"]]
        assert len(got) == 2 and len(set(got)) == 2 and C["id"] in got


def test_start_now_two_ready_both_recent(start_now, make_match, make_broadcast):
    A, B = make_match(), make_match()
    make_broadcast(A, T0 - sec(300))
    make_broadcast(B, T0 - sec(200))
    got = {x["match"]["id"] for x in start_now().json()["created"]}
    assert got == {A["id"], B["id"]}


def test_start_now_last2_by_starts_at_not_id(start_now, make_match, make_broadcast, api):
    for trial in range(6):
        api.post("/api/internal/test/reset", headers=INTERNAL)
        A, B, C, D = (make_match() for _ in range(4))
        make_broadcast(A, T0 + sec(500))     # created first (lowest id), latest start
        make_broadcast(B, T0 + sec(400))
        make_broadcast(C, T0 + sec(100))     # highest id, earliest start -> NOT among last 2
        got = {x["match"]["id"] for x in start_now().json()["created"]}
        assert got == {C["id"], D["id"]}, (trial, got)


def test_start_now_second_call_avoids_first_calls_pair(start_now, make_match):
    for _ in range(5):
        make_match()
    first = {x["match"]["id"] for x in start_now().json()["created"]}
    second = {x["match"]["id"] for x in start_now().json()["created"]}
    assert not (first & second)


def test_start_now_wrong_method(api):
    assert api.get("/api/internal/broadcasts/start-now", headers=INTERNAL).status_code in (404, 405)


# ===================== X-Test-Now everywhere =====================
def test_created_at_uses_test_now_for_user(api, make_user):
    # users.created_at is not exposed; just ensure registering under a pinned clock works
    r = api.post("/api/auth/register", headers=at(T0),
                 json={"email": f"{uniq('c')}@example.com", "password": "12345678", "display_name": "C"})
    assert r.status_code == 201


# ===================== C15 / C16 robustness =====================
@pytest.mark.slow
def test_mr_concurrent_new_slug(api, match_ready, make_broadcast):
    meta = valid_meta(duration_s=100)
    evs = [ev(1, "shot"), ev(2, "shot"), ev(3, "shot")]

    def go(_):
        return match_ready(meta, evs)
    with ThreadPoolExecutor(8) as ex:
        rs = list(ex.map(go, range(8)))
    assert [r.status_code for r in rs] == [200] * 8, [r.text for r in rs if r.status_code != 200]
    assert len({r.json()["match_id"] for r in rs}) == 1
    lst = api.get("/api/matches").json()
    assert len(lst) == 1
    bc = make_broadcast({"id": lst[0]["id"], **meta}, T0 + sec(10))
    import httpx
    j = httpx.get(f"{H.STATS_URL}/stats/broadcasts/{bc['id']}", headers=at(bc["ends_at"] + sec(1))).json()
    assert len(j["events"]) == 3


@pytest.mark.parametrize("field", ["title", "home_team", "away_team", "competition"])
def test_mr_overlong_strings_never_500(match_ready, field):
    # unbounded TEXT columns may accept this (200); bounded ones must say 422, never 500
    assert match_ready(valid_meta(**{field: "x" * 10000})).status_code in (200, 422)


def test_mr_overlong_slug_and_player(match_ready):
    assert match_ready(valid_meta(slug="a" * 5000)).status_code == 422
    assert match_ready(valid_meta(), [ev(1, "goal", player="p" * 10000)]).status_code in (200, 422)


def test_register_overlong_email_422(register):
    assert register(email="a" * 300 + "@example.com").status_code == 422


@pytest.mark.parametrize("year", [9999, 1900])
def test_extend_year_out_of_range_422(api, m3600, year):
    r = api.post("/api/internal/schedule/extend", headers=merge(INTERNAL, at(T0)),
                 json={"broadcasts": [{"match_id": m3600["id"], "starts_at": f"{year}-12-31T23:00:00+00:00"}]})
    assert r.status_code == 422


@pytest.mark.parametrize("year", [9999, 1900])
def test_test_now_year_out_of_range_422(api, stats_client, make_match, make_broadcast, year):
    b = make_broadcast(make_match(), T0 + sec(10))
    h = {"X-Test-Now": f"{year}-06-01T00:00:00+00:00"}
    assert api.get("/api/schedule", headers=h).status_code == 422
    assert api.get("/api/internal/schedule/state", headers={**INTERNAL, **h}).status_code == 422
    assert stats_client.get(f"/stats/broadcasts/{b['id']}", headers=h).status_code == 422
