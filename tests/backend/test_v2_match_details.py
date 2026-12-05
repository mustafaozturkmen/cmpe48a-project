"""v2 §15.3: optional meta fields and commentary events (black-box, from docs/backend-spec.md §15)."""
import copy

import pytest

from helpers import ev, valid_meta

OPTIONAL = ["home_short", "away_short", "venue", "attendance", "referee", "weather", "home_form",
            "away_form", "head_to_head", "tagline", "lineups"]


def player(n, pos):
    return {"number": n, "name": f"Player {n}", "pos": pos}


def lineup(formation="4-3-3", n=11, bench=7):
    pos = ["GK"] + ["DF"] * 4 + ["MF"] * 3 + ["FW"] * 3
    return {"formation": formation,
            "players": [player(i + 1, pos[i % 11]) for i in range(n)],
            "bench": [player(i + 12, "MF") for i in range(bench)]}


def full_extra():
    return {
        "home_short": "HFC", "away_short": "AWY",
        "venue": "Fictional Park", "attendance": 41234, "referee": "R. Whistle",
        "weather": {"temp_c": 7, "condition": "Light rain"},
        "home_form": "WWDLW", "away_form": "LLDDW",
        "head_to_head": {"home_wins": 4, "draws": 2, "away_wins": 3},
        "tagline": "Two sides who have never heard of defending. Bring popcorn.",
        "lineups": {"home": lineup("4-3-3"), "away": lineup("3-5-2", bench=0)},
    }


def get_match(api, mid):
    r = api.get(f"/api/matches/{mid}")
    assert r.status_code == 200, r.text
    return r.json()


def test_optional_fields_round_trip(api, match_ready):
    extra = full_extra()
    r = match_ready(valid_meta(**extra))
    assert r.status_code == 200, r.text
    m = get_match(api, r.json()["match_id"])
    for k, v in extra.items():
        assert m[k] == v, k


def test_optional_fields_in_list(api, match_ready):
    r = match_ready(valid_meta(**full_extra()))
    mid = r.json()["match_id"]
    m = next(x for x in api.get("/api/matches").json() if x["id"] == mid)
    assert m["home_short"] == "HFC" and m["lineups"]["home"]["formation"] == "4-3-3"


def test_absent_fields_are_null(api, match_ready):
    r = match_ready(valid_meta())
    m = get_match(api, r.json()["match_id"])
    for k in OPTIONAL:
        assert k in m and m[k] is None, k


def test_reupload_clears_optional_fields(api, match_ready):
    meta = valid_meta(**full_extra())
    mid = match_ready(meta).json()["match_id"]
    plain = valid_meta(slug=meta["slug"])
    assert match_ready(plain).json()["match_id"] == mid
    m = get_match(api, mid)
    assert m["venue"] is None and m["lineups"] is None


def test_boundaries_accepted(api, match_ready):
    extra = {"attendance": 0, "tagline": "x" * 140,
             "lineups": {"home": lineup(bench=9), "away": lineup(bench=0)}}
    r = match_ready(valid_meta(**extra))
    assert r.status_code == 200, r.text
    lu = get_match(api, r.json()["match_id"])["lineups"]
    assert len(lu["home"]["bench"]) == 9 and lu["away"]["bench"] == []


def test_player_numbers_1_and_99_ok(match_ready):
    lu = lineup()
    lu["players"][0]["number"] = 1
    lu["players"][1]["number"] = 99
    assert match_ready(valid_meta(lineups={"home": lu, "away": lineup()})).status_code == 200


def _lu_with(mut):
    lu = {"home": lineup(), "away": lineup()}
    mut(lu)
    return lu


def _set(path, value):
    def f(lu):
        obj = lu
        for p in path[:-1]:
            obj = obj[p]
        obj[path[-1]] = value
    return f


BAD = [
    ("home_short", "HF"), ("home_short", "HFCX"), ("home_short", "hfc"), ("away_short", "A1B"),
    ("away_short", 123),
    ("home_form", "WWDL"), ("home_form", "WWDLWW"), ("home_form", "WWDLX"), ("away_form", "wwdlw"),
    ("away_form", ["W", "W", "D", "L", "W"]),
    ("attendance", -1), ("attendance", "lots"),
    ("tagline", "x" * 141),
    ("weather", {"temp_c": 7}), ("weather", {"condition": "Sunny"}), ("weather", {"temp_c": "warm", "condition": "Sunny"}),
    ("weather", "sunny"),
    ("head_to_head", {"home_wins": 1, "draws": 2}), ("head_to_head", {"home_wins": "a", "draws": 0, "away_wins": 0}),
    ("lineups", {"home": lineup()}),
    ("lineups", "4-3-3"),
]


