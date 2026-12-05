"""v2 §15.2: late-join price (black-box, written from docs/backend-spec.md §15)."""
from fractions import Fraction
from math import floor

import pytest

from helpers import INTERNAL, T0, at, merge, sec


def expected(price, elapsed, duration):
    return floor(price * max(Fraction(1, 2), 1 - Fraction(elapsed) / duration))


@pytest.fixture
def mk(make_match, make_broadcast):
    def _mk(price=500, duration=90):
        m = make_match(duration_s=duration, price_cents=price)
        b = make_broadcast(m, T0 + sec(100))
        b["match"] = m
        return b
    return _mk


def in_schedule(schedule, bid, now):
    j = schedule(now).json()
    for b in j["live"] + j["upcoming"]:
        if b["id"] == bid:
            return b
    raise AssertionError(f"broadcast {bid} not in schedule at {now}")


def my_item(api, user, bid, now):
    r = api.get("/api/me/tickets", headers=merge(user.h, at(now)))
    assert r.status_code == 200, r.text
    return next(it for it in r.json() if it["broadcast"]["id"] == bid)


def test_formula_sanity():
    assert expected(500, 0, 90) == 500
    assert expected(500, 18, 90) == 400
    assert expected(500, 45, 90) == 250
    assert expected(999, 7, 90) == 921
    assert expected(333, 89, 90) == 166


def test_scheduled_full_price(schedule, mk):
    b = mk(price=777)
    j = in_schedule(schedule, b["id"], T0)
    assert j["status"] == "scheduled"
    assert j["current_price_cents"] == 777 and j["price_cents"] == 777


@pytest.mark.parametrize("price,duration,el", [
    (500, 90, 0), (500, 90, 1), (500, 90, 9), (500, 90, 18), (999, 90, 7), (999, 90, 10),
    (500, 90, 44), (500, 90, 45), (500, 90, 46), (500, 90, 89), (333, 90, 89), (1001, 100, 33),
    (7, 90, 30), (12345, 3600, 1234), (12345, 3600, 3599)])
def test_live_price_formula_in_schedule(schedule, mk, price, duration, el):
    b = mk(price=price, duration=duration)
    j = in_schedule(schedule, b["id"], b["starts_at"] + sec(el))
    assert j["status"] == "live"
    assert j["current_price_cents"] == expected(price, el, duration), (price, duration, el)
    assert j["price_cents"] == price


def test_fractional_elapsed_floor(schedule, mk):
    b = mk(price=1000, duration=100)
    # elapsed 10.5 s -> 1000 * 0.895 = 895
    j = in_schedule(schedule, b["id"], b["starts_at"] + sec(10.5))
    assert j["current_price_cents"] == 895


@pytest.mark.parametrize("el", [0, 9, 30, 45, 80])
def test_purchase_charges_current_price(purchase, make_user, mk, el):
    b = mk(price=500, duration=90)
    r = purchase(make_user(), b["id"], now=b["starts_at"] + sec(el))
    assert r.status_code == 201, r.text
    assert r.json()["price_cents"] == expected(500, el, 90)


def test_purchase_scheduled_full_price(purchase, make_user, mk):
    b = mk(price=650)
    r = purchase(make_user(), b["id"], now=T0)
    assert r.status_code == 201 and r.json()["price_cents"] == 650


def test_ticket_keeps_paid_price_and_broadcast_full_price(api, purchase, make_user, mk):
    b = mk(price=500)
    u = make_user()
    purchase(u, b["id"], now=b["starts_at"] + sec(30))
    it = my_item(api, u, b["id"], b["starts_at"] + sec(60))
    assert it["ticket"]["price_cents"] == expected(500, 30, 90)
    assert it["broadcast"]["price_cents"] == 500
    assert it["broadcast"]["current_price_cents"] == expected(500, 60, 90)


def test_finished_current_price_null(api, purchase, make_user, mk):
    b = mk()
    u = make_user()
    purchase(u, b["id"], now=T0)
    it = my_item(api, u, b["id"], b["starts_at"] + sec(90))
    assert it["broadcast"]["status"] == "finished"
    assert it["broadcast"]["current_price_cents"] is None
    assert it["broadcast"]["price_cents"] == 500


def test_interrupted_current_price_null(api, purchase, make_user, mk):
    b = mk()
    u = make_user()
    purchase(u, b["id"], now=T0)
    r = api.post(f"/api/internal/broadcasts/{b['id']}/interrupted",
                 headers=merge(INTERNAL, at(b["starts_at"] + sec(10))))
    assert r.status_code == 200
    it = my_item(api, u, b["id"], b["starts_at"] + sec(20))
    assert it["broadcast"]["current_price_cents"] is None


def test_start_now_broadcast_has_current_price(start_now, make_match):
    make_match(price_cents=800)
    r = start_now(T0)
    assert r.status_code == 201
    b = r.json()["created"][0]
    assert b["current_price_cents"] == 800
