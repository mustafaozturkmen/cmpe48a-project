"""Happy path of a viewer: catalog -> schedule -> buy -> watch (HLS via video-edge) -> live stats."""
import subprocess
import time
from urllib.parse import urlsplit

import httpx

from conftest import CARD, SCHEDULER, REPO, now, parse, signed_playlist


def test_uploaded_matches_are_registered(gw):
    """up-local.sh pushed every media/ match through fn-on-match-upload; all must be ready in the catalog."""
    local = {p.stem for p in (REPO / "media" / "videos").glob("*.mp4")}
    r = gw.get("/api/matches")
    assert r.status_code == 200
    slugs = {m["slug"] for m in r.json()}
    assert local and local <= slugs, f"missing in catalog: {local - slugs}"
    assert all(65 <= m["duration_s"] <= 100 for m in r.json() if m["slug"] in local)


def test_start_now_and_scheduler_fill_the_schedule(gw, internal):
    r = gw.post("/api/internal/broadcasts/start-now", headers=internal)
    assert r.status_code == 201, r.text
    created = {b["id"] for b in r.json()["created"]}
    assert len(created) == 2
    # one scheduler tick (what the cron container does every 60 s)
    assert httpx.post(SCHEDULER, timeout=30).status_code == 200
    s = gw.get("/api/schedule").json()
    live = {b["id"] for b in s["live"]}
    assert created <= live
    assert len(s["upcoming"]) >= 3
    soon = [b for b in s["upcoming"] if (parse(b["starts_at"]) - now()).total_seconds() <= 20 * 60]
    assert len(soon) >= 3


def test_buy_watch_and_play(gw, user, internal, ffmpeg):
    bid = gw.post("/api/internal/broadcasts/start-now", headers=internal).json()["created"][0]["id"]
    assert gw.post(f"/api/watch/{bid}/token", headers=user).status_code == 403  # no ticket yet
    r = gw.post(f"/api/broadcasts/{bid}/purchase", headers=user, json={"card_number": CARD})
    assert r.status_code == 201, r.text
    assert any(b["id"] == bid and b["has_ticket"] for b in gw.get("/api/schedule", headers=user).json()["live"])
    r = gw.post(f"/api/watch/{bid}/token", headers=user)
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    query = urlsplit(url).query
    assert url.startswith(f"/live/{bid}/index.m3u8?md5=")

    playlist = signed_playlist(gw, url)
    segs = [ln for ln in playlist.splitlines() if ln and not ln.startswith("#")]
    assert segs and all(ln.endswith(".ts?" + query) for ln in segs), playlist
    assert gw.get(f"/live/{bid}/{segs[-1]}").status_code == 200

    # refusals: no signature, tampered signature, signature of another broadcast
    assert gw.get(f"/live/{bid}/index.m3u8").status_code == 403
    assert gw.get(f"/live/{bid}/{segs[-1].split('?')[0]}").status_code == 403
    assert gw.get(url.replace("md5=", "md5=AAAA")).status_code == 403
    assert gw.get(f"/live/{bid + 1}/index.m3u8?{query}").status_code == 403

    # the "player": ffmpeg must decode a few seconds of the signed live stream
    out = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(gw.base_url).rstrip("/") + url,
                          "-t", "6", "-f", "null", "-"], capture_output=True, text=True, timeout=90)
    assert out.returncode == 0, out.stderr


def test_live_stats_advance(gw, internal):
    bid = gw.post("/api/internal/broadcasts/start-now", headers=internal).json()["created"][0]["id"]
    a = gw.get(f"/stats/broadcasts/{bid}").json()
    time.sleep(5)  # > CACHE_TTL_S (2 s)
    b = gw.get(f"/stats/broadcasts/{bid}").json()
    assert a["status"] == b["status"] == "live"
    assert b["elapsed_s"] > a["elapsed_s"]
    assert b["minute"] >= a["minute"] and b["minute"] > 0
    assert set(b["score"]) == {"home", "away"}
    assert len(b["events"]) >= len(a["events"])

