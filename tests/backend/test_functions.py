"""Black-box tests of the two Cloud Function entry points (spec sections 10, 11, C16).

Each function runs in a real `functions-framework` subprocess; the api is a tiny fake (stdlib http.server in a
thread) and the bucket is a stub of the GCS JSON API reached through STORAGE_EMULATOR_HOST. No stack needed.
"""
import contextlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx
import pytest

for mod in ("functions_framework", "requests", "google.cloud.storage"):
    try:
        found = importlib.util.find_spec(mod)
    except ModuleNotFoundError:
        found = None
    if found is None:
        pytest.skip(f"{mod} is not installed (see tests/requirements.txt)", allow_module_level=True)

REPO = Path(__file__).resolve().parents[2]
SECRET = "fn-test-secret"


# ------------------------------------------------------------------ fakes
class Fake(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, handler):
        super().__init__(("127.0.0.1", 0), handler)
        self.calls = []
        self.responses = {}
        self.objects = {}
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    def reset(self):
        self.calls.clear()
        self.responses.clear()


class ApiHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = raw
        path = urlparse(self.path).path
        self.server.calls.append({"method": self.command, "path": path, "body": body,
                                  "secret": self.headers.get("X-Internal-Secret")})
        status, payload = self.server.responses.get((self.command, path), (None, None))
        if status is None:
            if path.endswith("/schedule/state"):
                status, payload = 200, {"now": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
                                        "matches": [{"id": 1, "slug": "m1", "duration_s": 90},
                                                    {"id": 2, "slug": "m2", "duration_s": 90},
                                                    {"id": 3, "slug": "m3", "duration_s": 90}],
                                        "broadcasts": []}
            elif path.endswith("/schedule/extend"):
                items = (body or {}).get("broadcasts", [])
                status, payload = 200, {"created": [{"id": i, "match_id": b["match_id"], "starts_at": b["starts_at"],
                                                     "ends_at": b["starts_at"]} for i, b in enumerate(items)],
                                        "rejected": []}
            else:
                status, payload = 200, {"match_id": 1, "events": len((body or {}).get("events", []))}
        out = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = _go


class GcsHandler(BaseHTTPRequestHandler):
    """Minimal GCS JSON API: object media + metadata."""
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        parts = [unquote(p) for p in u.path.split("/") if p]
        # /storage/v1/b/<bucket>/o/<object> or /download/storage/v1/b/<bucket>/o/<object>
        try:
            i = parts.index("b")
            bucket, obj = parts[i + 1], "/".join(parts[i + 3:])
        except (ValueError, IndexError):
            self.send_error(404)
            return
        self.server.calls.append({"bucket": bucket, "object": obj, "query": u.query})
        data = self.server.objects.get((bucket, obj))
        if data is None:
            body = json.dumps({"error": {"code": 404, "message": "No such object"}}).encode()
            self.send_response(404)
        elif "alt=media" in u.query or parts[0] == "download":
            body = data
            self.send_response(200)
        else:
            body = json.dumps({"name": obj, "bucket": bucket, "size": str(len(data)), "generation": "1"}).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def run_function(directory, target, signature, env):
    port = free_port()
    full_env = {**os.environ, "PYTHONUNBUFFERED": "1", **env}
    proc = subprocess.Popen(
        [sys.executable, "-m", "functions_framework", "--target", target, "--signature-type", signature,
         "--port", str(port), "--host", "127.0.0.1", "--source", str(REPO / "functions" / directory / "main.py")],
        cwd=str(REPO / "functions" / directory), env=full_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out_lines = []
    threading.Thread(target=lambda: [out_lines.append(l.decode(errors="replace")) for l in proc.stdout],
                     daemon=True).start()
    try:
        deadline = time.time() + 30
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                if proc.poll() is not None or time.time() > deadline:
                    pytest.fail(f"function {directory} did not start: {''.join(out_lines)[-800:]}")
                time.sleep(0.2)
        run_function.last_output = out_lines
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="module")
def fake_api():
    s = Fake(ApiHandler)
    yield s
    s.shutdown()


@pytest.fixture(scope="module")
def fake_gcs():
    s = Fake(GcsHandler)
    yield s
    s.shutdown()


