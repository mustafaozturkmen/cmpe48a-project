from concurrent.futures import ThreadPoolExecutor

import pytest

from helpers import T0, at, merge, parse, sec

TICKET_KEYS = {"id", "broadcast_id", "price_cents", "created_at", "refunded_at", "refund_cents"}  # v2 (spec 15.1)
CARD = "4242424242424242"


@pytest.fixture
def bc(make_match, make_broadcast):
    """A broadcast S=T0+100, D=90, price 777."""
    m = make_match(duration_s=90, price_cents=777)
    b = make_broadcast(m, T0 + sec(100))
    b["match"] = m
    return b


def test_buy_requires_auth(api, bc):
    assert api.post(f"/api/broadcasts/{bc['id']}/purchase", json={"card_number": CARD}).status_code == 401


def test_buy_scheduled_ok_shape_and_price(purchase, make_user, bc):
    u = make_user()
    r = purchase(u, bc["id"])
    assert r.status_code == 201
    t = r.json()
    assert set(t) == TICKET_KEYS
    assert t["broadcast_id"] == bc["id"] and t["price_cents"] == 777
    parse(t["created_at"])


def test_ticket_created_at_uses_effective_now(purchase, make_user, bc):
    u = make_user()
    t = purchase(u, bc["id"], now=T0 + sec(5)).json()
    assert parse(t["created_at"]) == T0 + sec(5)


@pytest.mark.parametrize("off,code", [(100, 201), (140, 201), (189, 201), (190, 410), (191, 410), (9999, 410)])
def test_buy_time_boundaries(purchase, make_user, bc, off, code):
    r = purchase(make_user(), bc["id"], now=T0 + sec(off))
    assert r.status_code == code
    if code == 410:
        assert r.json()["detail"] == "broadcast_finished"


def test_duplicate_purchase(purchase, make_user, bc):
    u = make_user()
    assert purchase(u, bc["id"]).status_code == 201
    r = purchase(u, bc["id"])
    assert r.status_code == 409 and r.json()["detail"] == "already_owned"


def test_two_users_same_broadcast(purchase, make_user, bc):
    assert purchase(make_user(), bc["id"]).status_code == 201
    assert purchase(make_user(), bc["id"]).status_code == 201


def test_same_user_two_broadcasts(purchase, make_user, make_match, make_broadcast):
    m = make_match(duration_s=30)
    a, b = make_broadcast(m, T0 + sec(100)), make_broadcast(m, T0 + sec(200))
    u = make_user()
    assert purchase(u, a["id"]).status_code == 201
    assert purchase(u, b["id"]).status_code == 201


def test_unknown_broadcast(purchase, make_user):
    r = purchase(make_user(), 999999)
    assert r.status_code == 404 and "detail" in r.json()


@pytest.mark.parametrize("card,code", [
    ("123456789012", 201), ("12345678901", 422), ("1" * 19, 201), ("1" * 20, 422),
    ("4242 4242 4242 4242", 201), ("1234 5678 901", 422), (" 1234 5678 9012 ", 201),
    ("424242424242424a", 422), ("abcdefghijklm", 422), ("4242-4242-4242-4242", 422),
    ("", 422), ("            ", 422), ("+424242424242", 422), ("4242424242.424", 422),
    ("４２４２４２４２４２４２４２４２", 422), ("4242\t4242\t4242\t4242", 422),
])
def test_card_validation(purchase, make_user, bc, card, code):
    assert purchase(make_user(), bc["id"], card=card).status_code == code


@pytest.mark.parametrize("body", [{}, {"card_number": None}, {"other": "x"}, [], "x"])
def test_card_missing_or_null(api, make_user, bc, body):
    r = api.post(f"/api/broadcasts/{bc['id']}/purchase", json=body, headers=make_user().h)
    assert r.status_code == 422


def test_invalid_card_does_not_create_ticket(purchase, make_user, bc, api):
    u = make_user()
    assert purchase(u, bc["id"], card="123").status_code == 422
    assert api.get("/api/me/tickets", headers=u.h).json() == []
    assert purchase(u, bc["id"]).status_code == 201


def test_failed_purchase_410_creates_nothing(purchase, make_user, bc, api):
    u = make_user()
    assert purchase(u, bc["id"], now=T0 + sec(500)).status_code == 410
    assert api.get("/api/me/tickets", headers=u.h).json() == []


