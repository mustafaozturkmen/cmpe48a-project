#!/usr/bin/env python3
"""Run one load-test experiment end to end (stdlib only; run it on the laptop with kubectl/gcloud).

  python3 loadtest/run.py <experiment> [--target local|gcp] [--run NAME] [--steps U:S,...] [--mix ...]
                          [--spawn N] [--max-gb X] [--processes N] [--dry-run]
  python3 loadtest/run.py ledger                     # data used so far vs the 80 GB cap
  python3 loadtest/run.py monitoring <run_dir>       # (re)fetch Cloud Monitoring for a finished gcp run
  python3 loadtest/run.py verify-cache [--target gcp] # buy+token, fetch one segment twice, print X-Cache-Status

Experiments (presets; every value can be overridden): smoke, exp1 (api), exp2 (video), exp3 (edge cache),
exp4 (final config, mixed), exp5 (spike), exp6 (soak).
Per run it: starts the collector (metrics.csv), runs headless Locust with the step shape
(local: on this machine; gcp: on ninetyplus-locust-vm over IAP ssh with all its cores), copies the
Locust CSVs back, fetches Cloud Monitoring (gcp), writes the data ledger row (gcp), and plots.
Results: loadtest/results/<experiment>/<run>/ (local runs: loadtest/results/local/<experiment>/<run>/).
"""
import argparse
import csv
import datetime as dt
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RESULTS = os.path.join(HERE, "results")
LEDGER = os.path.join(RESULTS, "data-ledger.csv")
CAP_GB = 80.0
VM = os.environ.get("LOCUST_VM", "ninetyplus-locust-vm")
ZONE = os.environ.get("ZONE", "europe-west1-b")
VIEWER_MBPS = 1.2   # clips are 480p at ~1 Mbps; measured ~1.2 Mbps per viewer incl. stats + playlists

PRESETS = {
    # steps: users:seconds per step. Viewer data ~= viewer-seconds x 0.125 MB.
    "smoke": dict(mix="browser=3,buyer=1,viewer=1", steps="4:40,8:40", spawn=2, max_gb=1),
    "exp1": dict(mix="browser=6,buyer=4,viewer=0", steps="50:120,100:150,200:180,300:180,400:180",
                 spawn=10, max_gb=1),
    "exp2": dict(mix="browser=1,buyer=0,viewer=9", steps="25:120,50:180,100:180,150:180",
                 spawn=5, max_gb=12),
    "exp3": dict(mix="browser=0,buyer=0,viewer=1", steps="40:120,80:300", spawn=5, max_gb=8),
    # exp4: final config, realistic mix, stepped until it saturates (~9.3 GB video estimate)
    "exp4": dict(mix="browser=6,buyer=2,viewer=2", steps="100:90,300:100,600:100,900:100,1200:100",
                 spawn=20, max_gb=11),
    # exp5: spike 50 -> 800 users in ~4 s, hold 5 min (no viewers)
    "exp5": dict(mix="browser=6,buyer=4,viewer=0", steps="50:120,800:300", spawn=200, max_gb=2),
    # exp6: soak, steady 300 users for 22 min (no viewers)
    "exp6": dict(mix="browser=6,buyer=4,viewer=0", steps="300:1320", spawn=10, max_gb=3),
}


def log(*a):
    print("[run]", *a, flush=True)


def sh(cmd, check=True, **kw):
    log("$", " ".join(shlex.quote(c) for c in cmd))
    return subprocess.run(cmd, check=check, **kw)


def tf_out(name):
    p = subprocess.run([os.path.join(ROOT, "scripts", "tf.sh"), "output", "-raw", name],
                       capture_output=True, text=True)
    if p.returncode != 0 or not p.stdout.strip():
        sys.exit(f"terraform output {name} missing")
    return p.stdout.strip()


def parse_steps(s):
    return [(int(u), float(t)) for u, t in (p.split(":") for p in s.split(",") if p)]


def weights(mix):
    w = {"browser": 0, "buyer": 0, "viewer": 0}
    for p in mix.split(","):
        k, v = p.split("=")
        w[k.strip()] = int(v)
    return w


