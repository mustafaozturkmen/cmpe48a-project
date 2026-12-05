"""A broadcast runs to its end: ENDLIST in the playlist, finished everywhere, token refused, schedule keeps going.
To keep the run short, the shortest match is scheduled to have started ~55 s ago (extend allows up to 60 s in the
past); if that is over capacity, the soonest-ending live broadcast is used instead."""
from datetime import timedelta

from conftest import CARD, now, parse, signed_playlist, wait_until


def _broadcast_ending_soon(gw, internal):
    matches = sorted(gw.get("/api/matches").json(), key=lambda m: m["duration_s"])
    starts = (now() - timedelta(seconds=55)).isoformat()
    r = gw.post("/api/internal/schedule/extend", headers=internal,
                json={"broadcasts": [{"match_id": matches[0]["id"], "starts_at": starts}]})
    assert r.status_code == 200, r.text
    if r.json()["created"]:
        return r.json()["created"][0]["id"]
    live = gw.get("/api/schedule").json()["live"]
    if not live:
        live = gw.post("/api/internal/broadcasts/start-now", headers=internal).json()["created"]
    return min(live, key=lambda b: b["ends_at"])["id"]


def test_broadcast_runs_to_the_end(gw, user, internal):
    bid = _broadcast_ending_soon(gw, internal)
    assert gw.post(f"/api/broadcasts/{bid}/purchase", headers=user, json={"card_number": CARD}).status_code == 201
    url = gw.post(f"/api/watch/{bid}/token", headers=user).json()["url"]
    signed_playlist(gw, url)  # the origin picked it up and is streaming

    ends = parse(next(t["broadcast"]["ends_at"] for t in gw.get("/api/me/tickets", headers=user).json()
                      if t["broadcast"]["id"] == bid))
    wait = max(0.0, (ends - now()).total_seconds()) + 30
    wait_until(lambda: "#EXT-X-ENDLIST" in gw.get(url).text, wait, step=2, what="#EXT-X-ENDLIST")

    def finished():
        t = [t for t in gw.get("/api/me/tickets", headers=user).json() if t["broadcast"]["id"] == bid]
        return t and t[0]["broadcast"]["status"] == "finished"
    wait_until(finished, 20, what="broadcast status finished")

    s = gw.get("/api/schedule").json()
    assert bid not in {b["id"] for b in s["live"] + s["upcoming"]}
    assert s["live"] or s["upcoming"], "nothing live or upcoming after a broadcast ended"
    st = gw.get(f"/stats/broadcasts/{bid}").json()
    assert st["status"] == "finished" and st["minute"] == 90

    r = gw.post(f"/api/watch/{bid}/token", headers=user)
    assert r.status_code == 410 and r.json()["detail"] == "broadcast_finished"
    r = gw.post(f"/api/broadcasts/{bid}/purchase", headers=user, json={"card_number": CARD})
    assert r.status_code == 410
