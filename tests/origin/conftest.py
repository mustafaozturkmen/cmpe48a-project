"""Fixtures for the origin black-box suite (written from docs/backend-spec.md + the origin contract).

The origin uses the real wall clock, so broadcasts are created with real times via
/api/internal/schedule/extend. Each scenario ("phase") is a module-scoped fixture that creates its
broadcasts, records every playlist the origin serves (Watcher) and returns the observations; tests
then assert on them. Phases run one after another so at most 3 broadcasts are live at once.
"""
import base64
import hashlib
import os
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

API_URL = os.environ.get("API_URL", "http://localhost:18100").rstrip("/")
ORIGIN_URL = os.environ.get("ORIGIN_URL", "http://localhost:18082").rstrip("/")
EDGE_URL = os.environ.get("EDGE_URL", "http://localhost:18081").rstrip("/")
GCS_URL = os.environ.get("GCS_URL", "http://localhost:14443").rstrip("/")
INTERNAL_SECRET = os.environ.get("INTERNAL_SECRET", "test-internal-secret")
WATCH_TOKEN_SECRET = os.environ.get("WATCH_TOKEN_SECRET", "test-watch-secret")
BUCKET = "ninetyplus-media"
COMPOSE = ["docker", "compose", "-f", os.environ.get("ORIGIN_COMPOSE", "tests/docker-compose.origin.yml"),
           "-p", os.environ.get("ORIGIN_PROJECT", "ninetyplus-origin-test")]
REPO = Path(__file__).resolve().parents[2]
INTERNAL = {"X-Internal-Secret": INTERNAL_SECRET}
RETENTION_S = 8      # HLS_RETENTION_S in the compose file
TOL = 4.0            # seconds of tolerance on start/end times

_videos = {}


def now():
    return time.time()


def iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def compose(*args, check=True):
    return subprocess.run(COMPOSE + list(args), cwd=REPO, capture_output=True, text=True, check=check)


def sql(q):
    r = compose("exec", "-T", "postgres", "psql", "-U", "ninetyplus", "-d", "ninetyplus", "-tAc", q)
    return r.stdout.strip()


def report_times(bid):
    """(started_at, finished_at) as epoch floats or None, read from the DB."""
    out = sql(f"select coalesce(extract(epoch from started_at)::text,''), "
              f"coalesce(extract(epoch from finished_at)::text,'') from broadcasts where id={int(bid)}")
    s, f = (out.split("|") + ["", ""])[:2]
    return (float(s) if s else None, float(f) if f else None)


def make_video(duration, tmp):
    """Short H.264/AAC clip, keyframe every 2 s (cached per duration)."""
    if duration in _videos:
        return _videos[duration]
    p = Path(tmp) / f"clip-{duration}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", f"testsrc=size=320x180:rate=25:duration={duration}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", "50", "-keyint_min", "50",
                    "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
                    "-shortest", "-movflags", "+faststart", str(p)], check=True)
    _videos[duration] = p
    return p


def gcs_put(name, data, ctype="application/octet-stream"):
    r = httpx.post(f"{GCS_URL}/upload/storage/v1/b/{BUCKET}/o", params={"uploadType": "media", "name": name},
                   content=data, headers={"Content-Type": ctype}, timeout=60)
    assert r.status_code == 200, r.text


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=API_URL, timeout=30) as c:
        r = c.post("/api/internal/test/reset", headers=INTERNAL)
        assert r.status_code == 200, r.text
        g = httpx.post(f"{GCS_URL}/storage/v1/b", json={"name": BUCKET}, timeout=30)
        assert g.status_code in (200, 409), g.text
        yield c


@pytest.fixture(scope="session")
def vids(tmp_path_factory):
    d = tmp_path_factory.mktemp("clips")
    return lambda n: make_video(n, d)


def new_match(api, vids, duration, video="ok"):
    """Register a ready match; video = 'ok' (synthetic clip), 'missing' or 'corrupt'."""
    slug = f"o-{uuid.uuid4().hex[:10]}"
    if video == "ok":
        gcs_put(f"matches/{slug}/video.mp4", vids(duration).read_bytes(), "video/mp4")
    elif video == "corrupt":
        gcs_put(f"matches/{slug}/video.mp4", os.urandom(200_000), "video/mp4")
    meta = {"slug": slug, "title": slug, "home_team": "Home", "away_team": "Away", "home_color": "#112233",
            "away_color": "#445566", "competition": "Test", "duration_s": duration, "price_cents": 100}
    r = api.post("/api/internal/match-ready", json={"meta": meta, "events": []}, headers=INTERNAL)
    assert r.status_code == 200, r.text
    return r.json()["match_id"], slug


