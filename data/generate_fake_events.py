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


def player(rng):
    return f"{rng.choice('ABCDEFGHJKLMNPRSTW')}. {rng.choice(SURNAMES)}"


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
    }
    minute = lambda t: max(0, min(90, round(t / duration * 90)))
    events = []

    def add(t, typ, team=None, detail=None, with_player=True):
        t = round(min(max(t, 0.0), float(duration)), 1)
        events.append({"video_t": t, "minute": minute(t), "type": typ, "team": team,
                       "player": player(rng) if (team and with_player) else None,
                       "detail": detail or {}})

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
