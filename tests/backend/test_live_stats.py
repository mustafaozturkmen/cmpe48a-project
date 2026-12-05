from datetime import timedelta, timezone

import pytest

import helpers as H
from helpers import T0, at, ev, poss, sec

TOP_KEYS = {"broadcast_id", "status", "elapsed_s", "duration_s", "minute", "match", "score", "stats", "events",
            "momentum", "last_goal"}  # v2 (spec 15.3)
STAT_KEYS = {"possession", "shots", "shots_on_target", "corners", "fouls", "yellow", "red"}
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
    return b["starts_at"] + (off if isinstance(off, timedelta) else sec(off))


def test_unknown_404(stats_client):
    r = stats_client.get("/stats/broadcasts/999999", headers=at(T0))
    assert r.status_code == 404 and "detail" in r.json()


def test_no_auth_needed_and_ids_echo(setup, get_stats):
    b = setup()
    r = get_stats(b["id"], S(b, 10))
    assert r.status_code == 200 and r.json()["broadcast_id"] == b["id"]


def test_shape(setup, get_stats):
    b = setup([ev(1, "goal")])
    j = get_stats(b["id"], S(b, 10)).json()
    assert set(j) == TOP_KEYS
    assert set(j["match"]) == {"id", "title", "home_team", "away_team", "home_color", "away_color"}
    assert j["match"]["id"] == b["match"]["id"] and j["match"]["home_color"] == "#FF0000"
    assert set(j["stats"]) == STAT_KEYS
    for k in STAT_KEYS:
        assert set(j["stats"][k]) == {"home", "away"}
    assert set(j["score"]) == {"home", "away"}
    assert j["duration_s"] == 90 and j["status"] == "live"
    assert set(j["events"][0]) == {"video_t", "minute", "type", "team", "player", "detail", "text"}


def test_status_progression_and_clamp(setup, get_stats):
    b = setup()
    j = get_stats(b["id"], S(b, -100)).json()
    assert (j["status"], j["elapsed_s"], j["minute"]) == ("scheduled", 0, 0)
    j = get_stats(b["id"], S(b, 0)).json()
    assert (j["status"], j["elapsed_s"], j["minute"]) == ("live", 0, 0)
    j = get_stats(b["id"], S(b, 37)).json()
    assert (j["status"], j["elapsed_s"], j["minute"]) == ("live", 37, 37)
    j = get_stats(b["id"], S(b, 89)).json()
    assert (j["status"], j["elapsed_s"], j["minute"]) == ("live", 89, 89)
    j = get_stats(b["id"], S(b, 90)).json()
    assert (j["status"], j["elapsed_s"], j["minute"]) == ("finished", 90, 90)
    j = get_stats(b["id"], S(b, 1000)).json()
    assert (j["status"], j["elapsed_s"], j["minute"]) == ("finished", 90, 90)


def test_fractional_elapsed(setup, get_stats):
    b = setup()
    j = get_stats(b["id"], S(b, timedelta(seconds=37.5))).json()
    assert j["elapsed_s"] == pytest.approx(37.5) and j["minute"] == 37


@pytest.mark.parametrize("D,el", [(100, 10), (100, 11), (100, 20), (100, 99), (3600, 39), (3600, 40),
                                  (3600, 80), (3600, 1800), (3600, 3599), (3600, 1), (7, 3), (90, 0), (90, 45)])
