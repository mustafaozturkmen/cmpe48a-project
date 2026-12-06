"""90+ load test: three user types and a step load shape, configured through env vars.

  Browser  anonymous: home page, schedule, catalog, match details, now and then live stats.
  Buyer    pre-registered account: schedule -> buy a ticket for a live broadcast -> watch token.
  Viewer   pre-registered account: like the buyer, then watches like an HLS player until the
           broadcast ends (playlist every 2 s + every new segment, live stats every 3 s), then moves
           on to the next live broadcast.

Env vars (all optional; loadtest/run.py sets them):
  LOADTEST_ACCOUNTS  CSV email,password from seed.py (default loadtest/.accounts.csv)
  LOADTEST_MIX       weights, e.g. "browser=6,buyer=2,viewer=2" (0 disables a type)
  LOADTEST_STEPS     step shape "users:seconds,users:seconds,..." (empty = use -u/-r/-t)
  LOADTEST_SPAWN     spawn rate for the shape (users/s, default 5)
  LOADTEST_MAX_GB    stop the run when the bytes received reach this many GB (data cap guard)

Plain run: locust -f loadtest/locustfile.py --host http://localhost:8080
"""
import csv
import os
import random
import re
import time

import gevent
from locust import HttpUser, LoadTestShape, between, events, task

HERE = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_FILE = os.environ.get("LOADTEST_ACCOUNTS", os.path.join(HERE, ".accounts.csv"))
CARD = "4242 4242 4242 4242"


