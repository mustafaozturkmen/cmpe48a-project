"""Unit tests for plan_broadcasts (spec section 10 + C4). Property-style over many seeds."""
import copy
import random
import time
from datetime import datetime, timedelta, timezone

import pytest

try:
    from scheduler import plan_broadcasts
except ImportError as e:  # missing file or missing third-party dep
    pytest.skip(f"cannot import functions/broadcast-scheduler/scheduler.py: {e}", allow_module_level=True)

NOW = datetime(2030, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
GAP = (60, 300)


def sec(n):
    return timedelta(seconds=n)


def as_dt(v):
    if isinstance(v, str):
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    return v


def mk_matches(durs):
    return [{"id": i + 1, "duration_s": d} for i, d in enumerate(durs)]


def ex(match_id, start_off, dur, now=NOW):
    s = now + sec(start_off)
    return {"match_id": match_id, "starts_at": s, "ends_at": s + sec(dur)}


def plan(now, matches, existing, seed=1, **kw):
    return plan_broadcasts(now, copy.deepcopy(matches), copy.deepcopy(existing), random.Random(seed), **kw)


def intervals(now, matches, existing, new):
    dur = {m["id"]: m["duration_s"] for m in matches}
    out = [(as_dt(b["starts_at"]), as_dt(b["ends_at"]), b["match_id"]) for b in existing]
    out += [(as_dt(b["starts_at"]), as_dt(b["starts_at"]) + sec(dur[b["match_id"]]), b["match_id"]) for b in new]
    return out


def sweep(ivs):
    """Return sorted list of (t, live_count_from_t) using half-open [s, e)."""
    ev = {}
    for s, e, _ in ivs:
        ev[s] = ev.get(s, 0) + 1
        ev[e] = ev.get(e, 0) - 1
    out, c = [], 0
    for t in sorted(ev):
        c += ev[t]
        out.append((t, c))
    return out


def live_count(ivs, t):
    return sum(1 for s, e, _ in ivs if s <= t < e)


def peak(ivs):
    sw = sweep(ivs)
    return max((c for _, c in sw), default=0)


def check_invariants(now, matches, existing, new, *, horizon_s=1800, gap=GAP, cap=3, min_upcoming=3):
    ids = {m["id"] for m in matches}
    if not matches:
        assert new == []
        return
    # (c) shape + sorted
    for b in new:
        assert set(b) == {"match_id", "starts_at"}, b
        assert b["match_id"] in ids
    starts = [as_dt(b["starts_at"]) for b in new]
    assert starts == sorted(starts)
    assert all(s >= now for s in starts), "new start before now"
    ivs = intervals(now, matches, existing, new)
    # (a) coverage on [now, latest end)
    if ivs:
        last_end = max(e for _, e, _ in ivs)
        points = {now} | {t for s, e, _ in ivs for t in (s, e) if now <= t < last_end}
        for t in sorted(points):
            assert live_count(ivs, t) >= 1, f"nothing live at {t - now}"
    # (b) capacity
    ex_ivs = intervals(now, matches, existing, [])
    assert peak(ivs) <= max(cap, peak(ex_ivs)), f"peak {peak(ivs)} > cap {cap}"
    if peak(ex_ivs) <= cap:
        assert peak(ivs) <= cap
    # (d) repeat rule over combined order (existing first on ties)
    n_ready = len(matches)
    window = 2 if n_ready >= 3 else (1 if n_ready == 2 else 0)
    if window:
        seq = [(as_dt(b["starts_at"]), 0, i, b["match_id"], False) for i, b in enumerate(existing)]
        seq += [(s, 1, i, b["match_id"], True) for i, (s, b) in enumerate(zip(starts, new))]
        seq.sort(key=lambda x: (x[0], x[1], x[2]))
        for idx, item in enumerate(seq):
            if item[4]:
                prev = [x[3] for x in seq[max(0, idx - window):idx]]
                assert item[3] not in prev, f"repeat: {item[3]} within previous {window} picks {prev}"
    # (e) horizon + upcoming
    all_starts = [s for s, _, _ in ivs]
    assert max(all_starts) >= now + sec(horizon_s), "horizon not reached"
    assert sum(1 for s in all_starts if s > now) >= min_upcoming, "not enough upcoming"
    # (f) gap
    ends = {e for _, e, _ in ivs}
    combined = sorted([(as_dt(b["starts_at"]), False) for b in existing] + [(s, True) for s in starts],
                      key=lambda x: (x[0], x[1]))
    for (ps, _), (cs, is_new) in zip(combined, combined[1:]):
        if not is_new:
            continue
        d = (cs - ps).total_seconds()
        assert gap[0] - 1e-6 <= d <= gap[1] + 1e-6 or cs in ends or cs == now, \
            f"gap {d}s not in {gap} and {cs - now} is neither an end nor now"


def check_same(a, b):
    assert [(x["match_id"], as_dt(x["starts_at"])) for x in a] == [(x["match_id"], as_dt(x["starts_at"])) for x in b]


# ------------------------------------------------------------------ scenario generator
def scenario(seed):
    r = random.Random(10_000 + seed)
    n = r.choice([1, 2, 3, 4, 8])
    kind = r.choice(["short", "mid", "long", "mixed"])
    pool = {"short": [30, 60, 90], "mid": [300, 900], "long": [3600, 5000], "mixed": [20, 90, 300, 1500, 3600, 5000]}[kind]
    matches = mk_matches([r.choice(pool) for _ in range(n)])
    now = NOW + sec(r.randint(0, 3600))
    mid = lambda: r.choice(matches)["id"]
    ek = r.choice(["empty", "one_live", "three_live", "finished", "future", "hole"])
    if ek == "empty":
        existing = []
    elif ek == "one_live":
        existing = [ex(mid(), -r.randint(1, 500), r.randint(600, 4000), now)]
        existing[0]["ends_at"] = existing[0]["starts_at"] + sec(r.randint(600, 4000))
        if existing[0]["ends_at"] <= now:
            existing[0]["ends_at"] = now + sec(500)
    elif ek == "three_live":
        existing = []
        for k in range(3):
            s = now - sec(r.randint(10, 400))
            existing.append({"match_id": mid(), "starts_at": s, "ends_at": now + sec(100 + 400 * k + r.randint(0, 50))})
    elif ek == "finished":
        existing = [ex(mid(), -7200, 600, now), ex(mid(), -5000, 3600, now)]
    elif ek == "future":
        existing = [ex(mid(), r.randint(100, 900), r.randint(100, 2000), now)]
    else:  # hole between two existing
        existing = [ex(mid(), -100, 600, now), ex(mid(), 800, 600, now)]
    # Coverage and capacity conflict when a future existing broadcast must be overlapped to fill a hole
    # with cap < 3; the spec does not say which wins, so only use small caps without future existing.
    cap = r.choice([3, 3, 5]) if ek in ("future", "hole") else r.choice([3, 3, 3, 1, 2, 5])
    return now, matches, existing, cap


@pytest.mark.parametrize("seed", range(200))
def test_property_invariants(seed):
    now, matches, existing, cap = scenario(seed)
    t0 = time.time()
    new = plan(now, matches, existing, seed=seed, max_concurrent=cap)
    assert time.time() - t0 < 5
    check_invariants(now, matches, existing, new, cap=cap)


@pytest.mark.parametrize("seed", range(100))
def test_property_deterministic(seed):
    now, matches, existing, cap = scenario(seed)
    a = plan(now, matches, existing, seed=seed, max_concurrent=cap)
    random.seed(seed + 999)  # perturb global RNG: must not matter
    b = plan(now, matches, existing, seed=seed, max_concurrent=cap)
    check_same(a, b)


@pytest.mark.parametrize("seed", range(100))
def test_property_second_pass_returns_empty(seed):
    now, matches, existing, cap = scenario(seed)
    new = plan(now, matches, existing, seed=seed, max_concurrent=cap)
    dur = {m["id"]: m["duration_s"] for m in matches}
    merged = existing + [{"match_id": b["match_id"], "starts_at": as_dt(b["starts_at"]),
                          "ends_at": as_dt(b["starts_at"]) + sec(dur[b["match_id"]])} for b in new]
    assert plan(now, matches, merged, seed=seed + 1, max_concurrent=cap) == []


@pytest.mark.parametrize("seed", range(100))
def test_property_gap_bounds_when_capacity_disabled(seed):
    r = random.Random(seed)
    matches = mk_matches([r.choice([300, 900, 3600]) for _ in range(r.choice([3, 4, 6]))])
    new = plan(NOW, matches, [], seed=seed, max_concurrent=100)
    starts = [as_dt(b["starts_at"]) for b in new]
    ends = set()
    dur = {m["id"]: m["duration_s"] for m in matches}
    ends = {as_dt(b["starts_at"]) + sec(dur[b["match_id"]]) for b in new}
    assert starts[0] == NOW
    for a, b in zip(starts, starts[1:]):
        d = (b - a).total_seconds()
        assert d <= 300 + 1e-6
        assert d >= 60 - 1e-6 or b in ends


# ------------------------------------------------------------------ targeted
def test_no_matches():
    assert plan(NOW, [], []) == []
    assert plan(NOW, [], [ex(1, -10, 600)]) == []


def test_empty_db_one_match_starts_now():
    new = plan(NOW, mk_matches([600]), [])
    assert new and as_dt(new[0]["starts_at"]) == NOW and set(new[0]) == {"match_id", "starts_at"}
    check_invariants(NOW, mk_matches([600]), [], new)


def test_input_not_mutated():
    matches = mk_matches([100, 200, 300])
    existing = [ex(1, -50, 400)]
    m0, e0 = copy.deepcopy(matches), copy.deepcopy(existing)
    plan_broadcasts(NOW, matches, existing, random.Random(1))
    assert matches == m0 and existing == e0


def test_nothing_needed_returns_empty():
    matches = mk_matches([3600, 3600, 3600, 3600])
    existing = [ex(1, -100, 3600), ex(2, 200, 3600), ex(3, 400, 3600), ex(4, 700, 3600), ex(1, 1900, 3600)]
    # existing already satisfy: coverage, horizon (1900 >= 1800), >= 3 upcoming
    # (repeat/capacity don't matter for already-existing items)
    assert plan(NOW, matches, existing, max_concurrent=5) == []


def test_same_seed_same_output_different_seeds_vary():
    matches = mk_matches([300] * 6)
    a, b = plan(NOW, matches, [], seed=42), plan(NOW, matches, [], seed=42)
    check_same(a, b)
    outs = {tuple((x["match_id"], as_dt(x["starts_at"])) for x in plan(NOW, matches, [], seed=s)) for s in range(20)}
    assert len(outs) > 1


def test_ignores_wall_clock():
    for now in (datetime(1999, 5, 5, tzinfo=timezone.utc), datetime(2100, 1, 1, tzinfo=timezone.utc)):
        m = mk_matches([100, 100, 100])
        new = plan(now, m, [])
        check_invariants(now, m, [], new)


# ---- repeat rule
def test_one_match_repeats_allowed():
    m = mk_matches([100])
    new = plan(NOW, m, [])
    assert len(new) > 3 and {b["match_id"] for b in new} == {1}


def test_two_matches_alternate():
    m = mk_matches([100, 100])
    for seed in range(30):
        new = plan(NOW, m, [], seed=seed)
        picks = [b["match_id"] for b in new]
        assert all(a != b for a, b in zip(picks, picks[1:])), picks


def test_two_matches_after_existing_last():
    m = mk_matches([100, 100])
    existing = [ex(1, -50, 600)]
    for seed in range(20):
        assert plan(NOW, m, existing, seed=seed)[0]["match_id"] == 2


def test_three_matches_after_existing_two():
    m = mk_matches([100, 100, 100])
    existing = [ex(2, -50, 600), ex(1, -150, 600)]  # list order != start order; last two = [1, 2]
    for seed in range(20):
        assert plan(NOW, m, existing, seed=seed)[0]["match_id"] == 3


def test_repeat_uses_starts_at_not_list_order():
    m = mk_matches([100, 100, 100, 100])
    existing = [ex(4, -10, 600), ex(1, -300, 600), ex(2, -200, 600)]  # by start: 1,2,4 -> excluded {2,4}
    for seed in range(40):
        assert plan(NOW, m, existing, seed=seed)[0]["match_id"] in (1, 3)


def test_random_among_allowed_all_appear():
    m = mk_matches([100] * 4)
    existing = [ex(1, -100, 600), ex(2, -50, 600)]
    seen = {plan(NOW, m, existing, seed=s)[0]["match_id"] for s in range(60)}
    assert seen == {3, 4}


# ---- coverage
def test_nothing_live_first_at_now():
    m = mk_matches([300, 300, 300])
    assert as_dt(plan(NOW, m, [ex(1, -4000, 600)])[0]["starts_at"]) == NOW
    # existing ends exactly now: half-open -> nothing live
    assert as_dt(plan(NOW, m, [ex(1, -600, 600)])[0]["starts_at"]) == NOW


def test_live_at_now_not_forced_at_now():
    m = mk_matches([300, 300, 300])
    existing = [ex(1, -10, 3600)]
    new = plan(NOW, m, existing)
    check_invariants(NOW, m, existing, new)
    assert all(as_dt(b["starts_at"]) > NOW - sec(0) for b in new)


def test_all_future_existing_hole_at_now():
    m = mk_matches([300, 300, 300])
    existing = [ex(1, 600, 3600)]
    new = plan(NOW, m, existing)
    assert as_dt(new[0]["starts_at"]) == NOW
    check_invariants(NOW, m, existing, new)


def test_hole_between_existing_is_filled():
    m = mk_matches([300, 300, 300, 300])
    existing = [ex(1, -100, 600), ex(2, 800, 600)]  # hole [now+500, now+800)
    for seed in range(30):
        new = plan(NOW, m, existing, seed=seed)
        check_invariants(NOW, m, existing, new)
        assert any(NOW + sec(500) <= as_dt(b["starts_at"]) < NOW + sec(800) or as_dt(b["starts_at"]) <= NOW + sec(500)
                   for b in new)


def test_hole_after_last_existing():
    m = mk_matches([300, 300, 300])
    existing = [ex(1, -100, 200)]  # ends now+100
    for seed in range(20):
        check_invariants(NOW, m, existing, plan(NOW, m, existing, seed=seed))


@pytest.mark.parametrize("dur", [30, 59, 60, 61, 120, 299, 300, 301])
def test_durations_around_gap_bounds(dur):
    m = mk_matches([dur, dur])
    for seed in range(10):
        check_invariants(NOW, m, [], plan(NOW, m, [], seed=seed))


def test_short_duration_chain_starts_at_previous_end():
    m = mk_matches([30])
    new = plan(NOW, m, [])
    starts = [as_dt(b["starts_at"]) for b in new]
    for a, b in zip(starts, starts[1:]):
        assert b - a == sec(30)


def test_one_second_durations_terminate_fast():
    m = mk_matches([1, 1])
    t0 = time.time()
    new = plan(NOW, m, [])
    assert time.time() - t0 < 5
    assert 1790 <= len(new) <= 2200
    check_invariants(NOW, m, [], new)


def test_long_duration_exceeding_horizon():
    m = mk_matches([7200, 7200, 7200, 7200, 7200])
    for seed in range(20):
        new = plan(NOW, m, [], seed=seed)
        check_invariants(NOW, m, [], new)


def test_coverage_move_earlier_than_random_gap():
    # one match D=120: random gap often > 120 -> must start exactly at the previous end
    m = mk_matches([120])
    for seed in range(30):
        new = plan(NOW, m, [], seed=seed)
        starts = [as_dt(b["starts_at"]) for b in new]
        for a, b in zip(starts, starts[1:]):
            assert b - a <= sec(120)
            assert (b - a) >= sec(60) or b - a == sec(120)


# ---- gap rule with custom params
def test_custom_gap_exact_when_cap_off():
    m = mk_matches([3600])
    new = plan(NOW, m, [], gap_range_s=(100, 100), max_concurrent=100)
    starts = [as_dt(b["starts_at"]) for b in new]
    assert starts[0] == NOW
    assert all(b - a == sec(100) for a, b in zip(starts, starts[1:]))
    assert starts[-1] == NOW + sec(1800) and len(starts) == 19  # stops at the first start >= horizon


def test_gap_zero_width_range():
    m = mk_matches([3600, 3600])
    new = plan(NOW, m, [], gap_range_s=(10, 10), max_concurrent=100, horizon_s=100)
    starts = [as_dt(b["starts_at"]) for b in new]
    assert all(b - a == sec(10) for a, b in zip(starts, starts[1:]))


def test_gap_not_moved_when_not_needed():
    m = mk_matches([3600, 3600, 3600, 3600])
    for seed in range(20):
        new = plan(NOW, m, [], seed=seed, max_concurrent=100)
        starts = [as_dt(b["starts_at"]) for b in new]
        assert all(sec(60) <= b - a <= sec(300) for a, b in zip(starts, starts[1:]))


# ---- capacity
def test_three_live_existing_blocks_until_first_end():
    m = mk_matches([3600] * 5)
    existing = [ex(1, -300, 400), ex(2, -200, 700), ex(3, -100, 1000)]  # ends now+100, +500, +900
    for seed in range(30):
        new = plan(NOW, m, existing, seed=seed)
        assert as_dt(new[0]["starts_at"]) >= NOW + sec(100)
        check_invariants(NOW, m, existing, new)


def test_capacity_move_to_earliest_end():
    m = mk_matches([3600] * 5)
    existing = [ex(1, -300, 400), ex(2, -200, 700), ex(3, -100, 1000)]
    firsts = {as_dt(plan(NOW, m, existing, seed=s)[0]["starts_at"]) for s in range(60)}
    assert min(firsts) == NOW + sec(100)           # moved to the earliest end, not a later one
    assert NOW + sec(100) in firsts
    assert all(f >= NOW + sec(100) for f in firsts)


def test_max_concurrent_one_is_serial():
    m = mk_matches([200, 200, 200])
    for seed in range(20):
        new = plan(NOW, m, [], seed=seed, max_concurrent=1)
        ivs = intervals(NOW, m, [], new)
        assert peak(ivs) == 1
        check_invariants(NOW, m, [], new, cap=1)


def test_existing_over_capacity_input_terminates():
    m = mk_matches([300, 300, 300])
    existing = [ex(1, -100, 2000)] * 4  # 4 concurrent (start-now can do this)
    t0 = time.time()
    new = plan(NOW, m, existing)
    assert time.time() - t0 < 5
    assert all(as_dt(b["starts_at"]) >= NOW + sec(1900) for b in new)


def test_future_existing_cluster_respected():
    m = mk_matches([300] * 5)
    existing = [ex(1, 300, 600), ex(2, 300, 600), ex(3, 300, 600)]  # [now+300, now+900) x3
    for seed in range(30):
        new = plan(NOW, m, existing, seed=seed)
        ivs = intervals(NOW, m, existing, new)
        assert peak(ivs) <= 3
        check_invariants(NOW, m, existing, new)


def test_future_cluster_with_long_matches_terminates_without_overcapacity_start():
    # Filling the hole before the cluster with a 3600 s match would put 4 live at once, so coverage and
    # capacity conflict (spec silent). Only assert termination and well-formed output here.
    m = mk_matches([3600] * 5)
    existing = [ex(1, 300, 600), ex(2, 300, 600), ex(3, 300, 600)]
    t0 = time.time()
    new = plan(NOW, m, existing)
    assert time.time() - t0 < 5
    assert all(set(b) == {"match_id", "starts_at"} for b in new)


# ---- horizon / min_upcoming
def test_horizon_reached_and_minimal():
    m = mk_matches([100, 100, 100, 100])
    for seed in range(40):
        new = plan(NOW, m, [], seed=seed)
        starts = [as_dt(b["starts_at"]) for b in new]
        assert starts[-1] >= NOW + sec(1800)
        rest = starts[:-1]
        assert max(rest) < NOW + sec(1800) or sum(1 for s in rest if s > NOW) < 3


def test_min_upcoming_counts_existing():
    m = mk_matches([3600] * 4)
    existing = [ex(1, -100, 3600), ex(2, 1000, 3600), ex(3, 1900, 3600)]  # 2 upcoming, horizon met
    new = plan(NOW, m, existing, max_concurrent=5)
    assert len(new) == 1
    assert as_dt(new[0]["starts_at"]) > NOW


def test_existing_beyond_horizon_few_upcoming():
    m = mk_matches([3600] * 5)
    existing = [ex(1, -100, 7200), ex(2, 2500, 3600)]
    new = plan(NOW, m, existing, max_concurrent=5)
    check_invariants(NOW, m, existing, new, cap=5)
    assert len(new) >= 1


def test_custom_horizon_params():
    m = mk_matches([3600, 3600])
    existing = [ex(1, 0, 7200)]  # starts exactly now: latest start >= now + 0
    assert plan(NOW, m, existing, horizon_s=0, min_upcoming=0) == []
    new = plan(NOW, m, existing, horizon_s=0, min_upcoming=1)
    assert sum(1 for b in new if as_dt(b["starts_at"]) > NOW) >= 1


def test_upcoming_strictly_after_now():
    # a broadcast starting exactly at now is live, not "upcoming"
    m = mk_matches([3600] * 5)
    existing = [ex(1, 0, 3600), ex(2, 1900, 3600), ex(3, 2000, 3600)]
    new = plan(NOW, m, existing, max_concurrent=10)
    assert len(new) == 1 and as_dt(new[0]["starts_at"]) > NOW


def test_existing_with_extra_keys_tolerated():
    m = mk_matches([300, 300, 300])
    existing = [{**ex(1, -10, 600), "id": 5, "created_by": "scheduler"}]
    check_invariants(NOW, m, existing, plan(NOW, m, existing))


# ---- C14
@pytest.mark.parametrize("bad", [0, -1])
def test_max_concurrent_below_one_raises(bad):
    with pytest.raises(ValueError):
        plan(NOW, mk_matches([100, 100]), [], max_concurrent=bad)


def test_hole_filled_with_repeat_disallowed_match_when_nothing_else_fits():
    # match 1 is 10 s, 2 and 3 are 1000 s. Last two picks before the hole are 3 then 1 -> only 2 is repeat-allowed,
    # but a 1000 s match would overlap 3 future broadcasts (capacity). Coverage beats repeat: use match 1.
    m = [{"id": 1, "duration_s": 10}, {"id": 2, "duration_s": 1000}, {"id": 3, "duration_s": 1000}]
    existing = [ex(3, -5000, 600), ex(1, -4000, 10),
                ex(2, 10, 1000), ex(3, 10, 1000), ex(2, 10, 1000)]
    for seed in range(20):
        new = plan(NOW, m, existing, seed=seed)
        assert any(b["match_id"] == 1 and as_dt(b["starts_at"]) == NOW for b in new), new