def estimate_video_gb(steps, mix):
    w = weights(mix)
    share = w["viewer"] / max(1, sum(w.values()))
    return sum(u * t for u, t in steps) * share * VIEWER_MBPS / 8 / 1000


# ---------- ledger ----------
def ledger_rows():
    if not os.path.exists(LEDGER):
        return []
    with open(LEDGER, newline="") as f:
        return list(csv.DictReader(f))


def ledger_used_gb():
    return sum(float(r["total_gb"]) for r in ledger_rows())


def ledger_append(row):
    os.makedirs(RESULTS, exist_ok=True)
    new = not os.path.exists(LEDGER)
    cols = ["utc", "experiment", "run", "peak_users", "duration_s", "video_gb", "total_gb", "cumulative_gb"]
    with open(LEDGER, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        if new:
            w.writeheader()
        w.writerow(row)


def bytes_from_stats(path):
    video = total = 0.0
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if r["Name"] == "Aggregated":
                continue
            b = float(r["Request Count"]) * float(r["Average Content Size"] or 0)
            total += b
            if r["Name"].startswith("/live/"):
                video += b
    return video, total


# ---------- Cloud Monitoring ----------
def monitoring(run_dir):
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    if meta["target"] != "gcp":
        return
    project = tf_out("project_id")
    tok = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True).stdout.strip()
    start = dt.datetime.fromtimestamp(meta["start"] - 60, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = dt.datetime.fromtimestamp(meta["end"] + 60, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    queries = {
        # name: (filter, aligner, reducer, group_by)
        "origin_cpu_pct": ('metric.type="compute.googleapis.com/instance/cpu/utilization" AND '
                           'metric.labels.instance_name="ninetyplus-origin-vm"', "ALIGN_MEAN", None, None),
        "origin_sent_MBps": ('metric.type="compute.googleapis.com/instance/network/sent_bytes_count" AND '
                             'metric.labels.instance_name="ninetyplus-origin-vm"', "ALIGN_RATE", None, None),
        "db_cpu_pct": ('metric.type="compute.googleapis.com/instance/cpu/utilization" AND '
                       'metric.labels.instance_name="ninetyplus-db-vm"', "ALIGN_MEAN", None, None),
        # guest memory in use (balloon driver, no Ops Agent needed)
        "db_mem_MB": ('metric.type="compute.googleapis.com/instance/memory/balloon/ram_used" AND '
                      'metric.labels.instance_name="ninetyplus-db-vm"', "ALIGN_MEAN", None, None),
        "origin_mem_MB": ('metric.type="compute.googleapis.com/instance/memory/balloon/ram_used" AND '
                          'metric.labels.instance_name="ninetyplus-origin-vm"', "ALIGN_MEAN", None, None),
        "lb_rps": ('metric.type="loadbalancing.googleapis.com/https/request_count"', "ALIGN_RATE",
                   "REDUCE_SUM", "resource.label.backend_target_name"),
    }
    out = os.path.join(run_dir, "monitoring.csv")
    n = 0
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "metric", "value"])
        for name, (flt, aligner, reducer, group) in queries.items():
            q = {"filter": flt, "interval.startTime": start, "interval.endTime": end,
                 "aggregation.alignmentPeriod": "60s", "aggregation.perSeriesAligner": aligner}
            if reducer:
                q["aggregation.crossSeriesReducer"] = reducer
                q["aggregation.groupByFields"] = group
            url = (f"https://monitoring.googleapis.com/v3/projects/{project}/timeSeries?"
                   + urllib.parse.urlencode(q))
            try:
                req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}"})
                data = json.load(urllib.request.urlopen(req, timeout=30))
            except Exception as e:
                log(f"monitoring {name}: {e}")
                continue
            for ts in data.get("timeSeries", []):
                suffix = ""
                if group:
                    lbl = ts.get("resource", {}).get("labels", {}).get("backend_target_name", "")
                    suffix = "." + ("video-edge" if "video-edge" in lbl else "api" if "-api-" in lbl
                                    else "live-stats" if "live-stats" in lbl else "frontend"
                                    if "frontend" in lbl else "other")
                for p in ts.get("points", []):
                    v = p["value"].get("doubleValue", p["value"].get("int64Value"))
                    t = dt.datetime.fromisoformat(p["interval"]["endTime"].replace("Z", "+00:00")).timestamp()
                    v = float(v)
                    if name.endswith("_pct"):
                        v *= 100
                    if name.endswith("_MBps") or name.endswith("_MB"):
                        v /= 1e6
                    w.writerow([f"{t:.0f}", name + suffix, f"{v:.4f}"])
                    n += 1
    log(f"monitoring: {n} points -> {out}")


