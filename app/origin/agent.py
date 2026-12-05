"""90+ origin agent: turns scheduled broadcasts into fake-live HLS streams.

Loop: poll GET /api/internal/broadcasts/upcoming every POLL_INTERVAL_S. For each broadcast a worker thread
  1. caches matches/<slug>/video.mp4 from the media bucket (once per object generation),
  2. waits for starts_at, then runs `ffmpeg -re [-ss offset] -i video.mp4 -c copy -f hls` into
     HLS_ROOT/<id>/index.m3u8 (2 s segments, window 6, old segments deleted, ENDLIST at the end),
  3. reports started (first playlist written) / finished (ffmpeg exit 0) to the api, or interrupted when it
     gives up before ends_at (video missing/corrupt, restarts exhausted; the api then refunds the tickets),
  4. restarts ffmpeg with the current offset if it dies early (bounded), and
  5. removes HLS_ROOT/<id>/ HLS_RETENTION_S after the end.
A late start (agent restarted / joined while live) seeks to now - starts_at, so the stream still ends at ends_at.
Logs are one JSON object per line.
"""
import collections
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

import requests

API = os.environ.get("API_BASE_URL", "http://api:8000").rstrip("/")
SECRET = os.environ.get("INTERNAL_SECRET", "")
BUCKET = os.environ.get("MEDIA_BUCKET", "ninetyplus-media")
HLS_ROOT = os.environ.get("HLS_ROOT", "/var/www/hls")
CACHE_DIR = os.environ.get("CACHE_DIR", "/var/cache/ninetyplus")
POLL_S = float(os.environ.get("POLL_INTERVAL_S", "5"))
RETENTION_S = float(os.environ.get("HLS_RETENTION_S", "600"))
MAX_RESTARTS = int(os.environ.get("MAX_RESTARTS", "5"))
MISSING_GRACE_S = float(os.environ.get("MISSING_VIDEO_GRACE_S", "10"))  # keep retrying a download this long past starts_at
SEG_S = 2

_log_lock = threading.Lock()


def log(event, **kw):
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": event, **kw}
    with _log_lock:
        print(json.dumps(rec, default=str), flush=True)


def now():
    return time.time()


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# ---------------------------------------------------------------- api
def api_get_upcoming():
    r = requests.get(f"{API}/api/internal/broadcasts/upcoming",
                     headers={"X-Internal-Secret": SECRET}, timeout=5)
    r.raise_for_status()
    return r.json()


def report(bid, what, give_up_after_s=1800):
    """POST started/finished/interrupted in the background, retrying with backoff. Never raises."""
    def run():
        delay, deadline = 1.0, now() + give_up_after_s
        while not STOP.is_set():
            try:
                r = requests.post(f"{API}/api/internal/broadcasts/{bid}/{what}",
                                  headers={"X-Internal-Secret": SECRET}, timeout=5)
                if r.status_code == 200:
                    log(f"{what}_reported", bid=bid, body=r.json())
                    return
                if r.status_code in (404, 409):   # unknown broadcast / interrupted after its end: no point retrying
                    log(f"{what}_report_failed", bid=bid, status=r.status_code, final=True)
                    return
                err = f"HTTP {r.status_code}"
            except Exception as e:  # noqa: BLE001
                err = str(e)
            if now() > deadline:
                log(f"{what}_report_failed", bid=bid, error=err, final=True)
                return
            log(f"{what}_report_retry", bid=bid, error=err, retry_in_s=delay)
            STOP.wait(delay)
            delay = min(delay * 2, 30)
    threading.Thread(target=run, daemon=True, name=f"report-{bid}-{what}").start()


# ---------------------------------------------------------------- media cache
_gcs = None
_slug_locks = collections.defaultdict(threading.Lock)
_slug_locks_guard = threading.Lock()


def gcs():
    global _gcs
    if _gcs is None:
        from google.cloud import storage
        if os.environ.get("STORAGE_EMULATOR_HOST"):
            from google.auth.credentials import AnonymousCredentials
            _gcs = storage.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT", "local"),
                                  credentials=AnonymousCredentials())
        else:
            _gcs = storage.Client()
    return _gcs


