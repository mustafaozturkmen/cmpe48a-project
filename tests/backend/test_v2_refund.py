"""v2 §15.1: interrupted broadcasts and refunds (black-box, written from docs/backend-spec.md §15)."""
import pytest

from helpers import INTERNAL, T0, at, merge, parse, sec

S_OFF = 100  # broadcasts start at T0 + 100 s, duration 90 s


@pytest.fixture
def interrupt(api):
    def _i(bid, now, headers=None):
        return api.post(f"/api/internal/broadcasts/{bid}/interrupted",
                        headers=merge(INTERNAL if headers is None else headers, at(now)))
    return _i


@pytest.fixture
def bc(make_match, make_broadcast):
    m = make_match(duration_s=90, price_cents=500)
    b = make_broadcast(m, T0 + sec(S_OFF))
    b["match"] = m
    return b


def S(b, off):
    return b["starts_at"] + sec(off)


def my_tickets(api, user, now):
    r = api.get("/api/me/tickets", headers=merge(user.h, at(now)))
    assert r.status_code == 200, r.text
    return r.json()


# ---- endpoint -----------------------------------------------------------------
def test_interrupted_200_shape(interrupt, bc):
    r = interrupt(bc["id"], S(bc, 30))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["id"] == bc["id"]
    assert parse(j["interrupted_at"]) == S(bc, 30)


def test_interrupted_idempotent_first_wins(interrupt, bc):
    first = interrupt(bc["id"], S(bc, 10))
    second = interrupt(bc["id"], S(bc, 40))
    assert first.status_code == 200 and second.status_code == 200, second.text
    assert parse(second.json()["interrupted_at"]) == S(bc, 10)


def test_interrupted_idempotent_after_ends_at(interrupt, bc):
    """Already interrupted: a repeat call after ends_at is still idempotent (first wins) or 409; never moves it."""
    interrupt(bc["id"], S(bc, 10))
    r = interrupt(bc["id"], S(bc, 200))
    assert r.status_code in (200, 409), r.text
    if r.status_code == 200:
        assert parse(r.json()["interrupted_at"]) == S(bc, 10)


def test_interrupted_unknown_404(interrupt):
    r = interrupt(999999, T0)
    assert r.status_code == 404


def test_interrupted_after_end_409(interrupt, bc):
    r = interrupt(bc["id"], S(bc, 500))
    assert r.status_code == 409 and r.json()["detail"] == "broadcast_finished"


def test_interrupted_exactly_at_end_409(interrupt, bc):
    r = interrupt(bc["id"], S(bc, 90))
    assert r.status_code == 409 and r.json()["detail"] == "broadcast_finished"


def test_interrupted_just_before_end_200(interrupt, bc):
    assert interrupt(bc["id"], S(bc, 89)).status_code == 200


def test_interrupted_before_start_200(interrupt, bc):
    assert interrupt(bc["id"], S(bc, -50)).status_code == 200


@pytest.mark.parametrize("hdr", [{}, {"X-Internal-Secret": "wrong"}])
def test_interrupted_auth_401(interrupt, bc, hdr):
    assert interrupt(bc["id"], S(bc, 10), headers=hdr).status_code == 401


def test_interrupted_auth_checked_before_404(interrupt):
    assert interrupt(999999, T0, headers={}).status_code == 401


# ---- status -------------------------------------------------------------------
@pytest.mark.parametrize("look", [-50, 20, 60, 89, 90, 1000])
def test_status_interrupted_precedence(api, interrupt, make_user, purchase, bc, look):
    u = make_user()
    assert purchase(u, bc["id"], now=T0).status_code == 201
    when = S(bc, -60) if look < 0 else S(bc, 15)
    assert interrupt(bc["id"], when).status_code == 200
    items = my_tickets(api, u, S(bc, look))
    assert items[0]["broadcast"]["status"] == "interrupted"


def test_schedule_excludes_interrupted(schedule, interrupt, make_match, make_broadcast):
    m = make_match()
    live = make_broadcast(m, T0)
    up = make_broadcast(make_match(), T0 + sec(300))
    other = make_broadcast(make_match(), T0 + sec(30))
    assert interrupt(live["id"], T0 + sec(10)).status_code == 200
    assert interrupt(up["id"], T0 + sec(10)).status_code == 200
    j = schedule(T0 + sec(20)).json()
    ids = [b["id"] for b in j["live"]] + [b["id"] for b in j["upcoming"]]
    assert live["id"] not in ids and up["id"] not in ids
    assert other["id"] in ids