@pytest.fixture(autouse=True)
def _clear(fake_api, fake_gcs):
    fake_api.reset()
    fake_gcs.calls.clear()
    fake_gcs.objects.clear()
    yield


@pytest.fixture(scope="module")
def sched_url(fake_api):
    env = {"API_BASE_URL": fake_api.url, "INTERNAL_SECRET": SECRET, "PROJECT_ID": "local", "ZONE": "local",
           "ORIGIN_VM": ""}
    with run_function("broadcast-scheduler", "broadcast_tick", "http", env) as u:
        yield u


@pytest.fixture(scope="module")
def sched_down_url():
    env = {"API_BASE_URL": f"http://127.0.0.1:{free_port()}", "INTERNAL_SECRET": SECRET, "PROJECT_ID": "local",
           "ZONE": "local", "ORIGIN_VM": ""}
    with run_function("broadcast-scheduler", "broadcast_tick", "http", env) as u:
        yield u


@pytest.fixture(scope="module")
def upload_url(fake_api, fake_gcs):
    env = {"API_BASE_URL": fake_api.url, "INTERNAL_SECRET": SECRET, "STORAGE_EMULATOR_HOST": fake_gcs.url,
           "GOOGLE_CLOUD_PROJECT": "local"}
    with run_function("on-match-upload", "on_match_upload", "cloudevent", env) as u:
        yield u


# ------------------------------------------------------------------ broadcast_tick
def test_tick_happy_path_posts_extend(sched_url, fake_api):
    r = httpx.post(sched_url, timeout=30)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "created" in body and "rejected" in body
    posts = [c for c in fake_api.calls if c["path"].endswith("/schedule/extend")]
    assert len(posts) == 1
    assert posts[0]["secret"] == SECRET
    items = posts[0]["body"]["broadcasts"]
    assert items and all(set(i) == {"match_id", "starts_at"} for i in items)
    assert {i["match_id"] for i in items} <= {1, 2, 3}
    assert any(c["method"] == "GET" and c["path"].endswith("/schedule/state") for c in fake_api.calls)


def test_tick_no_ready_matches_posts_nothing_harmful(sched_url, fake_api):
    fake_api.responses[("GET", "/api/internal/schedule/state")] = (
        200, {"now": "2030-01-01T12:00:00+00:00", "matches": [], "broadcasts": []})
    r = httpx.post(sched_url, timeout=30)
    assert r.status_code == 200
    for c in fake_api.calls:
        if c["path"].endswith("/schedule/extend"):
            assert c["body"]["broadcasts"] == []


def test_tick_api_down_returns_502_json(sched_down_url):
    r = httpx.post(sched_down_url, timeout=60)
    assert r.status_code == 502, r.text
    assert "error" in r.json()


def test_tick_api_5xx_returns_502_json(sched_url, fake_api):
    fake_api.responses[("GET", "/api/internal/schedule/state")] = (500, {"detail": "boom"})
    r = httpx.post(sched_url, timeout=30)
    assert r.status_code == 502 and "error" in r.json()


def test_tick_extend_5xx_returns_502(sched_url, fake_api):
    fake_api.responses[("POST", "/api/internal/schedule/extend")] = (503, {"detail": "down"})
    r = httpx.post(sched_url, timeout=30)
    assert r.status_code == 502 and "error" in r.json()


# ------------------------------------------------------------------ on_match_upload
BUCKET = "test-bucket"
META = {"slug": "abc-1", "title": "T", "home_team": "H", "away_team": "A", "home_color": "#FF0000",
        "away_color": "#0000FF", "competition": "C", "duration_s": 90, "price_cents": 500}
EVENTS = [{"video_t": 1.5, "minute": 1, "type": "goal", "team": "home", "player": "X", "detail": {}}]


def send(url, name, bucket=BUCKET):
    ce = {"specversion": "1.0", "type": "google.cloud.storage.object.v1.finalized",
          "source": f"//storage.googleapis.com/projects/_/buckets/{bucket}", "id": "1",
          "subject": f"objects/{name}", "time": "2030-01-01T12:00:00Z", "datacontenttype": "application/json",
          "data": {"bucket": bucket, "name": name, "contentType": "application/json", "generation": "1"}}
    return httpx.post(url, content=json.dumps(ce), timeout=30,
                      headers={"Content-Type": "application/cloudevents+json"})


