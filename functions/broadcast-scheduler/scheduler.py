"""Pure broadcast planner (docs/backend-spec.md section 10 + C4).

All datetimes are timezone-aware UTC. Deterministic for a given `rng`.
"""
import random
from datetime import datetime, timedelta

_MAX_STEPS = 10_000  # safety net; real plans need a handful of steps


def plan_broadcasts(now: datetime, matches: list[dict], broadcasts: list[dict], rng: random.Random,
                    horizon_s=1800, gap_range_s=(60, 300), max_concurrent=3,
                    min_upcoming=3) -> list[dict]:
    """Return NEW broadcasts [{"match_id", "starts_at"}] sorted by starts_at.

    matches: [{"id", "duration_s"}] (ready ones); broadcasts: [{"match_id", "starts_at", "ends_at"}] (existing).
    """
    if max_concurrent < 1:
        raise ValueError("max_concurrent must be >= 1")
    if not matches:
        return []
    durations = {m["id"]: timedelta(seconds=m["duration_s"]) for m in matches}
    match_ids = [m["id"] for m in matches]
    horizon = now + timedelta(seconds=horizon_s)
    lo, hi = gap_range_s

    # (start, end, match_id), existing and new together
    slots = [(b["starts_at"], b["ends_at"], b["match_id"]) for b in broadcasts]
    new: list[dict] = []
    given_up: set[datetime] = set()  # holes no ready match can fill without breaking capacity

    for _ in range(_MAX_STEPS):
        hole = _first_hole(slots, now, given_up)
        latest_start = max((s for s, _, _ in slots), default=None)
        upcoming = sum(1 for s, _, _ in slots if s > now)

        if hole is None and latest_start >= horizon and upcoming >= min_upcoming:
            break

        if hole is not None:
            # Nothing live at `hole` (rule 2 when hole == now): start a broadcast right there.
            # Priorities (spec C14): capacity > coverage > repeat, so repeat-disallowed matches are the fallback.
            allowed = _allowed(slots, hole, match_ids)
            rng.shuffle(allowed)
            fallback = [m for m in match_ids if m not in allowed]
            rng.shuffle(fallback)
            for match_id in allowed + fallback:
                end = hole + durations[match_id]
                if _peak(slots, hole, end) < max_concurrent:
                    slots.append((hole, end, match_id))
                    new.append({"match_id": match_id, "starts_at": hole})
                    break
            else:
                given_up.add(hole)
            continue

        latest_end = max(e for _, e, _ in slots)
        start = latest_start + timedelta(seconds=rng.uniform(lo, hi))  # rule 3: gap
        if start < now:
            # previous start is too old for any gap to land in the future: start when something ends
            start = min((e for _, e, _ in slots if e >= now), default=now)
        start = min(start, latest_end)  # coverage wins

        while True:  # rule 4: capacity; move to the next moment something ends
            match_id = rng.choice(_allowed(slots, start, match_ids))
            end = start + durations[match_id]
            if _peak(slots, start, end) < max_concurrent:
                break
            start = min(e for _, e, _ in slots if e > start)

        slots.append((start, end, match_id))
        new.append({"match_id": match_id, "starts_at": start})

    return sorted(new, key=lambda b: b["starts_at"])


def _first_hole(slots, now: datetime, given_up: set) -> datetime | None:
    """First instant >= now (before the last end) with nothing live, skipping given-up holes."""
    cur = now
    for s, e, _ in sorted(slots, key=lambda x: x[0]):
        if e <= cur:
            continue
        if s > cur:
            if cur not in given_up:
                return cur
        cur = max(cur, e) if s <= cur else e
    if cur == now and now not in given_up:
        return now  # nothing live now and nothing later either
    return None


def _peak(slots, start: datetime, end: datetime) -> int:
    """Most slots live at one instant of the half-open interval [start, end)."""
    overlapping = [(s, e) for s, e, _ in slots if s < end and e > start]
    instants = [start] + [s for s, _ in overlapping if s > start]
    return max((sum(1 for s, e in overlapping if s <= t < e) for t in instants), default=0)


def _allowed(slots, start: datetime, match_ids: list) -> list:
    """Rule 6: matches other than the last 2 picks (last 1 with 2 ready matches) before `start`.

    When filling a hole, also try to avoid the picks right after it so the merged order stays valid.
    """
    n = 2 if len(match_ids) >= 3 else 1 if len(match_ids) == 2 else 0
    if n == 0:
        return list(match_ids)
    ordered = sorted(enumerate(slots), key=lambda x: (x[1][0], x[0]))
    before = [slot[2] for _, slot in ordered if slot[0] <= start][-n:]
    after = [slot[2] for _, slot in ordered if slot[0] > start][:n]
    allowed = [m for m in match_ids if m not in before and m not in after]
    if not allowed:
        allowed = [m for m in match_ids if m not in before] or list(match_ids)
    return allowed