# ---------- Locust ----------
def locust_env(a):
    return {"LOADTEST_MIX": a.mix, "LOADTEST_STEPS": a.steps, "LOADTEST_SPAWN": str(a.spawn),
            "LOADTEST_MAX_GB": str(a.max_gb)}


def locust_args(host, out_prefix, processes):
    return ["--headless", "--host", host, "--processes", str(processes), "--csv", out_prefix,
            "--csv-full-history", "--html", out_prefix + "_report.html", "--only-summary",
            "--stop-timeout", "5", "--loglevel", "WARNING"]


def run_local(a, run_dir):
    env = dict(os.environ, **locust_env(a),
               LOADTEST_ACCOUNTS=os.path.join(HERE, ".accounts-local.csv"))
    locust = os.path.join(HERE, ".venv", "bin", "locust")
    cmd = [locust, "-f", os.path.join(HERE, "locustfile.py")] + locust_args(
        a.host, os.path.join(run_dir, "locust"), a.processes or 2)
    p = sh(cmd, check=False, env=env)
    return p.returncode


def ssh(cmd, check=True):
    return sh(["gcloud", "compute", "ssh", VM, "--zone", ZONE, "--tunnel-through-iap", "--quiet",
               "--command", cmd], check=check, capture_output=True, text=True)


def run_gcp(a, run_dir):
    acc = os.path.join(HERE, ".accounts-gcp.csv")
    if not os.path.exists(acc):
        sys.exit("no loadtest/.accounts-gcp.csv: run loadtest/seed.py --host http://<ingress ip> first")
    ssh("mkdir -p lt && rm -rf lt/out && mkdir -p lt/out && test -x /opt/locust/bin/locust")
    sh(["gcloud", "compute", "scp", "--zone", ZONE, "--tunnel-through-iap", "--quiet",
        os.path.join(HERE, "locustfile.py"), acc, f"{VM}:lt/"])
    env = " ".join(f"{k}={shlex.quote(v)}" for k, v in locust_env(a).items())
    env += " LOADTEST_ACCOUNTS=$HOME/lt/.accounts-gcp.csv"
    largs = " ".join(shlex.quote(x) for x in locust_args(a.host, "out/locust", a.processes or -1))
    # Detached, so a dropped ssh session does not kill the run; poll for the exit marker.
    inner = (f"cd ~/lt && ulimit -n 65535 2>/dev/null; {env} /opt/locust/bin/locust -f locustfile.py {largs} "
             f"> out/locust.log 2>&1; echo $? > out/exit")
    ssh(f"setsid nohup bash -c {shlex.quote(inner)} > /dev/null 2>&1 < /dev/null &")
    total = sum(t for _, t in parse_steps(a.steps))
    deadline = time.time() + total + 600
    rc = None
    time.sleep(min(60, total))
    while time.time() < deadline:
        p = ssh("cat lt/out/exit 2>/dev/null; tail -n 2 lt/out/locust.log 2>/dev/null", check=False)
        first = (p.stdout or "").strip().splitlines()[:1]
        if first and first[0].strip().isdigit():
            rc = int(first[0])
            break
        time.sleep(30)
    if rc is None:
        log("locust did not finish in time; stopping it")
        ssh("pkill -INT -f 'locust -f locustfile.py'; sleep 10", check=False)
    sh(["gcloud", "compute", "scp", "--zone", ZONE, "--tunnel-through-iap", "--quiet", "--recurse",
        f"{VM}:lt/out/*", run_dir + "/"], check=False)
    return rc if rc is not None else 1


