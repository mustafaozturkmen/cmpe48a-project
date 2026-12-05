"""v2 §15.1/§15.3: live-stats momentum, last_goal, commentary, interrupted; schedule live + tickets_sold."""
import pytest

from helpers import INTERNAL, T0, at, ev, merge, sec

S_OFF = 100


@pytest.fixture
def setup(make_match, make_broadcast):
    def _s(events=None, duration=90):
        m = make_match(duration_s=duration, events=events or [])
        b = make_broadcast(m, T0 + sec(S_OFF))
        b["match"] = m
        return b
    return _s


def S(b, off):
    return b["starts_at"] + sec(off)


def com(t, text="Somebody's nan has wandered onto the pitch.", team=None):
    e = ev(t, "commentary", team=team, player=None)
    e["text"] = text
    return e


def interrupt(api, bid, now):
    r = api.post(f"/api/internal/broadcasts/{bid}/interrupted", headers=merge(INTERNAL, at(now)))
    assert r.status_code == 200, r.text


# ---- momentum -------------------------------------------------------------------
EVENTS = [ev(2, "goal"), ev(3, "shot_on_target"), ev(4, "shot", team="away"), ev(6, "corner", team="away"),
          ev(7, "foul"), ev(8, "yellow", team="away"), com(9), ev(11, "shot", team="home"),
          ev(20, "goal", team="away")]


def test_momentum_buckets_and_weights(setup, get_stats):
    b = setup(EVENTS)
    j = get_stats(b["id"], S(b, 12)).json()
    assert j["minute"] == 12
    assert j["momentum"] == [
        {"from_minute": 0, "home": 5, "away": 1},
        {"from_minute": 5, "home": 0, "away": 1},
        {"from_minute": 10, "home": 1, "away": 0},
    ]


def test_momentum_buckets_consecutive_to_current_minute(setup, get_stats):
    b = setup(EVENTS)
    j = get_stats(b["id"], S(b, 37)).json()
    froms = [x["from_minute"] for x in j["momentum"]]
    assert froms == list(range(0, 37, 5))
    assert j["momentum"][4] == {"from_minute": 20, "home": 0, "away": 3}
    assert all(x["home"] == 0 and x["away"] == 0 for x in j["momentum"][5:])


def test_momentum_excludes_future_events(setup, get_stats):
    b = setup([ev(3, "shot"), ev(4, "goal")])
    j = get_stats(b["id"], S(b, 3)).json()
    assert j["momentum"][0] == {"from_minute": 0, "home": 1, "away": 0}


def test_momentum_uses_match_minutes_long_video(setup, get_stats):
    # 900 s video: 10 s = 1 match minute; goal at video_t 100 = minute 10
    b = setup([ev(100, "goal", minute=10)], duration=900)
    j = get_stats(b["id"], S(b, 125)).json()
    assert j["minute"] == 12
    assert [x["from_minute"] for x in j["momentum"]] == [0, 5, 10]
    assert j["momentum"][2]["home"] == 3


def test_momentum_finished_covers_full_match(setup, get_stats):
    b = setup([ev(88, "goal", team="away")])
    j = get_stats(b["id"], S(b, 500)).json()
    assert j["momentum"][-1]["from_minute"] in (85, 90)
    total_away = sum(x["away"] for x in j["momentum"])
    assert total_away == 3


# ---- last_goal ------------------------------------------------------------------
def test_last_goal_null_without_goals(setup, get_stats):
    b = setup([ev(2, "shot")])
    assert get_stats(b["id"], S(b, 10)).json()["last_goal"] is None


def test_last_goal_latest_le_elapsed(setup, get_stats):
    b = setup([ev(2, "goal", player="A. First"), ev(15, "goal", team="away", player="B. Second"),
               ev(40, "goal", player="C. Future")])
    lg = get_stats(b["id"], S(b, 20)).json()["last_goal"]
    assert lg["type"] == "goal" and lg["team"] == "away" and lg["player"] == "B. Second"
    assert lg["video_t"] == 15
    lg = get_stats(b["id"], S(b, 10)).json()["last_goal"]
    assert lg["player"] == "A. First"


def test_last_goal_scheduled_null(setup, get_stats):
    # elapsed is 0 while scheduled, so only goals at video_t 0 could count; use video_t 1
    b = setup([ev(1, "goal")])
    assert get_stats(b["id"], S(b, -50)).json()["last_goal"] is None