# ---- order of checks (C8): 401 -> 422 -> 404 -> 410 -> 409 ----
def test_order_422_before_404(purchase, make_user):
    assert purchase(make_user(), 999999, card="1").status_code == 422


def test_order_422_before_410(purchase, make_user, bc):
    assert purchase(make_user(), bc["id"], now=T0 + sec(500), card="1").status_code == 422


def test_order_401_before_422(api, bc):
    r = api.post(f"/api/broadcasts/{bc['id']}/purchase", json={"card_number": "1"})
    assert r.status_code == 401


def test_order_410_before_409(purchase, make_user, bc):
    u = make_user()
    assert purchase(u, bc["id"]).status_code == 201
    r = purchase(u, bc["id"], now=T0 + sec(500))
    assert r.status_code == 410


def test_ticket_response_has_no_card(purchase, make_user, bc, api):
    u = make_user()
    body = purchase(u, bc["id"]).text + api.get("/api/me/tickets", headers=u.h).text
    assert CARD not in body and "card" not in body


def test_price_snapshot_survives_reupload(purchase, make_user, make_match, bc, api):
    make_match(slug=bc["match"]["slug"], duration_s=90, price_cents=1)
    t = purchase(make_user(), bc["id"]).json()
    assert t["price_cents"] == 777  # copied from the broadcast, not the live match


@pytest.mark.slow
def test_race_double_purchase(api, make_user, bc):
    u = make_user()

    def go(_):
        return api.post(f"/api/broadcasts/{bc['id']}/purchase", json={"card_number": CARD},
                        headers=merge(u.h, at(T0))).status_code
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(go, range(8)))
    assert codes.count(201) == 1 and codes.count(409) == 7, codes
    assert len(api.get("/api/me/tickets", headers=u.h).json()) == 1


@pytest.mark.slow
def test_race_distinct_users_all_succeed(api, make_user, bc):
    users = [make_user() for _ in range(4)]

    def go(u):
        return api.post(f"/api/broadcasts/{bc['id']}/purchase", json={"card_number": CARD},
                        headers=merge(u.h, at(T0))).status_code
    with ThreadPoolExecutor(4) as ex:
        assert list(ex.map(go, users)) == [201] * 4


# ---- /api/me/tickets ----
def test_tickets_requires_auth(api):
    assert api.get("/api/me/tickets").status_code == 401


def test_tickets_empty(api, make_user):
    r = api.get("/api/me/tickets", headers=make_user().h)
    assert r.status_code == 200 and r.json() == []


def test_tickets_shape_and_status(api, make_user, purchase, bc):
    u = make_user()
    purchase(u, bc["id"])
    r = api.get("/api/me/tickets", headers={**u.h, **at(T0)}).json()
    assert len(r) == 1 and set(r[0]) == {"ticket", "broadcast"}
    assert set(r[0]["ticket"]) == TICKET_KEYS
    assert r[0]["broadcast"]["id"] == bc["id"] and r[0]["broadcast"]["has_ticket"] is True
    assert r[0]["broadcast"]["status"] == "scheduled"


@pytest.mark.parametrize("off,status", [(0, "scheduled"), (100, "live"), (189, "live"), (190, "finished")])
def test_tickets_status_follows_now(api, make_user, purchase, bc, off, status):
    u = make_user()
    purchase(u, bc["id"])
    r = api.get("/api/me/tickets", headers={**u.h, **at(T0 + sec(off))}).json()
    assert r[0]["broadcast"]["status"] == status  # finished tickets are still listed


def test_tickets_newest_first_and_only_own(api, make_user, purchase, make_match, make_broadcast):
    m = make_match(duration_s=30)
    b1, b2, b3 = (make_broadcast(m, T0 + sec(o)) for o in (100, 200, 300))
    u, other = make_user(), make_user()
    purchase(u, b2["id"], now=T0 + sec(1))
    purchase(u, b1["id"], now=T0 + sec(2))
    purchase(u, b3["id"], now=T0 + sec(3))
    purchase(other, b1["id"], now=T0 + sec(4))
    got = [x["broadcast"]["id"] for x in api.get("/api/me/tickets", headers=u.h).json()]
    assert got == [b3["id"], b1["id"], b2["id"]]
    assert len(api.get("/api/me/tickets", headers=other.h).json()) == 1