def experiment(a):
    pre = PRESETS.get(a.experiment, PRESETS["smoke"] if a.experiment == "smoke" else {})
    if not pre and not (a.steps and a.mix):
        sys.exit(f"unknown experiment {a.experiment}: give --steps and --mix, or use {list(PRESETS)}")
    a.mix = a.mix or pre["mix"]
    a.steps = a.steps or pre["steps"]
    a.spawn = a.spawn or pre.get("spawn", 5)
    steps = parse_steps(a.steps)
    est = estimate_video_gb(steps, a.mix)

    if a.target == "gcp":
        a.host = a.host or "http://" + tf_out("ingress_ip")
        used = ledger_used_gb()
        left = CAP_GB - used
        a.max_gb = min(a.max_gb or pre.get("max_gb", 5), left - 1)
        log(f"data: used {used:.2f} GB of {CAP_GB:.0f}, this run est. {est:.2f} GB video, hard stop at {a.max_gb:.2f} GB")
        if a.max_gb <= 0.1 or est > left - 1:
            sys.exit("not enough data budget left for this run: shorten it (fewer viewers / shorter steps)")
    else:
        a.host = a.host or "http://localhost:8080"
        a.max_gb = a.max_gb or pre.get("max_gb", 5)

    run = a.run or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = RESULTS if a.target == "gcp" else os.path.join(RESULTS, "local")
    run_dir = os.path.join(base, a.experiment, run)
    if os.path.exists(run_dir):
        sys.exit(f"{run_dir} exists: pick another --run")
    log(f"{a.experiment}/{run} target={a.target} steps={a.steps} mix={a.mix} spawn={a.spawn} "
        f"(~{sum(t for _, t in steps) / 60:.1f} min, est. video {est:.2f} GB)")
    if a.dry_run:
        return
    os.makedirs(run_dir)
    meta = {"experiment": a.experiment, "run": run, "target": a.target, "steps": a.steps, "mix": a.mix,
            "spawn": a.spawn, "max_gb": a.max_gb, "note": a.note, "edge_cache": edge_cache_state(),
            "start": time.time()}
    json.dump(meta, open(os.path.join(run_dir, "run.json"), "w"), indent=1)

    coll = subprocess.Popen([sys.executable, os.path.join(HERE, "collect.py"), "--target", a.target,
                             "--out", os.path.join(run_dir, "metrics.csv"), "--interval", str(a.interval)])
    try:
        time.sleep(2)
        rc = run_gcp(a, run_dir) if a.target == "gcp" else run_local(a, run_dir)
    finally:
        time.sleep(a.interval)            # one more sample after the load stops
        coll.terminate()
        coll.wait(timeout=30)
    meta["end"] = time.time()
    meta["locust_exit"] = rc

    stats = os.path.join(run_dir, "locust_stats.csv")
    if os.path.exists(stats):
        video, total = bytes_from_stats(stats)
        meta["video_gb"], meta["total_gb"] = round(video / 1e9, 4), round(total / 1e9, 4)
        log(f"bytes received: video {video / 1e9:.3f} GB, total {total / 1e9:.3f} GB")
        if a.target == "gcp":
            ledger_append({"utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "experiment": a.experiment, "run": run, "peak_users": max(u for u, _ in steps),
                           "duration_s": int(meta["end"] - meta["start"]), "video_gb": meta["video_gb"],
                           "total_gb": meta["total_gb"],
                           "cumulative_gb": round(ledger_used_gb() + meta["total_gb"], 4)})
    else:
        log("no locust_stats.csv: Locust failed, see locust.log / output above")
    json.dump(meta, open(os.path.join(run_dir, "run.json"), "w"), indent=1)

    if a.target == "gcp" and a.mon_wait >= 0:
        log(f"waiting {a.mon_wait}s for Cloud Monitoring to catch up")
        time.sleep(a.mon_wait)
        try:
            monitoring(run_dir)
        except Exception as e:
            log(f"monitoring failed: {e} (retry: run.py monitoring {run_dir})")
    py = os.path.join(HERE, ".venv", "bin", "python")
    sh([py if os.path.exists(py) else sys.executable, os.path.join(HERE, "plot.py"), run_dir], check=False)
    log(f"done: {run_dir}")


