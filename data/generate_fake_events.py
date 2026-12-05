#!/usr/bin/env python3
"""Generate fake match meta.json + events.json (spec sections 4/5), deterministic per seed.

Usage: generate_fake_events.py --slug match-01 --duration 90 --seed 1 [--out media/stats/processed]
"""
import argparse
import json
import os
import random

TEAMS = [
    ("Northgate United", "#C8102E"), ("Riverside Rovers", "#1E5AA8"), ("Harbor City", "#6CABDD"),
    ("Falcon Athletic", "#F2A900"), ("Ironbridge FC", "#2E2E2E"), ("Valley Wanderers", "#0B7A3B"),
    ("Coastal Albion", "#7A1F8C"), ("Redstone Town", "#E4572E"), ("Pine Hill Dynamo", "#00A3A3"),
    ("Summit Rangers", "#8B5A2B"),
]
SURNAMES = ["Archer", "Bellamy", "Castro", "Dunmore", "Eriksen", "Farrow", "Gallo", "Hartley", "Ibarra",
            "Jensen", "Kovac", "Lindqvist", "Marsh", "Novak", "Okafor", "Petrov", "Quinn", "Rossi",
            "Sato", "Takis", "Umar", "Vance", "Weber", "Yilmaz", "Zielinski"]


VENUES = ["Gasworks Lane", "The Old Biscuit Factory", "Lighthouse Park", "St. Nowhere's Meadow",
          "The Kettle Dome", "Drizzle Road", "Pigeon Hill Arena", "The Wobbly Stand"]
REFEREES = ["M. Whistleton", "C. Flagg", "P. Strictland", "O. Offside", "D. Card-Brown", "V. A. Rassmussen"]
CONDITIONS = ["Clear", "Overcast", "Light rain", "Windy", "Drizzle", "Sunny", "Fog (mild panic)"]
FORMATIONS = {"4-3-3": (4, 3, 3), "4-4-2": (4, 4, 2), "3-5-2": (3, 5, 2), "4-2-3-1": (4, 5, 1), "5-3-2": (5, 3, 2)}
TAGLINES = [
    "{h} have not lost at home since the kit man found the lucky socks. {a} brought scissors.",
    "{a} arrive in form; {h} arrive in a bus that may or may not have a working clutch.",
    "Two teams, one ball, and a referee who swears he read the rulebook this time.",
    "{h} vs {a}: the pundits say 'tactical battle', the fans say 'please just shoot'.",
    "{a} travel with a new striker and an old grudge. {h} travel about four metres to the dressing room.",
    "Last meeting ended in a draw and a 40-minute argument about a throw-in. Rematch time.",
]
QUIPS = [
    "{p} tries a back-heel nobody asked for. The crowd is not amused.",
    "Somewhere a tactics board has just been thrown across a dressing room.",
    "{p} goes down like he was hit by a bus. The bus was a gentle breeze.",
    "The {t} fans are singing about a player who left four seasons ago.",
    "Possession football, they call it. Possession of the ball near the corner flag, mostly.",
    "{p} points at a teammate to make it clear whose fault that was.",
    "The fourth official checks his watch, then checks it again, just to be sure.",
    "A pigeon has landed in the centre circle and is showing better positional awareness than most.",
    "{p} attempts a shot from 40 yards. It is now in the car park.",
    "The {t} manager is out of his technical area and, arguably, out of ideas.",
    "Lovely bit of skill from {p}, immediately followed by losing the ball. Balance.",
    "The stadium announcer would like to remind fans that the pies are, technically, food.",
    "{p} asks the referee for a card. The referee asks {p} for some quiet.",
    "Slow tempo now. Somebody wake up the wingers.",
    "{t} pressing high, pressing hard, pressing their luck.",
]
EVENT_LINES = {
    "goal": ["GOAL! {p} finds the net for {t}!", "{p} scores! The {t} bench pours onto the touchline.",
             "It's in! {p} with a finish the replays will be kind to."],
    "shot_on_target": ["{p} forces a save.", "Good effort from {p}, keeper equal to it."],
    "shot": ["{p} shoots... wide.", "{p} lets fly; row Z thanks him for the souvenir."],
    "corner": ["Corner to {t}.", "{t} win a corner; the big men wander forward."],
    "foul": ["Foul by {p}.", "{p} clips his man. Free kick."],
    "yellow": ["Yellow card for {p}. He looks shocked. Nobody else does."],
    "red": ["RED CARD! {p} is off, and {t} are down to ten."],
    "sub": ["Substitution for {t}: {p} comes on."],
    "kickoff": ["And we're under way!"],
    "half_time": ["Half-time. Time for tea, oranges and a stern talking-to."],
    "full_time": ["Full-time! That's all from this one."],
}


def player(rng):
    return f"{rng.choice('ABCDEFGHJKLMNPRSTW')}. {rng.choice(SURNAMES)}"


def short_name(team):
    words = [w for w in team.split() if w[0].isalpha()]
    return "".join(w[0] for w in words[:3]).upper() if len(words) >= 3 else words[0][:3].upper()