def _mix():
    out = {"browser": 6, "buyer": 2, "viewer": 2}
    for part in os.environ.get("LOADTEST_MIX", "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().lower()] = int(v)
    return out


MIX = _mix()


def _accounts():
    try:
        with open(ACCOUNTS_FILE, newline="") as f:
            return [(r["email"], r["password"]) for r in csv.DictReader(f)]
    except FileNotFoundError:
        return []


ACCOUNTS = _accounts()


def _post(client, url, **kw):
    # The Google LB answers 411 to a bodyless POST: always send a (possibly empty) body.
    if "json" not in kw and "data" not in kw:
        kw["data"] = b""
    return client.post(url, **kw)


class _Account(HttpUser):
    """Logs in with a random pre-registered account."""
    abstract = True
    token = None

    def on_start(self):
        self.login()

    def login(self):
        if not ACCOUNTS:
            raise RuntimeError(f"no accounts in {ACCOUNTS_FILE}: run loadtest/seed.py first")
        email, pw = random.choice(ACCOUNTS)
        with self.client.post("/api/auth/login", json={"email": email, "password": pw},
                              name="/api/auth/login", catch_response=True) as r:
            if r.status_code == 200:
                self.token = r.json()["access_token"]
                self.client.headers["Authorization"] = f"Bearer {self.token}"
            else:
                r.failure(f"login {r.status_code}")

    def schedule(self):
        r = self.client.get("/api/schedule", name="/api/schedule")
        if r.status_code == 401:
            self.login()
            return None
        return r.json() if r.status_code == 200 else None

    def pick_live(self, sched, avoid=()):
        live = [b for b in (sched or {}).get("live", []) if b["id"] not in avoid]
        return random.choice(live) if live else None

    def ticket_and_token(self, b):
        """Buys a ticket if needed, returns the signed playlist URL (or None)."""
        bid = b["id"]
        if not b.get("has_ticket"):
            with _post(self.client, f"/api/broadcasts/{bid}/purchase", json={"card_number": CARD},
                       name="/api/broadcasts/[id]/purchase", catch_response=True) as r:
                if r.status_code in (201, 409):      # 409 already_owned is fine
                    r.success()
                elif r.status_code == 410:           # ended/interrupted meanwhile
                    r.success()
                    return None
                else:
                    r.failure(f"purchase {r.status_code}")
                    return None
        with _post(self.client, f"/api/watch/{bid}/token", name="/api/watch/[id]/token",
                   catch_response=True) as r:
            if r.status_code == 200:
                return r.json()["url"]
            if r.status_code in (409, 410):
                r.success()
                return None
            r.failure(f"token {r.status_code}")
            return None


class Browser(HttpUser):
    weight = MIX.get("browser", 0)
    wait_time = between(2, 5)

    def on_start(self):
        self.matches = []

    @task(4)
    def home(self):
        self.client.get("/", name="/ (frontend)")
        r = self.client.get("/api/schedule", name="/api/schedule")
        if r.status_code == 200:
            live = r.json().get("live", [])
            if live and random.random() < 0.5:
                self.client.get(f"/stats/broadcasts/{random.choice(live)['id']}",
                                name="/stats/broadcasts/[id]")

    @task(2)
    def catalog(self):
        r = self.client.get("/api/matches", name="/api/matches")
        if r.status_code == 200:
            self.matches = [m["id"] for m in r.json()]
        if self.matches:
            self.client.get(f"/api/matches/{random.choice(self.matches)}", name="/api/matches/[id]")


class Buyer(_Account):
    weight = MIX.get("buyer", 0)
    wait_time = between(3, 8)

    @task(5)
    def buy_and_get_token(self):
        b = self.pick_live(self.schedule())
        if b:
            self.ticket_and_token(b)

    @task(1)
    def my_tickets(self):
        self.client.get("/api/me/tickets", name="/api/me/tickets")

    @task(1)
    def switch_account(self):
        self.login()


SEG_RE = re.compile(r"^(seg_\d+\.ts)(\?.*)?$")


class Viewer(_Account):
    weight = MIX.get("viewer", 0)
    wait_time = between(1, 3)
    PLAYLIST_EVERY = 2.0
    STATS_EVERY = 3.0

    def on_start(self):
        super().on_start()
        self.last_bid = None

    @task
    def watch_next_live(self):
        sched = self.schedule()
        b = self.pick_live(sched, avoid=(self.last_bid,)) or self.pick_live(sched)
        if not b:
            return
        url = self.ticket_and_token(b)
        if url:
            self.last_bid = b["id"]
            self.watch(b, url)

    def watch(self, b, url):
        bid = b["id"]
        base = url.split("?", 1)[0].rsplit("/", 1)[0]       # /live/<bid>
        seen = set()
        first = True
        next_stats = 0.0
        misses = 0
        while True:
            t0 = time.time()
            with self.client.get(url, name="/live/[id]/index.m3u8", catch_response=True) as r:
                if r.status_code == 404 and misses < 5:      # playlist not written yet
                    r.success()
                    misses += 1
                    gevent.sleep(self.PLAYLIST_EVERY)
                    continue
                if r.status_code != 200:
                    if r.status_code == 410:                  # token expired after the end
                        r.success()
                    else:
                        r.failure(f"playlist {r.status_code}")
                    return
                text = r.text
            segs = []
            for line in text.splitlines():
                m = SEG_RE.match(line.strip())
                if m:
                    segs.append(line.strip())
            new = [s for s in segs if s not in seen]
            if first:                     # a live player starts near the live edge
                new = new[-3:]
                seen.update(segs)
                first = False
            for s in new:
                seen.add(s)
                self.client.get(f"{base}/{s}", name="/live/[id]/seg.ts")
            if t0 >= next_stats:
                self.client.get(f"/stats/broadcasts/{bid}", name="/stats/broadcasts/[id]")
                next_stats = t0 + self.STATS_EVERY
            if "#EXT-X-ENDLIST" in text:
                return
            gevent.sleep(max(0.0, self.PLAYLIST_EVERY - (time.time() - t0)))


# A type with weight 0 is left out entirely (Locust only picks up User classes it can see).
for _name, _key in (("Browser", "browser"), ("Buyer", "buyer"), ("Viewer", "viewer")):
    if MIX.get(_key, 0) <= 0:
        del globals()[_name]


# ---------- step load shape ----------
def _steps():
    out = []
    for part in os.environ.get("LOADTEST_STEPS", "").split(","):
        if ":" in part:
            u, s = part.split(":", 1)
            out.append((int(u), float(s)))
    return out


STEPS = _steps()

if STEPS:
    class StepShape(LoadTestShape):
        """Holds each (users, seconds) step in turn, then stops."""
        spawn_rate = float(os.environ.get("LOADTEST_SPAWN", "5"))

        def tick(self):
            t = self.get_run_time()
            for users, dur in STEPS:
                if t < dur:
                    return users, self.spawn_rate
                t -= dur
            return None


# ---------- data cap guard (runs on the master / standalone runner) ----------
MAX_BYTES = float(os.environ.get("LOADTEST_MAX_GB", "0") or 0) * 1e9


@events.init.add_listener
def _guard(environment, **_):
    from locust.runners import WorkerRunner
    if not MAX_BYTES or isinstance(environment.runner, WorkerRunner):
        return

    def loop():
        while True:
            gevent.sleep(5)
            got = environment.runner.stats.total.total_content_length
            if got >= MAX_BYTES:
                print(f"[guard] {got / 1e9:.2f} GB received >= LOADTEST_MAX_GB, stopping", flush=True)
                environment.runner.quit()
                return
    gevent.spawn(loop)
