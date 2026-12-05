import pytest

from helpers import T0, at, INTERNAL, merge, sec

MATCH_KEYS = {"id", "slug", "title", "home_team", "away_team", "home_color", "away_color",
              "competition", "duration_s", "price_cents"}


def test_matches_empty(api):
    r = api.get("/api/matches")
    assert r.status_code == 200 and r.json() == []


def test_matches_list_shape_and_order(api, make_match):
    a, b, c = make_match(), make_match(), make_match()
    r = api.get("/api/matches")
    assert r.status_code == 200
    lst = r.json()
    ids = [m["id"] for m in lst]
    assert ids == sorted(ids) and set(ids) == {a["id"], b["id"], c["id"]}
    assert len(lst) == 3
    for m in lst:
        assert set(m) == MATCH_KEYS


def test_matches_order_stable_after_reupload(api, make_match):
    a, b = make_match(), make_match()
    make_match(slug=a["slug"], title="changed")
    ids = [m["id"] for m in api.get("/api/matches").json()]
    assert ids == sorted(ids) and set(ids) == {a["id"], b["id"]}


def test_match_by_id_equals_list_item(api, make_match):
    m = make_match(duration_s=123, price_cents=777)
    r = api.get(f"/api/matches/{m['id']}")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == MATCH_KEYS
    assert body == next(x for x in api.get("/api/matches").json() if x["id"] == m["id"])
    assert body["duration_s"] == 123 and body["price_cents"] == 777 and body["slug"] == m["slug"]


def test_match_unknown_404(api):
    r = api.get("/api/matches/999999")
    assert r.status_code == 404 and "detail" in r.json()


def test_match_reupload_updates_fields_keeps_id(api, make_match):
    m = make_match(title="Old", price_cents=100)
    make_match(slug=m["slug"], title="New", price_cents=250, duration_s=120)
    lst = api.get("/api/matches").json()
    assert len(lst) == 1
    assert lst[0]["id"] == m["id"] and lst[0]["title"] == "New"
    assert lst[0]["price_cents"] == 250 and lst[0]["duration_s"] == 120


def test_catalog_public_no_auth(api, make_match):
    m = make_match()
    assert api.get("/api/matches").status_code == 200
    assert api.get(f"/api/matches/{m['id']}").status_code == 200


# ---- path id robustness (C5): never 500 ---------------------------------------
BAD_IDS = ["abc", "1.5", "1e3", "0", "-1", str(2**31), str(2**31 - 1 + 5), str(2**63), str(2**63 - 1), str(10**30)]


@pytest.mark.parametrize("bad", BAD_IDS)
def test_match_bad_ids_not_500(api, bad):
    r = api.get(f"/api/matches/{bad}")
    assert r.status_code in (404, 422), (bad, r.status_code)


@pytest.mark.parametrize("bad", [str(2**31), str(2**63), str(10**30)])
def test_huge_ids_are_404_on_every_route(api, stats_client, bad):
    hdrs = merge(INTERNAL, at(T0))
    assert api.get(f"/api/matches/{bad}").status_code == 404
    assert stats_client.get(f"/stats/broadcasts/{bad}", headers=at(T0)).status_code == 404
    assert api.post(f"/api/internal/broadcasts/{bad}/started", headers=hdrs).status_code == 404
    assert api.post(f"/api/internal/broadcasts/{bad}/finished", headers=hdrs).status_code == 404


@pytest.mark.parametrize("bad", ["abc", "1.5", "0", "-5", str(2**31), str(2**63), str(10**30)])
def test_user_routes_bad_ids_not_500(api, make_user, bad):
    u = make_user()
    r1 = api.post(f"/api/broadcasts/{bad}/purchase", json={"card_number": "4242424242424242"}, headers=u.h)
    r2 = api.post(f"/api/watch/{bad}/token", headers=u.h)
    assert r1.status_code in (404, 422) and r2.status_code in (404, 422)


@pytest.mark.parametrize("bad", ["abc", "1.5", str(2**63)])
def test_stats_and_internal_bad_ids_not_500(api, stats_client, bad):
    assert stats_client.get(f"/stats/broadcasts/{bad}").status_code in (404, 422)
    r = api.post(f"/api/internal/broadcasts/{bad}/started", headers=INTERNAL)
    assert r.status_code in (404, 422)


# ---- error body conventions -----------------------------------------------------
def test_unknown_route_json_404(api):
    r = api.get("/api/definitely-not-a-route")
    assert r.status_code == 404 and "detail" in r.json()


def test_wrong_method_405_json(api):
    r = api.get("/api/auth/register")
    assert r.status_code == 405 and "detail" in r.json()


@pytest.mark.parametrize("path,body", [
    ("/api/auth/register", b""), ("/api/auth/login", b"[]"), ("/api/internal/match-ready", b"{}"),
])
def test_malformed_bodies_never_500(api, path, body):
    r = api.post(path, content=body, headers=merge({"Content-Type": "application/json"}, INTERNAL))
    assert 400 <= r.status_code < 500
