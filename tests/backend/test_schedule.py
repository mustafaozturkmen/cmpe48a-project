from datetime import timedelta, timezone

import pytest

from helpers import T0, at, bearer, iso, parse, sec

BC_KEYS = {"id", "match", "price_cents", "starts_at", "ends_at", "status", "has_ticket",
           "current_price_cents", "live", "tickets_sold"}  # v2 (spec 15.2/15.3)
MATCH_KEYS = {"id", "slug", "title", "home_team", "away_team", "home_color", "away_color",
              "competition", "duration_s", "price_cents"} | {"home_short", "away_short", "venue", "attendance", "referee", "weather", "home_form", "away_form",
                 "head_to_head", "tagline", "lineups"}  # v2 (spec 15.3)


@pytest.fixture
def sched_env(make_match, make_broadcast):
    """Returns add(offset_s, duration_s=30) -> broadcast dict starting at T0+offset."""
    cache = {}

    def add(offset, duration=30, price=500):
        key = (duration, price)
        if key not in cache:
            cache[key] = make_match(duration_s=duration, price_cents=price)
        b = make_broadcast(cache[key], T0 + sec(offset))
        b["match"] = cache[key]
        return b
    return add


def ids(lst):
    return [b["id"] for b in lst]


def test_schedule_empty(schedule):
    r = schedule()
    assert r.status_code == 200
    b = r.json()
    assert set(b) == {"now", "live", "upcoming"} and b["live"] == [] and b["upcoming"] == []
    assert parse(b["now"]) == T0


@pytest.mark.parametrize("hdr", ["2030-01-01T12:00:00+00:00", "2030-01-01T12:00:00Z",
                                 "2030-01-01T15:00:00+03:00", "2030-01-01T07:00:00-05:00"])
def test_now_echo_normalised_to_utc(api, hdr):
    r = api.get("/api/schedule", headers={"X-Test-Now": hdr})
    assert r.status_code == 200
    now = parse(r.json()["now"])
    assert now == T0 and now.utcoffset() == timedelta(0)


def test_header_lowercase_name(api):
    r = api.get("/api/schedule", headers={"x-test-now": iso(T0)})
    assert parse(r.json()["now"]) == T0


def test_test_now_applies_only_to_that_request(api):
    from datetime import datetime
    assert parse(api.get("/api/schedule", headers=at(T0)).json()["now"]) == T0
    real = parse(api.get("/api/schedule").json()["now"])
    assert abs((real - datetime.now(timezone.utc)).total_seconds()) < 120
    assert real != T0


def test_malformed_test_now_not_500(api):
    r = api.get("/api/schedule", headers={"X-Test-Now": "not-a-date"})
    assert r.status_code < 500


def test_live_and_status_boundaries(schedule, sched_env):
    b = sched_env(100, duration=90)
    S, E = b["starts_at"], b["ends_at"]
    assert E == S + sec(90)
    r = schedule(S - sec(1)).json()
    assert ids(r["upcoming"]) == [b["id"]] and r["live"] == []
    assert r["upcoming"][0]["status"] == "scheduled"
    for t in (S, S + sec(45), E - sec(1)):
        r = schedule(t).json()
        assert ids(r["live"]) == [b["id"]] and r["upcoming"] == [], t
        assert r["live"][0]["status"] == "live"
    for t in (E, E + sec(1), E + sec(100000)):
        r = schedule(t).json()
        assert r["live"] == [] and r["upcoming"] == [], t


def test_microsecond_now_is_live(schedule, sched_env):
    b = sched_env(100, duration=90)
    r = schedule(b["starts_at"] + timedelta(milliseconds=500)).json()
    assert ids(r["live"]) == [b["id"]]


def test_tz_offset_same_classification(api, sched_env):
    b = sched_env(100, duration=90)
    t = b["starts_at"] + sec(10)
    local = t.astimezone(timezone(timedelta(hours=3)))
    r = api.get("/api/schedule", headers={"X-Test-Now": local.isoformat()}).json()
    assert ids(r["live"]) == [b["id"]]


def test_live_ordered_by_start(schedule, sched_env):
    # created in shuffled order
    b2 = sched_env(20, duration=500)
    b3 = sched_env(30, duration=500)
    b1 = sched_env(10, duration=500)
    r = schedule(T0 + sec(40)).json()
    assert ids(r["live"]) == [b1["id"], b2["id"], b3["id"]]


def test_upcoming_ordered_by_start(schedule, sched_env):
    b3 = sched_env(300)
    b1 = sched_env(100)
    b2 = sched_env(200)
    assert ids(schedule().json()["upcoming"]) == [b1["id"], b2["id"], b3["id"]]


def test_window_inclusive_at_1200(schedule, sched_env):
    inside = sched_env(1200)
    r = schedule().json()
    assert ids(r["upcoming"]) == [inside["id"]]


def test_window_exclusive_at_1201_when_3_inside(schedule, sched_env):
    a, b, c = sched_env(60), sched_env(120), sched_env(180)
    beyond = sched_env(1201)
    r = schedule().json()
    assert ids(r["upcoming"]) == [a["id"], b["id"], c["id"]]
    assert beyond["id"] not in ids(r["upcoming"])