def match_ready_posts(fake_api):
    return [c for c in fake_api.calls if c["path"] == "/api/internal/match-ready"]


def put(fake_gcs, name, obj, bucket=BUCKET):
    fake_gcs.objects[(bucket, name)] = obj if isinstance(obj, bytes) else json.dumps(obj).encode()


def test_upload_happy_path(upload_url, fake_api, fake_gcs):
    put(fake_gcs, "matches/abc-1/meta.json", META)
    put(fake_gcs, "matches/abc-1/events.json", EVENTS)
    r = send(upload_url, "matches/abc-1/meta.json")
    assert r.status_code < 300, r.text
    posts = match_ready_posts(fake_api)
    assert len(posts) == 1
    assert posts[0]["secret"] == SECRET
    assert posts[0]["body"] == {"meta": META, "events": EVENTS}


def test_upload_missing_events_posts_empty_list(upload_url, fake_api, fake_gcs):
    put(fake_gcs, "matches/abc-1/meta.json", META)
    r = send(upload_url, "matches/abc-1/meta.json")
    assert r.status_code < 300, r.text
    posts = match_ready_posts(fake_api)
    assert len(posts) == 1 and posts[0]["body"]["events"] == []


@pytest.mark.parametrize("name", ["matches/abc-1/video.mp4", "matches/abc-1/events.json",
                                  "matches/abc-1/meta.json.bak", "other/abc-1/meta.json",
                                  "matches/abc-1/sub/meta.json", "matches/ABC/meta.json", "meta.json"])
def test_upload_ignores_other_objects(upload_url, fake_api, fake_gcs, name):
    put(fake_gcs, name, META)
    r = send(upload_url, name)
    assert r.status_code < 400, r.text
    assert match_ready_posts(fake_api) == []


def test_upload_invalid_meta_json_skipped(upload_url, fake_api, fake_gcs):
    put(fake_gcs, "matches/abc-1/meta.json", b"{not json")
    r = send(upload_url, "matches/abc-1/meta.json")
    assert r.status_code < 400, r.text
    assert match_ready_posts(fake_api) == []


def test_upload_invalid_events_json_skipped(upload_url, fake_api, fake_gcs):
    put(fake_gcs, "matches/abc-1/meta.json", META)
    put(fake_gcs, "matches/abc-1/events.json", b"[oops")
    r = send(upload_url, "matches/abc-1/meta.json")
    assert r.status_code < 400, r.text
    assert match_ready_posts(fake_api) == []


def test_upload_slug_mismatch_skipped(upload_url, fake_api, fake_gcs):
    put(fake_gcs, "matches/other-slug/meta.json", META)  # meta says abc-1
    r = send(upload_url, "matches/other-slug/meta.json")
    assert r.status_code < 400, r.text
    assert match_ready_posts(fake_api) == []


@pytest.mark.parametrize("status", [500, 502, 503])
def test_upload_api_5xx_raises(upload_url, fake_api, fake_gcs, status):
    put(fake_gcs, "matches/abc-1/meta.json", META)
    fake_api.responses[("POST", "/api/internal/match-ready")] = (status, {"detail": "boom"})
    r = send(upload_url, "matches/abc-1/meta.json")
    assert r.status_code >= 500, r.text


def test_upload_api_unreachable_raises(fake_gcs):
    put(fake_gcs, "matches/abc-1/meta.json", META)
    env = {"API_BASE_URL": f"http://127.0.0.1:{free_port()}", "INTERNAL_SECRET": SECRET,
           "STORAGE_EMULATOR_HOST": fake_gcs.url, "GOOGLE_CLOUD_PROJECT": "local"}
    with run_function("on-match-upload", "on_match_upload", "cloudevent", env) as url:
        assert send(url, "matches/abc-1/meta.json").status_code >= 500