def ensure_video(slug):
    """Return the local path of matches/<slug>/video.mp4, downloading it if missing or changed."""
    d = os.path.join(CACHE_DIR, slug)
    path, gen_file = os.path.join(d, "video.mp4"), os.path.join(d, "generation")
    with _slug_locks_guard:
        lock = _slug_locks[slug]
    with lock:
        cached_gen = open(gen_file).read().strip() if os.path.exists(gen_file) else None
        try:
            blob = gcs().bucket(BUCKET).get_blob(f"matches/{slug}/video.mp4", timeout=10)
        except Exception as e:  # noqa: BLE001
            if cached_gen and os.path.exists(path):
                log("download_check_failed_using_cache", slug=slug, error=str(e))
                return path
            raise
        if blob is None:
            raise FileNotFoundError(f"gs://{BUCKET}/matches/{slug}/video.mp4 not found")
        gen = str(blob.generation)
        if gen == cached_gen and os.path.exists(path):
            return path
        os.makedirs(d, exist_ok=True)
        tmp = path + ".part"
        t0 = now()
        # Fresh Blob object: its download URL comes from the client endpoint, not the stored mediaLink
        # (fake-gcs advertises localhost:4443 there, which is wrong inside the container).
        gcs().bucket(BUCKET).blob(blob.name, generation=blob.generation).download_to_filename(
            tmp, timeout=(10, 300))
        os.replace(tmp, path)   # running ffmpeg keeps the old inode open
        with open(gen_file, "w") as f:
            f.write(gen)
        log("download", slug=slug, bytes=os.path.getsize(path), generation=gen, seconds=round(now() - t0, 2))
        return path


# ---------------------------------------------------------------- workers
STOP = threading.Event()
workers = {}            # bid -> Worker (alive or recently finished; owns HLS_ROOT/<bid>)
workers_lock = threading.Lock()


class Worker(threading.Thread):
    def __init__(self, b):
        super().__init__(daemon=True, name=f"bcast-{b['id']}")
        self.bid = b["id"]
        self.slug = b["slug"]
        self.starts_at = parse_ts(b["starts_at"])
        self.ends_at = parse_ts(b["ends_at"])
        self.dir = os.path.join(HLS_ROOT, str(self.bid))
        self.proc = None
        self.done = False

    def run(self):
        try:
            self._run()
        except Exception as e:  # noqa: BLE001  one bad broadcast must not kill the agent
            log("worker_error", bid=self.bid, slug=self.slug, error=repr(e))
        finally:
            self.done = True

    def _run(self):
        video = None
        while video is None:          # download ahead of starts_at; keep trying until ends_at
            if STOP.is_set():
                return
            try:
                video = ensure_video(self.slug)
            except Exception as e:  # noqa: BLE001
                if now() >= self.ends_at:
                    log("skipped", bid=self.bid, slug=self.slug, reason="no_video_before_end", error=str(e))
                    return
                if now() >= self.starts_at + MISSING_GRACE_S:
                    log("gave_up", bid=self.bid, slug=self.slug, reason="no_video", error=str(e))
                    report(self.bid, "interrupted")
                    return
                log("download_failed", bid=self.bid, slug=self.slug, error=str(e), retry_in_s=POLL_S)
                STOP.wait(POLL_S)

        while now() < self.starts_at:
            if STOP.wait(min(0.2, max(0.0, self.starts_at - now()))):
                return
        if now() >= self.ends_at:
            log("skipped", bid=self.bid, slug=self.slug, reason="already_ended")
            return

        shutil.rmtree(self.dir, ignore_errors=True)   # stale output from an earlier agent run
        os.makedirs(self.dir, exist_ok=True)
        attempt, reported_started = 0, False
        while True:
            offset = max(0.0, now() - self.starts_at)
            rc, tail = self._ffmpeg(video, offset, restart=attempt > 0, attempt=attempt,
                                    report_started=not reported_started)
            reported_started = reported_started or os.path.exists(os.path.join(self.dir, "index.m3u8"))
            if STOP.is_set():
                return
            if rc == 0:
                log("finished", bid=self.bid, slug=self.slug, late_by_s=round(now() - self.ends_at, 2))
                report(self.bid, "finished")
                break
            remaining = self.ends_at - now()
            if remaining > SEG_S and attempt < MAX_RESTARTS:
                attempt += 1
                log("restart", bid=self.bid, slug=self.slug, rc=rc, attempt=attempt, max=MAX_RESTARTS,
                    remaining_s=round(remaining, 1), ffmpeg_tail=tail)
                STOP.wait(1)
                continue
            # gave up (or died in the last seconds): close the playlist so players stop cleanly
            self._append_endlist()
            log("gave_up" if remaining > SEG_S else "finished", bid=self.bid, slug=self.slug, rc=rc,
                attempts=attempt, remaining_s=round(remaining, 1), ffmpeg_tail=tail)
            # spec 15.1: giving up at any point before ends_at is an interruption (no tolerance)
            report(self.bid, "interrupted" if now() < self.ends_at else "finished")
            break

        end = now()
        while now() < end + RETENTION_S:
            if STOP.wait(1):
                return
        shutil.rmtree(self.dir, ignore_errors=True)
        log("cleanup", bid=self.bid, slug=self.slug)

    def _ffmpeg(self, video, offset, restart, attempt, report_started):
        start_number = int(offset // SEG_S) + (1 if restart else 0)   # monotonic segment names
        flags = "delete_segments+temp_file" + ("+discont_start" if restart else "")
        cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-re"]
        if offset > 0:
            cmd += ["-ss", f"{offset:.3f}"]
        cmd += ["-i", video, "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",   # skip data (tmcd) streams: they stall the muxer
                "-output_ts_offset", f"{offset:.3f}",
                "-f", "hls", "-hls_time", str(SEG_S), "-hls_list_size", "6",
                "-hls_flags", flags, "-start_number", str(start_number),
                "-hls_segment_filename", os.path.join(self.dir, "seg_%06d.ts"),
                os.path.join(self.dir, "index.m3u8")]
        log("start", bid=self.bid, slug=self.slug, offset_s=round(offset, 2), attempt=attempt,
            starts_at=self.starts_at, ends_at=self.ends_at, start_number=start_number)
        tail = collections.deque(maxlen=10)
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, text=True, errors="replace")
        reader = threading.Thread(target=lambda: [tail.append(l.rstrip()) for l in self.proc.stderr],
                                  daemon=True)
        reader.start()
        playlist = os.path.join(self.dir, "index.m3u8")
        while self.proc.poll() is None:
            if report_started and os.path.exists(playlist):
                report_started = False
                log("started", bid=self.bid, slug=self.slug, offset_s=round(offset, 2))
                report(self.bid, "started")
            if STOP.wait(0.25):
                self.stop_ffmpeg()
        reader.join(timeout=2)
        return self.proc.returncode, list(tail)

    def _append_endlist(self):
        p = os.path.join(self.dir, "index.m3u8")
        try:
            with open(p) as f:
                if "#EXT-X-ENDLIST" in f.read():
                    return
            with open(p, "a") as f:
                f.write("#EXT-X-ENDLIST\n")
        except OSError:
            pass

    def stop_ffmpeg(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def janitor():
    """Remove HLS dirs no worker owns (e.g. left by a previous agent run) once they are stale."""
    try:
        names = os.listdir(HLS_ROOT)
    except OSError:
        return
    with workers_lock:
        owned = {str(b) for b in workers}
    for name in names:
        d = os.path.join(HLS_ROOT, name)
        if name in owned or not os.path.isdir(d):
            continue
        try:
            newest = max([os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d)] or [os.path.getmtime(d)])
        except OSError:
            continue
        if now() - newest > RETENTION_S:
            shutil.rmtree(d, ignore_errors=True)
            log("cleanup", bid=name, reason="orphan")