def schedule(api, items):
    """items: [(match_id, starts_at_epoch)] -> list of created broadcasts (dicts with epoch starts/ends)."""
    r = api.post("/api/internal/schedule/extend", headers=INTERNAL,
                 json={"broadcasts": [{"match_id": m, "starts_at": iso(s)} for m, s in items]})
    assert r.status_code == 200, r.text
    assert not r.json()["rejected"], r.json()
    out = []
    for b in r.json()["created"]:
        out.append({"id": b["id"], "starts": ts(b["starts_at"]), "ends": ts(b["ends_at"])})
    return out


class Watcher(threading.Thread):
    """Polls /live/<id>/index.m3u8 on the origin every 0.4 s and records (t, status, body)."""

    def __init__(self, bid):
        super().__init__(daemon=True)
        self.bid, self.snaps, self.stop_evt = bid, [], threading.Event()
        self.first_segment = None
        self.segment_probe = None

    def run(self):
        with httpx.Client(base_url=ORIGIN_URL, timeout=3) as c:
            while not self.stop_evt.is_set():
                t = now()
                try:
                    r = c.get(f"/live/{self.bid}/index.m3u8")
                    self.snaps.append((t, r.status_code, r.text if r.status_code == 200 else ""))
                    if r.status_code == 200 and self.first_segment is None:
                        segs = segments(r.text)
                        if segs:
                            self.first_segment = segs[0]
                            s = c.get(f"/live/{self.bid}/{segs[0]}")
                            self.segment_probe = (s.status_code, s.content)
                except httpx.HTTPError as e:
                    self.snaps.append((t, -1, str(e)))
                time.sleep(0.4)

    def stop(self):
        self.stop_evt.set()
        self.join(5)

    @property
    def ok(self):
        return [(t, b) for t, s, b in self.snaps if s == 200 and "#EXTM3U" in b]

    def first_playlist(self):
        ok = self.ok
        return ok[0][0] if ok else None

    def endlist_at(self):
        for t, b in self.ok:
            if "#EXT-X-ENDLIST" in b:
                return t
        return None