def test_upload_nan_in_meta_or_events_skipped(upload_url, fake_api, fake_gcs):
    bad_meta = json.dumps(META).replace('"duration_s": 90', '"duration_s": NaN').encode()
    put(fake_gcs, "matches/abc-1/meta.json", bad_meta)
    assert send(upload_url, "matches/abc-1/meta.json").status_code < 400
    put(fake_gcs, "matches/abc-1/meta.json", META)
    put(fake_gcs, "matches/abc-1/events.json", b'[{"video_t": NaN, "minute": 1, "type": "goal", "team": "home"}]')
    assert send(upload_url, "matches/abc-1/meta.json").status_code < 400
    assert match_ready_posts(fake_api) == []


def test_upload_event_for_missing_meta_not_retried(upload_url, fake_api, fake_gcs):
    r = send(upload_url, "matches/abc-1/meta.json")  # object not in bucket
    assert r.status_code < 500, r.text
    assert match_ready_posts(fake_api) == []


@pytest.mark.parametrize("status", [401, 422])
def test_upload_api_4xx_not_retried(upload_url, fake_api, fake_gcs, status):
    put(fake_gcs, "matches/abc-1/meta.json", META)
    fake_api.responses[("POST", "/api/internal/match-ready")] = (status, {"detail": "no"})
    assert send(upload_url, "matches/abc-1/meta.json").status_code < 500


# ------------------------------------------------------------------ origin-VM watchdog (stubbed compute_v1)
STUB_INIT = """
import json, os
class _Inst:
    def __init__(self, status): self.status = status
class InstancesClient:
    def __init__(self, *a, **k): pass
    def _rec(self, op, kw):
        with open(os.environ["STUB_CALLS_FILE"], "a") as f:
            f.write(json.dumps({"op": op, "kw": {k: str(v) for k, v in kw.items()}}) + "\\n")
    def get(self, *a, **kw):
        self._rec("get", kw)
        return _Inst(os.environ.get("STUB_VM_STATUS", "RUNNING"))
    def start(self, *a, **kw):
        self._rec("start", kw)
    def resume(self, *a, **kw):
        self._rec("resume", kw)
    def __getattr__(self, name):
        def f(*a, **kw):
            self._rec(name, kw)
        return f
def __getattr__(name):
    class _Any:
        def __init__(self, *a, **k): self.__dict__.update(k)
    return _Any
"""


@pytest.fixture(scope="module")
def stub_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("stub")
    pkg = d / "google" / "cloud" / "compute_v1"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(STUB_INIT)
    return d


def tick_with_vm(stub_dir, tmp_path, api_url, vm_status):
    calls = tmp_path / "calls.jsonl"
    env = {"API_BASE_URL": api_url, "INTERNAL_SECRET": SECRET, "PROJECT_ID": "proj", "ZONE": "zone-a",
           "ORIGIN_VM": "origin-vm", "STUB_CALLS_FILE": str(calls), "STUB_VM_STATUS": vm_status,
           "PYTHONPATH": str(stub_dir) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    with run_function("broadcast-scheduler", "broadcast_tick", "http", env) as url:
        r = httpx.post(url, timeout=60)
    ops = [json.loads(l)["op"] for l in calls.read_text().splitlines()] if calls.exists() else []
    return r, ops


@pytest.mark.parametrize("vm_status,expected", [("TERMINATED", "start"), ("STOPPED", "start"),
                                                ("SUSPENDED", "resume"), ("RUNNING", None)])
def test_watchdog_vm_states(stub_dir, tmp_path, fake_api, vm_status, expected):
    r, ops = tick_with_vm(stub_dir, tmp_path, fake_api.url, vm_status)
    assert "get" in ops, "watchdog never called the stub; function log: " + "".join(run_function.last_output)
    assert r.status_code == 200, r.text
    assert ("start" in ops) == (expected == "start")
    assert ("resume" in ops) == (expected == "resume")


def test_watchdog_runs_when_api_down(stub_dir, tmp_path):
    r, ops = tick_with_vm(stub_dir, tmp_path, f"http://127.0.0.1:{free_port()}", "TERMINATED")
    assert "get" in ops, "watchdog never called the stub; function log: " + "".join(run_function.last_output)
    assert r.status_code == 502 and "error" in r.json()
    assert "start" in ops