def lineup(rng):
    formation = rng.choice(list(FORMATIONS))
    df, mf, fw = FORMATIONS[formation]
    numbers = rng.sample(range(1, 100), 18)
    names = set()
    while len(names) < 18:
        names.add(player(rng))
    names = sorted(names, key=lambda _: rng.random())
    pos = ["GK"] + ["DF"] * df + ["MF"] * mf + ["FW"] * fw
    bench_pos = ["GK", "DF", "DF", "MF", "MF", "FW", "FW"]
    players = [{"number": numbers[i], "name": names[i], "pos": pos[i]} for i in range(11)]
    bench = [{"number": numbers[11 + i], "name": names[11 + i], "pos": bench_pos[i]} for i in range(7)]
    return {"formation": formation, "players": players, "bench": bench}


def build(slug, duration, seed):
    rng = random.Random(f"{slug}:{seed}")
    home, away = rng.sample(TEAMS, 2)
    meta = {
        "slug": slug,
        "title": f"{home[0]} vs {away[0]}",
        "home_team": home[0], "away_team": away[0],
        "home_color": home[1], "away_color": away[1],
        "competition": "90+ Exhibition",
        "duration_s": int(duration),
        "price_cents": rng.randint(299, 799),
        "home_short": short_name(home[0]), "away_short": short_name(away[0]),
        "venue": rng.choice(VENUES),
        "attendance": rng.randint(3000, 61000),
        "referee": rng.choice(REFEREES),
        "weather": {"temp_c": rng.randint(-2, 28), "condition": rng.choice(CONDITIONS)},
        "home_form": "".join(rng.choice("WWDL") for _ in range(5)),
        "away_form": "".join(rng.choice("WDDL") for _ in range(5)),
        "head_to_head": {"home_wins": rng.randint(0, 12), "draws": rng.randint(0, 8), "away_wins": rng.randint(0, 12)},
        "tagline": rng.choice(TAGLINES).format(h=home[0], a=away[0])[:140],
        "lineups": {"home": lineup(rng), "away": lineup(rng)},
    }
    squads = {side: [p["name"] for p in meta["lineups"][side]["players"]] for side in ("home", "away")}
    benches = {side: [p["name"] for p in meta["lineups"][side]["bench"]] for side in ("home", "away")}
    team_name = {"home": home[0], "away": away[0]}
    minute = lambda t: max(0, min(90, round(t / duration * 90)))
    events = []

    def add(t, typ, team=None, detail=None, with_player=True, text=None):
        t = round(min(max(t, 0.0), float(duration)), 1)
        who = None
        if team and with_player:
            who = rng.choice(benches[team] if typ == "sub" else squads[team])
        if text is None and typ in EVENT_LINES:
            text = rng.choice(EVENT_LINES[typ]).format(p=who, t=team_name.get(team, ""))
        events.append({"video_t": t, "minute": minute(t), "type": typ, "team": team,
                       "player": who, "detail": detail or {}, "text": text[:200] if text else None})

    add(0.0, "kickoff")
    lo, hi = duration * 0.04, duration * 0.96
    for typ, n in [("goal", rng.randint(0, 5)), ("shot", rng.randint(6, 14)),
                   ("shot_on_target", rng.randint(3, 8)), ("corner", rng.randint(3, 9)),
                   ("foul", rng.randint(6, 14)), ("yellow", rng.randint(0, 4)),
                   ("red", 1 if rng.random() < 0.1 else 0), ("sub", rng.randint(2, 6))]:
        for _ in range(n):
            t = rng.uniform(lo, hi)
            if typ == "sub":
                t = rng.uniform(duration * 0.5, hi)
            add(t, typ, rng.choice(["home", "away"]))
    add(duration / 2, "half_time")
    home_p = rng.randint(40, 60)
    for i in range(0, 10):
        t = duration * (i / 10) + (duration * 0.01)
        home_p = max(25, min(75, home_p + rng.randint(-6, 6)))
        add(t, "possession", detail={"home": home_p})
    add(float(duration), "full_time")
    for m in range(3, 88, 5):   # ~1 commentary line per 5 match-minutes
        t = (m + rng.uniform(0, 3)) * duration / 90
        side = rng.choice(["home", "away", None])
        pool = squads[side] if side else squads["home"] + squads["away"]
        line = rng.choice(QUIPS).format(p=rng.choice(pool), t=team_name.get(side) or rng.choice(list(team_name.values())))
        add(t, "commentary", side, with_player=False, text=line)
    events.sort(key=lambda e: (e["video_t"], e["type"]))
    return meta, events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", required=True)
    ap.add_argument("--duration", type=float, required=True, help="clip length in seconds")
    ap.add_argument("--seed", type=int, default=1)
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "media", "stats", "processed")
    ap.add_argument("--out", default=os.path.normpath(root))
    a = ap.parse_args()
    meta, events = build(a.slug, a.duration, a.seed)
    d = os.path.join(a.out, a.slug)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    with open(os.path.join(d, "events.json"), "w") as f:
        json.dump(events, f, indent=1)
    print(f"{a.slug}: {len(events)} events, price {meta['price_cents']}c -> {d}")


if __name__ == "__main__":
    main()