def poll_once():
    try:
        items = api_get_upcoming()
    except Exception as e:  # noqa: BLE001
        log("poll_failed", error=str(e))
        return
    with workers_lock:
        for b in items:
            if b["id"] in workers:
                continue
            try:
                w = Worker(b)
            except Exception as e:  # noqa: BLE001
                log("bad_broadcast", item=b, error=repr(e))
                continue
            workers[b["id"]] = w
            log("scheduled", bid=w.bid, slug=w.slug, starts_at=b["starts_at"], ends_at=b["ends_at"],
                starts_in_s=round(w.starts_at - now(), 1))
            w.start()
        # forget finished workers once their broadcast is past the api's window (so they are never restarted)
        for bid in [k for k, w in workers.items() if w.done and now() > w.ends_at + 60]:
            del workers[bid]


def main():
    def on_signal(signum, _frame):
        log("shutdown", signal=signum)
        STOP.set()
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    os.makedirs(HLS_ROOT, exist_ok=True)
    os.makedirs(CACHE_DIR, exist_ok=True)
    log("agent_up", api=API, bucket=BUCKET, hls_root=HLS_ROOT, cache_dir=CACHE_DIR, poll_s=POLL_S,
        retention_s=RETENTION_S, emulator=os.environ.get("STORAGE_EMULATOR_HOST"))
    while not STOP.is_set():
        poll_once()
        janitor()
        STOP.wait(POLL_S)
    with workers_lock:
        for w in workers.values():
            w.stop_ffmpeg()
    sys.exit(0)


if __name__ == "__main__":
    main()