@pytest.mark.parametrize("field,value", BAD, ids=[f"{f}={str(v)[:20]}" for f, v in BAD])
def test_malformed_optional_422(match_ready, field, value):
    r = match_ready(valid_meta(**{field: value}))
    assert r.status_code == 422, (field, value, r.status_code, r.text)


LINEUP_BAD = {
    "10_players": lambda lu: lu["home"]["players"].pop(),
    "12_players": lambda lu: lu["home"]["players"].append(player(50, "MF")),
    "number_0": _set(["home", "players", 0, "number"], 0),
    "number_100": _set(["away", "players", 3, "number"], 100),
    "bad_pos": _set(["home", "players", 2, "pos"], "XX"),
    "bench_10": lambda lu: lu["home"]["bench"].extend(player(60 + i, "DF") for i in range(3)),
    "bench_bad_pos": _set(["away", "bench", 0, "pos"], "ST"),
    "no_formation": lambda lu: lu["home"].pop("formation"),
    "player_no_name": lambda lu: lu["home"]["players"][4].pop("name"),
}


@pytest.mark.parametrize("name", list(LINEUP_BAD))
def test_malformed_lineup_422(match_ready, name):
    r = match_ready(valid_meta(lineups=_lu_with(LINEUP_BAD[name])))
    assert r.status_code == 422, (name, r.status_code, r.text)


def test_malformed_does_not_change_existing(api, match_ready):
    meta = valid_meta(**full_extra())
    mid = match_ready(meta).json()["match_id"]
    bad = copy.deepcopy(meta)
    bad["home_form"] = "WW"
    assert match_ready(bad).status_code == 422
    assert get_match(api, mid)["home_form"] == "WWDLW"


# ---- commentary events / text --------------------------------------------------
def com(t, text="The keeper is reading a newspaper.", team=None):
    e = ev(t, "commentary", team=team, player=None)
    e["text"] = text
    return e


def test_commentary_accepted(match_ready):
    r = match_ready(valid_meta(), [com(1), com(2, team="home"), ev(3, "goal")])
    assert r.status_code == 200, r.text
    assert r.json()["events"] == 3


def test_commentary_without_text_ok(match_ready):
    e = ev(1, "commentary", team=None, player=None)  # text is optional
    assert match_ready(valid_meta(), [e]).status_code == 200


def test_text_on_real_event_ok(match_ready):
    g = ev(5, "goal")
    g["text"] = "What a strike!"
    assert match_ready(valid_meta(), [g]).status_code == 200


def test_text_200_chars_ok(match_ready):
    assert match_ready(valid_meta(), [com(1, "y" * 200)]).status_code == 200


def test_text_201_chars_422(match_ready):
    assert match_ready(valid_meta(), [com(1, "y" * 201)]).status_code == 422


def test_text_too_long_on_goal_422(match_ready):
    g = ev(5, "goal")
    g["text"] = "z" * 201
    assert match_ready(valid_meta(), [g]).status_code == 422


def test_commentary_bad_team_422(match_ready):
    assert match_ready(valid_meta(), [com(1, team="nobody")]).status_code == 422


@pytest.mark.parametrize("field,value", [("attendance", 1.5), ("weather", {"temp_c": 7.5, "condition": "Fog"}),
                                         ("tagline", 42), ("venue", ["a"])])
def test_wrong_types_422(match_ready, field, value):
    assert match_ready(valid_meta(**{field: value})).status_code == 422


def test_player_number_float_422(match_ready):
    lu = lineup()
    lu["players"][5]["number"] = 7.5
    assert match_ready(valid_meta(lineups={"home": lu, "away": lineup()})).status_code == 422


def test_event_text_non_string_422(match_ready):
    assert match_ready(valid_meta(), [com(1, text=123)]).status_code == 422


def test_unknown_type_still_422(match_ready):
    assert match_ready(valid_meta(), [ev(1, "banter", team=None)]).status_code == 422