def test_fill_to_three_with_one_inside(schedule, sched_env):
    inside = sched_env(300)
    beyond = [sched_env(o) for o in (1500, 1800, 2400, 3000, 3600)]
    r = schedule().json()
    assert ids(r["upcoming"]) == [inside["id"], beyond[0]["id"], beyond[1]["id"]]


def test_fill_to_three_with_zero_inside(schedule, sched_env):
    beyond = [sched_env(o) for o in (4000, 1500, 1800, 2400, 3000)]
    r = schedule().json()
    expected = sorted(beyond, key=lambda b: b["starts_at"])[:3]
    assert ids(r["upcoming"]) == ids(expected)


def test_more_than_three_inside_all_returned(schedule, sched_env):
    inside = [sched_env(o) for o in (60, 120, 180, 240, 300)]
    assert ids(schedule().json()["upcoming"]) == ids(inside)


def test_exactly_three_inside_plus_beyond(schedule, sched_env):
    inside = [sched_env(o) for o in (60, 120, 180)]
    sched_env(1500), sched_env(1800)
    assert ids(schedule().json()["upcoming"]) == ids(inside)


def test_fewer_than_three_exist(schedule, sched_env):
    a, b = sched_env(60), sched_env(5000)
    assert ids(schedule().json()["upcoming"]) == [a["id"], b["id"]]


def test_finished_excluded_live_does_not_count_toward_three(schedule, sched_env):
    fin = sched_env(-30, duration=10)  # in_past boundary ok (>= now-60)
    live = sched_env(-10, duration=500)
    up = [sched_env(o) for o in (100, 200)]
    far = sched_env(5000)
    r = schedule().json()
    assert ids(r["live"]) == [live["id"]]
    assert fin["id"] not in ids(r["live"]) + ids(r["upcoming"])
    assert ids(r["upcoming"]) == ids(up) + [far["id"]]  # live is not one of the 3


def test_broadcast_shape(schedule, sched_env):
    b = sched_env(100, duration=90, price=1234)
    item = schedule().json()["upcoming"][0]
    assert set(item) == BC_KEYS
    assert set(item["match"]) == MATCH_KEYS
    assert item["match"]["id"] == b["match"]["id"] and item["match"]["duration_s"] == 90
    assert item["price_cents"] == 1234 == item["match"]["price_cents"]
    assert parse(item["ends_at"]) - parse(item["starts_at"]) == sec(90)
    assert parse(item["starts_at"]).utcoffset() == timedelta(0)
    assert item["has_ticket"] is False


def test_has_ticket_anonymous_false(schedule, sched_env, make_user, purchase):
    b = sched_env(100)
    u = make_user()
    assert purchase(u, b["id"]).status_code == 201
    assert schedule().json()["upcoming"][0]["has_ticket"] is False


def test_has_ticket_per_user_and_live_upcoming(schedule, sched_env, make_user, purchase):
    live = sched_env(-10, duration=500)
    up = sched_env(100)
    u1, u2 = make_user(), make_user()
    assert schedule(user=u1).json()["upcoming"][0]["has_ticket"] is False
    assert purchase(u1, up["id"]).status_code == 201
    assert purchase(u1, live["id"]).status_code == 201
    r1 = schedule(user=u1).json()
    assert r1["live"][0]["has_ticket"] is True and r1["upcoming"][0]["has_ticket"] is True
    r2 = schedule(user=u2).json()
    assert r2["live"][0]["has_ticket"] is False and r2["upcoming"][0]["has_ticket"] is False


def test_has_ticket_only_for_bought_one(schedule, sched_env, make_user, purchase):
    b1, b2 = sched_env(100), sched_env(200)
    u = make_user()
    purchase(u, b1["id"])
    got = {x["id"]: x["has_ticket"] for x in schedule(user=u).json()["upcoming"]}
    assert got == {b1["id"]: True, b2["id"]: False}


def test_invalid_token_is_401(api):
    for h in ({"Authorization": "Bearer garbage"}, {"Authorization": "Bearer a.b.c"}):
        assert api.get("/api/schedule", headers={**h, **at(T0)}).status_code == 401


def test_expired_token_is_401(api, make_user):
    import time
    import helpers as H
    u = make_user()
    h, p, _ = H.jwt_parts(u.token)
    p = {**p, "exp": int(time.time()) - 3600}
    tok = H.forge_jwt(h, p, secret=H.JWT_SECRET)
    assert api.get("/api/schedule", headers={**bearer(tok), **at(T0)}).status_code == 401


def test_same_start_both_present(schedule, make_match, make_broadcast):
    m = make_match(duration_s=30)
    a = make_broadcast(m, T0 + sec(100))
    b = make_broadcast(m, T0 + sec(100))
    assert set(ids(schedule().json()["upcoming"])) == {a["id"], b["id"]}


def test_far_future_only_via_fill(schedule, sched_env, make_match, make_broadcast):
    m = make_match(duration_s=30)
    far = make_broadcast(m, T0 + timedelta(days=365 * 70))
    assert ids(schedule().json()["upcoming"]) == [far["id"]]