# ---- 410 broadcast_interrupted ---------------------------------------------------
def test_purchase_interrupted_410(interrupt, make_user, purchase, bc):
    interrupt(bc["id"], S(bc, 10))
    r = purchase(make_user(), bc["id"], now=S(bc, 20))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_interrupted"


def test_purchase_interrupted_before_start_410(interrupt, make_user, purchase, bc):
    interrupt(bc["id"], S(bc, -50))
    r = purchase(make_user(), bc["id"], now=S(bc, -40))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_interrupted"


def test_purchase_interrupted_beats_finished(interrupt, make_user, purchase, bc):
    interrupt(bc["id"], S(bc, 10))
    r = purchase(make_user(), bc["id"], now=S(bc, 500))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_interrupted"


def test_purchase_interrupted_beats_already_owned(interrupt, make_user, purchase, bc):
    u = make_user()
    assert purchase(u, bc["id"], now=T0).status_code == 201
    interrupt(bc["id"], S(bc, 10))
    r = purchase(u, bc["id"], now=S(bc, 20))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_interrupted"


def test_watch_interrupted_410(interrupt, make_user, purchase, watch, bc):
    u = make_user()
    purchase(u, bc["id"], now=T0)
    assert watch(u, bc["id"], now=S(bc, 5)).status_code == 200
    interrupt(bc["id"], S(bc, 10))
    r = watch(u, bc["id"], now=S(bc, 20))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_interrupted"


def test_watch_interrupted_beats_finished(interrupt, make_user, purchase, watch, bc):
    u = make_user()
    purchase(u, bc["id"], now=T0)
    interrupt(bc["id"], S(bc, 10))
    r = watch(u, bc["id"], now=S(bc, 500))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_interrupted"


def test_watch_interrupted_beats_no_ticket(interrupt, make_user, watch, bc):
    interrupt(bc["id"], S(bc, 10))
    r = watch(make_user(), bc["id"], now=S(bc, 20))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_interrupted"


def test_watch_interrupted_beats_not_started(interrupt, make_user, purchase, watch, bc):
    u = make_user()
    purchase(u, bc["id"], now=T0)
    interrupt(bc["id"], S(bc, -50))
    r = watch(u, bc["id"], now=S(bc, -45))
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_interrupted"


def test_watch_unknown_still_404(watch, make_user):
    assert watch(make_user(), 999999, now=T0).status_code == 404


# ---- refunds --------------------------------------------------------------------
def test_all_tickets_refunded_with_paid_price(api, interrupt, make_user, purchase, bc):
    u1, u2, u3 = make_user(), make_user(), make_user()
    paid = {}
    for u, when in ((u1, T0), (u2, S(bc, 0)), (u3, S(bc, 30))):
        r = purchase(u, bc["id"], now=when)
        assert r.status_code == 201, r.text
        paid[u.id] = r.json()["price_cents"]
    assert interrupt(bc["id"], S(bc, 40)).status_code == 200
    for u in (u1, u2, u3):
        t = my_tickets(api, u, S(bc, 50))[0]["ticket"]
        assert t["refunded_at"] is not None, t
        assert parse(t["refunded_at"]) >= S(bc, 40) - sec(1)
        assert t["refund_cents"] == paid[u.id] == t["price_cents"]


def test_refund_cents_late_join_price(api, interrupt, make_user, purchase, bc):
    u = make_user()
    r = purchase(u, bc["id"], now=S(bc, 18))  # 500 * (1 - 18/90) = 400
    assert r.status_code == 201 and r.json()["price_cents"] == 400
    interrupt(bc["id"], S(bc, 20))
    t = my_tickets(api, u, S(bc, 21))[0]["ticket"]
    assert t["refund_cents"] == 400


def test_no_refund_without_interruption(api, make_user, purchase, bc):
    u = make_user()
    purchase(u, bc["id"], now=T0)
    t = my_tickets(api, u, S(bc, 500))[0]["ticket"]
    assert t["refunded_at"] is None and t["refund_cents"] is None


