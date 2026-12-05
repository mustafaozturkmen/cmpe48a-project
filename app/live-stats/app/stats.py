"""Pure computation of the live-stats payload (spec sections 8 and 15)."""
import math
from datetime import datetime

COUNTED = ("corners", "fouls", "yellow", "red")
TYPE_OF = {"corners": "corner", "fouls": "foul", "yellow": "yellow", "red": "red"}
BUCKET_MIN = 5
PRESSURE = {"goal": 3, "shot_on_target": 2, "shot": 1, "corner": 1}  # spec 15.3 momentum weights


def _pair() -> dict:
    return {"home": 0, "away": 0}


def compute(broadcast, match, events, now: datetime) -> dict:
    duration_s = int((broadcast.ends_at - broadcast.starts_at).total_seconds())
    interrupted_at = getattr(broadcast, "interrupted_at", None)
    if interrupted_at is not None:
        status, clock = "interrupted", interrupted_at  # elapsed frozen at the interruption
    elif now < broadcast.starts_at:
        status, clock = "scheduled", now
    elif now < broadcast.ends_at:
        status, clock = "live", now
    else:
        status, clock = "finished", now
    elapsed = min(max((clock - broadcast.starts_at).total_seconds(), 0.0), float(duration_s))
    minute = min(max(math.floor(elapsed * 90 / duration_s), 0), 90) if duration_s > 0 else 0

    score, shots, on_target = _pair(), _pair(), _pair()
    counted = {k: _pair() for k in COUNTED}
    possession = {"home": 50, "away": 50}
    n_buckets = minute // BUCKET_MIN + 1
    momentum = [{"from_minute": i * BUCKET_MIN, "home": 0, "away": 0} for i in range(n_buckets)]
    visible, last_goal = [], None
    for ev in events:  # ordered by video_t
        if ev.video_t > elapsed:
            break
        if ev.type == "possession":
            home = (ev.detail or {}).get("home", 50)
            possession = {"home": home, "away": 100 - home}
            continue
        item = {"video_t": ev.video_t, "minute": ev.minute, "type": ev.type, "team": ev.team,
                "player": ev.player, "detail": ev.detail or {}, "text": getattr(ev, "text", None)}
        visible.append(item)
        team = ev.team
        if team not in ("home", "away") or ev.type == "commentary":
            continue
        if ev.type in PRESSURE:
            bucket = momentum[min(max(ev.minute, 0) // BUCKET_MIN, n_buckets - 1)]
            bucket[team] += PRESSURE[ev.type]
        if ev.type == "goal":
            score[team] += 1
            last_goal = item
        if ev.type in ("shot", "shot_on_target", "goal"):
            shots[team] += 1
        if ev.type in ("shot_on_target", "goal"):
            on_target[team] += 1
        for key, typ in TYPE_OF.items():
            if ev.type == typ:
                counted[key][team] += 1

    return {
        "broadcast_id": broadcast.id,
        "status": status,
        "elapsed_s": elapsed,
        "duration_s": duration_s,
        "minute": minute,
        "match": {"id": match.id, "title": match.title, "home_team": match.home_team,
                  "away_team": match.away_team, "home_color": match.home_color, "away_color": match.away_color},
        "score": score,
        "stats": {"possession": possession, "shots": shots, "shots_on_target": on_target, **counted},
        "events": visible,
        "momentum": momentum,
        "last_goal": last_goal,
    }