def edge_cache_state():
    try:
        txt = open(os.path.join(ROOT, "k8s", "video-edge.yaml")).read()
        i = txt.index("name: EDGE_CACHE")
        return txt[i:i + 80].split("value:")[1].split("}")[0].strip().strip('"')
    except Exception:
        return "unknown"


def verify_cache(a):
    """Buys/gets a token for a live broadcast with the first seeded account; fetches one segment twice."""
    host = a.host or ("http://" + tf_out("ingress_ip") if a.target == "gcp" else "http://localhost:8080")
    acc = os.path.join(HERE, f".accounts-{a.target}.csv")
    email, pw = next(csv.DictReader(open(acc))).values()

    def req(method, path, body=None, tok=None):
        h = {"Content-Type": "application/json"}
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        r = urllib.request.Request(host + path, data=json.dumps(body or {}).encode() if method == "POST" else None,
                                   headers=h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=20) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    _, _, b = req("POST", "/api/auth/login", {"email": email, "password": pw})
    tok = json.loads(b)["access_token"]
    _, _, b = req("GET", "/api/schedule", tok=tok)
    live = json.loads(b)["live"]
    if not live:
        sys.exit("no live broadcast right now (scripts/start-now.sh gcp)")
    bid = live[0]["id"]
    req("POST", f"/api/broadcasts/{bid}/purchase", {"card_number": "4242424242424242"}, tok)
    st, _, b = req("POST", f"/api/watch/{bid}/token", tok=tok)
    url = json.loads(b)["url"]
    st, h, pl = req("GET", url)
    print(f"playlist {st} X-Cache-Status={h.get('X-Cache-Status')}")
    segs = [l for l in pl.decode().splitlines() if ".ts" in l]
    if not segs:
        sys.exit("playlist has no segments yet")
    seg_url = url.split("?")[0].rsplit("/", 1)[0] + "/" + segs[-1]
    for i in (1, 2):
        st, h, body = req("GET", seg_url)
        print(f"segment fetch {i}: {st} {len(body)} bytes X-Cache-Status={h.get('X-Cache-Status')}")
    print("cache ON expects MISS then HIT; cache OFF expects BYPASS both times")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("experiment", help="smoke|exp1..exp6|<custom name>|ledger|monitoring|verify-cache")
    ap.add_argument("run_dir", nargs="?")
    ap.add_argument("--target", choices=["local", "gcp"], default="local")
    ap.add_argument("--run", help="run name (default: timestamp), e.g. baseline, tuned-1, cache-off")
    ap.add_argument("--host")
    ap.add_argument("--steps", help="users:seconds,...")
    ap.add_argument("--mix", help="browser=N,buyer=N,viewer=N")
    ap.add_argument("--spawn", type=float)
    ap.add_argument("--max-gb", type=float, help="hard stop for bytes received in this run")
    ap.add_argument("--processes", type=int, help="locust worker processes (default: gcp all cores, local 2)")
    ap.add_argument("--interval", type=float, default=15, help="collector interval s")
    ap.add_argument("--mon-wait", type=int, default=90, help="s to wait before fetching Cloud Monitoring")
    ap.add_argument("--note", default="", help="free text stored in run.json (e.g. the config under test)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.experiment == "ledger":
        for r in ledger_rows():
            print(r)
        print(f"used {ledger_used_gb():.2f} GB of {CAP_GB:.0f} GB")
    elif a.experiment == "monitoring":
        monitoring(a.run_dir)
    elif a.experiment == "verify-cache":
        verify_cache(a)
    else:
        experiment(a)


if __name__ == "__main__":
    main()