def test_refund_only_interrupted_broadcast(api, interrupt, make_user, purchase, make_match, make_broadcast, bc):
    other = make_broadcast(make_match(), T0 + sec(S_OFF))
    u = make_user()
    purchase(u, bc["id"], now=T0)
    purchase(u, other["id"], now=T0)
    interrupt(bc["id"], S(bc, 10))
    items = {it["broadcast"]["id"]: it["ticket"] for it in my_tickets(api, u, S(bc, 20))}
    assert items[bc["id"]]["refund_cents"] == 500
    assert items[other["id"]]["refund_cents"] is None and items[other["id"]]["refunded_at"] is None


def test_refund_idempotent_on_repeat(api, interrupt, make_user, purchase, bc):
    u = make_user()
    purchase(u, bc["id"], now=T0)
    interrupt(bc["id"], S(bc, 10))
    t1 = my_tickets(api, u, S(bc, 11))[0]["ticket"]
    interrupt(bc["id"], S(bc, 30))
    t2 = my_tickets(api, u, S(bc, 31))[0]["ticket"]
    assert t1["refunded_at"] == t2["refunded_at"] and t2["refund_cents"] == 500


# ---- scheduler: effective end ------------------------------------------------------
def test_state_reports_interrupted_at_as_ends_at(interrupt, state, bc):
    interrupt(bc["id"], S(bc, 25))
    j = state(S(bc, 30))
    row = next(b for b in j["broadcasts"] if b["id"] == bc["id"])
    assert parse(row["ends_at"]) == S(bc, 25)


def test_state_uninterrupted_unchanged(state, bc):
    row = next(b for b in state(S(bc, 30))["broadcasts"] if b["id"] == bc["id"])
    assert parse(row["ends_at"]) == bc["ends_at"]


def _three(make_match, make_broadcast):
    return [make_broadcast(make_match(), T0 + sec(S_OFF)) for _ in range(3)]


def test_extend_capacity_freed_after_interruption(interrupt, extend, make_match, make_broadcast):
    bs = _three(make_match, make_broadcast)
    m = make_match()
    now = T0 + sec(120)
    # control: without the interruption the 4th overlapping one is rejected
    r = extend([(m["id"], T0 + sec(130))], now=now)
    assert r.json()["rejected"] and r.json()["rejected"][0]["reason"] == "over_capacity"
    assert interrupt(bs[0]["id"], now).status_code == 200
    r = extend([(m["id"], T0 + sec(130))], now=now)
    assert r.status_code == 200 and r.json()["rejected"] == [], r.text


def test_extend_capacity_counts_until_interrupted_at(interrupt, extend, make_match, make_broadcast):
    bs = _three(make_match, make_broadcast)
    now = T0 + sec(120)
    assert interrupt(bs[0]["id"], now).status_code == 200
    m = make_match()
    # interval 90..180 overlaps the interrupted one's effective interval 100..120 -> 4 at t=110
    r = extend([(m["id"], T0 + sec(90))], now=now)
    assert r.status_code == 200
    assert r.json()["rejected"] and r.json()["rejected"][0]["reason"] == "over_capacity", r.text


def test_schedule_upcoming_refills_to_three_without_interrupted(schedule, interrupt, make_match, make_broadcast):
    # all start > now + 20 min, so upcoming is "next 3"; interrupting the first must pull in the 4th
    bs = [make_broadcast(make_match(), T0 + sec(3600 + 200 * i)) for i in range(4)]
    assert interrupt(bs[0]["id"], T0).status_code == 200
    ids = [b["id"] for b in schedule(T0 + sec(10)).json()["upcoming"]]
    assert ids == [b["id"] for b in bs[1:]]


def test_refunded_at_is_interruption_time(api, interrupt, make_user, purchase, bc):
    u = make_user()
    purchase(u, bc["id"], now=T0)
    interrupt(bc["id"], S(bc, 33))
    t = my_tickets(api, u, S(bc, 40))[0]["ticket"]
    assert abs((parse(t["refunded_at"]) - S(bc, 33)).total_seconds()) <= 1