def test_minute_formula_exact(setup, get_stats, D, el):
    b = setup(duration=D)
    j = get_stats(b["id"], S(b, el)).json()
    assert j["minute"] == min(90, el * 90 // D), (D, el)


def test_event_inclusion_boundary(setup, get_stats):
    b = setup([ev(30, "goal")])
    assert get_stats(b["id"], S(b, 30)).json()["score"] == {"home": 1, "away": 0}
    j = get_stats(b["id"], S(b, timedelta(seconds=29.999))).json()
    assert j["score"] == {"home": 0, "away": 0} and j["events"] == []
    assert get_stats(b["id"], S(b, 0)).json()["events"] == []


def test_event_at_zero_visible_when_scheduled(setup, get_stats):
    b = setup([ev(0, "kickoff")])
    j = get_stats(b["id"], S(b, -50)).json()
    assert j["status"] == "scheduled" and [e["type"] for e in j["events"]] == ["kickoff"]


def test_events_exclude_possession_and_order(setup, get_stats):
    b = setup([ev(50, "corner"), poss(10, 60), ev(5, "kickoff"), ev(20, "foul", team="away"), ev(30, "sub")])
    j = get_stats(b["id"], S(b, 90)).json()
    assert [e["video_t"] for e in j["events"]] == [5, 20, 30, 50]
    assert "possession" not in {e["type"] for e in j["events"]}


def test_event_fields_roundtrip(setup, get_stats):
    b = setup([ev(5, "kickoff", minute=0, player=None), ev(10, "goal", team="away", minute=7,
                                                          player="A. Name", detail={"assist": "B"})])
    es = get_stats(b["id"], S(b, 90)).json()["events"]
    assert es[0] == {"video_t": 5, "minute": 0, "type": "kickoff", "team": None, "player": None, "detail": {},
                     "text": None}
    assert es[1] == {"video_t": 10, "minute": 7, "type": "goal", "team": "away", "player": "A. Name",
                     "detail": {"assist": "B"}, "text": None}


def test_half_time_full_time_listed(setup, get_stats):
    b = setup([ev(40, "half_time"), ev(89, "full_time")])
    assert [e["type"] for e in get_stats(b["id"], S(b, 90)).json()["events"]] == ["half_time", "full_time"]


def test_score_and_stats_derivation(setup, get_stats):
    evs = [ev(1, "goal"), ev(2, "goal"), ev(3, "goal", team="away"),
           ev(4, "shot"), ev(5, "shot"), ev(6, "shot_on_target"),
           ev(7, "shot", team="away"), ev(8, "corner"), ev(9, "corner", team="away"), ev(10, "corner", team="away"),
           ev(11, "foul"), ev(12, "yellow", team="away"), ev(13, "red"), ev(14, "sub"), ev(15, "kickoff")]
    b = setup(evs)
    j = get_stats(b["id"], S(b, 90)).json()
    assert j["score"] == {"home": 2, "away": 1}
    st = j["stats"]
    assert st["shots"] == {"home": 5, "away": 2}            # home: 2 shot + 1 sot + 2 goals ; away: 1 shot + 1 goal
    assert st["shots_on_target"] == {"home": 3, "away": 1}
    assert st["corners"] == {"home": 1, "away": 2}
    assert st["fouls"] == {"home": 1, "away": 0}
    assert st["yellow"] == {"home": 0, "away": 1}
    assert st["red"] == {"home": 1, "away": 0}
    assert len(j["events"]) == 15  # sub and kickoff are listed, just not counted in stats


def test_single_goal_counts_as_shot_and_sot(setup, get_stats):
    b = setup([ev(1, "goal")])
    st = get_stats(b["id"], S(b, 90)).json()["stats"]
    assert st["shots"] == {"home": 1, "away": 0} and st["shots_on_target"] == {"home": 1, "away": 0}


def test_single_shot_not_on_target(setup, get_stats):
    b = setup([ev(1, "shot")])
    st = get_stats(b["id"], S(b, 90)).json()["stats"]
    assert st["shots"]["home"] == 1 and st["shots_on_target"]["home"] == 0


def test_zero_events(setup, get_stats):
    b = setup()
    j = get_stats(b["id"], S(b, 90)).json()
    assert j["score"] == {"home": 0, "away": 0} and j["events"] == []
    assert j["stats"]["possession"] == {"home": 50, "away": 50}
    for k in STAT_KEYS - {"possession"}:
        assert j["stats"][k] == {"home": 0, "away": 0}


def test_future_events_invisible(setup, get_stats):
    b = setup([ev(10, "goal"), ev(60, "goal", team="away"), poss(60, 90)])
    j = get_stats(b["id"], S(b, 20)).json()
    assert j["score"] == {"home": 1, "away": 0} and len(j["events"]) == 1
    assert j["stats"]["possession"] == {"home": 50, "away": 50}


def test_possession_latest_and_boundaries(setup, get_stats):
    b = setup([poss(40, 55), poss(10, 60)])  # unsorted insertion
    p = lambda off: get_stats(b["id"], S(b, off)).json()["stats"]["possession"]
    assert p(5) == {"home": 50, "away": 50}
    assert p(10) == {"home": 60, "away": 40}
    assert p(20) == {"home": 60, "away": 40}
    assert p(40) == {"home": 55, "away": 45}
    assert p(90) == {"home": 55, "away": 45}


@pytest.mark.parametrize("home", [0, 100])
def test_possession_extremes(setup, get_stats, home):
    b = setup([poss(1, home)])
    assert get_stats(b["id"], S(b, 10)).json()["stats"]["possession"] == {"home": home, "away": 100 - home}


def test_cache_header(setup, get_stats):
    b = setup()
    r = get_stats(b["id"], S(b, 10))
    assert r.headers["cache-control"] == f"public, max-age={H.CACHE_TTL_S}"


def test_not_stale_across_different_now(setup, get_stats):
    b = setup([ev(30, "goal")])
    assert get_stats(b["id"], S(b, 10)).json()["score"]["home"] == 0
    assert get_stats(b["id"], S(b, 31)).json()["score"]["home"] == 1
    assert get_stats(b["id"], S(b, 10)).json()["score"]["home"] == 0


def test_after_reupload(setup, get_stats, make_match):
    b = setup([ev(30, "goal")])
    t = S(b, 90)
    assert get_stats(b["id"], t).json()["score"]["home"] == 1
    make_match(slug=b["match"]["slug"], duration_s=90, events=[ev(30, "goal", team="away")])
    assert get_stats(b["id"], t).json()["score"] == {"home": 0, "away": 1}


def test_non_utc_now_same_result(stats_client, setup):
    b = setup([ev(30, "goal")])
    t = S(b, 31).astimezone(timezone(timedelta(hours=3)))
    j = stats_client.get(f"/stats/broadcasts/{b['id']}", headers={"X-Test-Now": t.isoformat()}).json()
    assert j["score"]["home"] == 1 and j["elapsed_s"] == 31


def test_two_broadcasts_same_match_independent(get_stats, make_match, make_broadcast):
    m = make_match(duration_s=90, events=[ev(30, "goal")])
    a = make_broadcast(m, T0 + sec(100))
    b = make_broadcast(m, T0 + sec(200))
    t = T0 + sec(140)  # a: elapsed 40, b: scheduled
    assert get_stats(a["id"], t).json()["elapsed_s"] == 40 and get_stats(a["id"], t).json()["score"]["home"] == 1
    assert get_stats(b["id"], t).json()["status"] == "scheduled"
    assert get_stats(b["id"], t).json()["score"]["home"] == 0


def test_stats_duration_from_match(setup, get_stats):
    b = setup(duration=123)
    assert get_stats(b["id"], S(b, 0)).json()["duration_s"] == 123