def segments(text):
    return [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")]


def media_seq(text):
    for l in text.splitlines():
        if l.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            return int(l.split(":", 1)[1])
    return 0


def wait_until(t):
    d = t - now()
    if d > 0:
        time.sleep(d)


def run_phase(api, vids, specs, actions=(), tail=3.0):
    """specs: [(name, duration, start_offset_s, video)] -> {name: {...broadcast, watcher}}.
    actions: [(offset_from_phase_start, callable)] run at those times. Waits until every broadcast
    ended + tail seconds (and until finished is reported, up to 15 s more)."""
    t0 = now()
    matches = {n: new_match(api, vids, d, v) for n, d, _, v in specs}
    base = now()
    created = schedule(api, [(matches[n][0], base + off) for n, _, off, _ in specs])
    res = {}
    for (n, d, off, v), b in zip(specs, created):
        w = Watcher(b["id"])
        w.start()
        res[n] = dict(b, slug=matches[n][1], duration=d, video=v, watcher=w, base=base)
    for off, fn in sorted(actions, key=lambda a: a[0]):
        wait_until(base + off)
        fn(res)
    wait_until(max(b["ends"] for b in res.values()) + tail)
    deadline = now() + 15
    while now() < deadline and any(report_times(b["id"])[1] is None for b in res.values()
                                   if b["video"] == "ok" and b["ends"] > base):
        time.sleep(1)
    for b in res.values():
        b["watcher"].stop()
        b["reported"] = report_times(b["id"])
    return res


def sign(bid, expires):
    raw = hashlib.md5(f"{expires}/live/{bid}/ {WATCH_TOKEN_SECRET}".encode()).digest()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


# --------------------------------------------------------------------- phases

@pytest.fixture(scope="module")
def basic(api, vids, tmp_path_factory):
    """A: normal (starts +6 s, 20 s, so the first segments get deleted). B: late join (started 6 s ago, 16 s). C: already over (never start).
    Also checks the download cache 2 s before A starts and grabs a signed edge URL while A is live."""
    extra = {}

    def cache_check(res):
        r = compose("exec", "-T", "origin", "sh", "-c",
                    "find \"${CACHE_DIR:-/tmp/origin-cache}\" -type f -exec stat -c %s {} + 2>/dev/null", check=False)
        extra["cache_sizes"] = [int(x) for x in r.stdout.split()]
        extra["video_size"] = vids(20).stat().st_size

    def edge_check(res):
        a = res["A"]
        exp = int(a["ends"]) + 60
        with httpx.Client(base_url=EDGE_URL, timeout=5) as c:
            good = c.get(f"/live/{a['id']}/index.m3u8", params={"md5": sign(a["id"], exp), "expires": exp})
            seg = None
            if good.status_code == 200 and segments(good.text):
                seg = c.get(f"/live/{a['id']}/{segments(good.text)[-1]}",
                            params={"md5": sign(a["id"], exp), "expires": exp}).status_code
            # A player resolves segment lines relative to the playlist URL, without our params.
            relative = None
            if good.status_code == 200 and segments(good.text):
                relative = c.get(str(httpx.URL(f"{EDGE_URL}/live/{a['id']}/").join(segments(good.text)[-1]))).status_code
            extra["edge"] = {
                "good": good.status_code, "good_body": good.text[:2000], "segment": seg, "relative": relative,
                "unsigned": c.get(f"/live/{a['id']}/index.m3u8").status_code,
                "bad_md5": c.get(f"/live/{a['id']}/index.m3u8",
                                 params={"md5": sign(a["id"], exp + 1), "expires": exp}).status_code,
                "expired": c.get(f"/live/{a['id']}/index.m3u8",
                                 params={"md5": sign(a["id"], int(now()) - 5), "expires": int(now()) - 5}).status_code,
                "other_bid": c.get(f"/live/{a['id']}/index.m3u8",
                                   params={"md5": sign(a["id"] + 1000, exp), "expires": exp}).status_code,
            }

    res = run_phase(api, vids, [("A", 20, 6, "ok"), ("B", 16, -6, "ok"), ("C", 12, -40, "ok")],
                    actions=[(4, cache_check), (12, edge_check)])
    res["extra"] = extra
    return res


@pytest.fixture(scope="module")
def concurrent3(api, vids, basic):
    return run_phase(api, vids, [("X", 12, 3, "ok"), ("Y", 12, 3, "ok"), ("Z", 12, 3, "ok")])


@pytest.fixture(scope="module")
def bad_and_kill(api, vids, concurrent3):
    """M: missing video, R: corrupt video, K: good one whose ffmpeg is killed 5 s into the broadcast."""
    def kill(res):
        k = res["K"]["id"]
        res["K"]["kill"] = compose("exec", "-T", "origin", "sh", "-c",
                                   "for p in /proc/[0-9]*; do [ \"$(cat $p/comm 2>/dev/null)\" = ffmpeg ] || continue; "
                                   f"tr '\\0' ' ' < $p/cmdline | grep -q '/{k}/' && kill -9 ${{p#/proc/}} && echo killed; done",
                                   check=False).stdout
    return run_phase(api, vids, [("M", 12, 2, "missing"), ("R", 12, 2, "corrupt"), ("K", 16, 3, "ok")],
                     actions=[(8, kill)])


@pytest.fixture(scope="module")
def restarted(api, vids, bad_and_kill):
    """Origin container restarted 5 s into a 16 s broadcast."""
    return run_phase(api, vids, [("S", 16, 3, "ok")], actions=[(8, lambda r: compose("restart", "-t", "2", "origin"))])


@pytest.fixture(scope="module")
def api_down(api, vids, restarted):
    """api stopped from +6 s to +26 s. P (+3 s, 12 s) ends during the outage; Q starts during it (+10 s)."""
    def down(_):
        compose("stop", "-t", "1", "api")

    def up(_):
        compose("start", "api")
        for _ in range(60):
            try:
                if httpx.get(f"{API_URL}/healthz", timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.5)

    try:
        return run_phase(api, vids, [("P", 12, 3, "ok"), ("Q", 12, 10, "ok")],
                         actions=[(6, down), (26, up)], tail=4)
    finally:
        compose("start", "api", check=False)