# ---- commentary in live-stats ---------------------------------------------------------
def test_commentary_in_events_without_stat_effect(setup, get_stats):
    b = setup([com(1), com(2, team="home"), ev(3, "goal")])
    j = get_stats(b["id"], S(b, 10)).json()
    types = [e["type"] for e in j["events"]]
    assert types.count("commentary") == 2 and "goal" in types
    assert j["score"] == {"home": 1, "away": 0}
    for k in ("shots", "shots_on_target", "corners", "fouls", "yellow", "red"):
        assert j["stats"][k]["away"] == 0
    assert j["stats"]["shots"]["home"] == 1
    c = next(e for e in j["events"] if e["type"] == "commentary")
    assert c["text"] == "Somebody's nan has wandered onto the pitch."


def test_event_text_passed_through(setup, get_stats):
    g = ev(3, "goal")
    g["text"] = "Top bins!"
    b = setup([g])
    e = get_stats(b["id"], S(b, 10)).json()["events"][0]
    assert e["text"] == "Top bins!"


def test_commentary_future_hidden(setup, get_stats):
    b = setup([com(50)])
    assert all(e["type"] != "commentary" for e in get_stats(b["id"], S(b, 10)).json()["events"])


# ---- interrupted ----------------------------------------------------------------------
def test_stats_interrupted_frozen(api, setup, get_stats):
    b = setup([ev(10, "goal"), ev(40, "goal", team="away")])
    interrupt(api, b["id"], S(b, 30))
    for look in (30, 60, 500):
        j = get_stats(b["id"], S(b, look)).json()
        assert j["status"] == "interrupted"
        assert j["elapsed_s"] == 30 and j["minute"] == 30
        assert j["score"] == {"home": 1, "away": 0}


def test_stats_interrupted_before_start_clamped(api, setup, get_stats):
    b = setup()
    interrupt(api, b["id"], S(b, -50))
    j = get_stats(b["id"], S(b, 20)).json()
    assert j["status"] == "interrupted" and j["elapsed_s"] == 0 and j["minute"] == 0


# ---- schedule: live + tickets_sold ------------------------------------------------------
def find(j, bid):
    for b in j["live"] + j["upcoming"]:
        if b["id"] == bid:
            return b
    raise AssertionError(bid)


def test_schedule_live_field(schedule, setup):
    b = setup([ev(5, "goal"), ev(8, "goal", team="away"), ev(9, "goal", team="away"), ev(30, "goal")])
    j = find(schedule(S(b, 12)).json(), b["id"])
    assert j["status"] == "live"
    assert j["live"] == {"minute": 12, "score": {"home": 1, "away": 2}}


def test_schedule_live_minute_scaled(schedule, setup):
    b = setup([ev(100, "goal", minute=10)], duration=900)
    j = find(schedule(S(b, 125)).json(), b["id"])
    assert j["live"] == {"minute": 12, "score": {"home": 1, "away": 0}}


def test_schedule_live_null_for_upcoming(schedule, setup):
    b = setup()
    j = find(schedule(T0).json(), b["id"])
    assert j["status"] == "scheduled" and j["live"] is None


def test_tickets_sold(schedule, setup, make_user, purchase):
    b = setup()
    assert find(schedule(T0).json(), b["id"])["tickets_sold"] == 0
    for _ in range(3):
        assert purchase(make_user(), b["id"], now=T0).status_code == 201
    assert find(schedule(T0).json(), b["id"])["tickets_sold"] == 3
    assert find(schedule(S(b, 10)).json(), b["id"])["tickets_sold"] == 3


def test_tickets_sold_per_broadcast(schedule, setup, make_user, purchase):
    a, c = setup(), setup()
    purchase(make_user(), a["id"], now=T0)
    j = schedule(T0).json()
    assert find(j, a["id"])["tickets_sold"] == 1 and find(j, c["id"])["tickets_sold"] == 0


def test_commentary_with_team_no_momentum(setup, get_stats):
    b = setup([com(1, team="home"), com(2, team="away"), ev(3, "foul"), ev(4, "red", team="away")])
    j = get_stats(b["id"], S(b, 4)).json()
    assert j["momentum"] == [{"from_minute": 0, "home": 0, "away": 0}]


def test_last_goal_frozen_when_interrupted(api, setup, get_stats):
    b = setup([ev(10, "goal"), ev(40, "goal", team="away")])
    interrupt(api, b["id"], S(b, 30))
    lg = get_stats(b["id"], S(b, 80)).json()["last_goal"]
    assert lg["video_t"] == 10 and lg["team"] == "home"


def test_schedule_live_score_counts_only_past_goals(schedule, setup):
    b = setup([ev(5, "goal"), ev(50, "goal")])
    assert find(schedule(S(b, 6)).json(), b["id"])["live"]["score"] == {"home": 1, "away": 0}
