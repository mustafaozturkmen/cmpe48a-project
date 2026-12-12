#!/usr/bin/env python3
"""Metrics collector: samples the system every --interval s and appends rows ts,metric,value to a CSV.

  gcp:   kubectl HPA replicas + CPU%, pods per app (ready/pending), nodes (total/ready), kubectl top
         (node CPU/memory %, pod CPU millicores and memory Mi per app), origin request rate (origin-vm nginx access log over IAP ssh)
  local: docker stats CPU % per container, origin request rate (origin container log)
Anything that fails is skipped (the row is just missing). Stdlib only. Stops on SIGTERM/SIGINT.

Usage: python3 loadtest/collect.py --target gcp --out <run_dir>/metrics.csv [--interval 15]
"""
import argparse
import csv
import json
import os
import re
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

NS = "ninetyplus"
ORIGIN_VM = os.environ.get("ORIGIN_VM", "ninetyplus-origin-vm")
ZONE = os.environ.get("ZONE", "europe-west1-b")
STOP = threading.Event()


def sh(cmd, timeout=12):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.stdout if p.returncode == 0 else None
    except Exception:
        return None


def app_of(pod):
    # <deployment>-<rs hash>-<pod hash>
    return pod.rsplit("-", 2)[0] if pod.count("-") >= 2 else pod


def cpu_m(s):
    return float(s[:-1]) if s.endswith("m") else float(s) * 1000


def mem_mi(s):
    for suf, k in (("Ki", 1 / 1024), ("Mi", 1), ("Gi", 1024)):
        if s.endswith(suf):
            return float(s[:-2]) * k
    return float(s) / 2 ** 20


# ---------- GKE ----------
def k_hpa():
    out = sh(["kubectl", "-n", NS, "get", "hpa", "-o", "json"])
    rows = []
    for h in json.loads(out)["items"] if out else []:
        name = h["spec"]["scaleTargetRef"]["name"]
        st = h.get("status", {})
        rows.append((f"hpa_replicas.{name}", st.get("currentReplicas", 0)))
        rows.append((f"hpa_desired.{name}", st.get("desiredReplicas", 0)))
        rows.append((f"hpa_max.{name}", h["spec"].get("maxReplicas", 0)))
        for m in st.get("currentMetrics") or []:
            cur = (m.get("resource") or {}).get("current", {})
            if "averageUtilization" in cur:
                rows.append((f"hpa_cpu_pct.{name}", cur["averageUtilization"]))
    return rows


def k_pods():
    out = sh(["kubectl", "-n", NS, "get", "pods", "-o", "json"])
    if not out:
        return []
    ready, pending = {}, 0
    for p in json.loads(out)["items"]:
        app = p["metadata"].get("labels", {}).get("app", "other")
        ph = p["status"].get("phase")
        ok = ph == "Running" and all(c.get("ready") for c in p["status"].get("containerStatuses", []))
        ready[app] = ready.get(app, 0) + (1 if ok else 0)
        pending += 1 if ph == "Pending" else 0
    return [(f"pods_ready.{a}", n) for a, n in ready.items()] + [("pods_pending", pending)]


def k_nodes():
    out = sh(["kubectl", "get", "nodes", "-o", "json"])
    if not out:
        return []
    items = json.loads(out)["items"]
    ready = sum(1 for n in items for c in n["status"].get("conditions", [])
                if c["type"] == "Ready" and c["status"] == "True")
    return [("nodes", len(items)), ("nodes_ready", ready)]


def k_top():
    rows = []
    out = sh(["kubectl", "top", "nodes", "--no-headers"])
    if out:
        pcts = [float(l.split()[2].rstrip("%")) for l in out.splitlines() if len(l.split()) >= 3
                and l.split()[2].endswith("%")]
        if pcts:
            rows += [("node_cpu_pct_avg", sum(pcts) / len(pcts)), ("node_cpu_pct_max", max(pcts))]
        mem = [float(l.split()[4].rstrip("%")) for l in out.splitlines() if len(l.split()) >= 5
               and l.split()[4].endswith("%")]
        if mem:
            rows += [("node_mem_pct_avg", sum(mem) / len(mem)), ("node_mem_pct_max", max(mem))]
    out = sh(["kubectl", "-n", NS, "top", "pods", "--no-headers"])
    if out:
        per, mem, cnt = {}, {}, {}
        for l in out.splitlines():
            f = l.split()
            if len(f) >= 3:
                a = app_of(f[0])
                per[a] = per.get(a, 0) + cpu_m(f[1])
                mem[a] = mem.get(a, 0) + mem_mi(f[2])
                cnt[a] = cnt.get(a, 0) + 1
        rows += [(f"pod_cpu_m.{a}", v) for a, v in per.items()]
        # memory: total per app (Mi) and average per pod (Mi), the leak signal
        rows += [(f"pod_mem_mi.{a}", v) for a, v in mem.items()]
        rows += [(f"pod_mem_mi_avg.{a}", mem[a] / cnt[a]) for a in mem]
    return rows


class OriginCounterGCP:
    """One long-lived IAP ssh session printing '<unix ts> <access.log line count>' every few seconds."""

    def __init__(self, every):
        self.last = None   # (ts, count)
        self.prev = None
        self.lock = threading.Lock()
        loop = ("L=/var/log/nginx/access.log; while :; do "
                "echo \"$(date +%s) $(sudo cat $L | wc -l) $(sudo grep -c '[.]ts' $L)\"; "
                f"sleep {every}; done")
        self.proc = subprocess.Popen(
            ["gcloud", "compute", "ssh", ORIGIN_VM, "--zone", ZONE, "--tunnel-through-iap", "--quiet",
             "--command", loop], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            f = line.split()
            if len(f) == 3 and all(x.isdigit() for x in f):
                with self.lock:
                    self.prev, self.last = self.last, tuple(int(x) for x in f)

    def rows(self):
        with self.lock:
            if not self.prev or not self.last or self.last[0] <= self.prev[0]:
                return []
            dt = self.last[0] - self.prev[0]
            d, dseg = self.last[1] - self.prev[1], self.last[2] - self.prev[2]
            if d < 0 or dseg < 0:          # log rotated
                return []
            return [("origin_rps", d / dt), ("origin_seg_rps", dseg / dt)]

    def close(self):
        self.proc.terminate()


# ---------- local (docker compose) ----------
def d_stats():
    out = sh(["docker", "stats", "--no-stream", "--format", "{{.Name}},{{.CPUPerc}}"], timeout=20)
    rows = []
    for l in (out or "").splitlines():
        m = re.match(r"ninetyplus-(.+)-\d+,([\d.]+)%", l)
        if m and m.group(1) in ("api", "live-stats", "video-edge", "frontend", "origin", "postgres", "gateway"):
            rows.append((f"container_cpu_pct.{m.group(1)}", float(m.group(2))))
    return rows


class OriginCounterLocal:
    def __init__(self):
        self.since = time.time()

    def rows(self):
        now = time.time()
        p = subprocess.run(["docker", "logs", "--since", f"{self.since:.3f}", "--until", f"{now:.3f}",
                            "ninetyplus-origin-1"], capture_output=True, text=True, timeout=20)
        lines = [l for l in (p.stdout + p.stderr).splitlines() if "GET /live/" in l]
        dt = max(now - self.since, 1e-6)
        rows = [("origin_rps", len(lines) / dt), ("origin_seg_rps", sum(".ts" in l for l in lines) / dt)]
        self.since = now
        return rows

    def close(self):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["local", "gcp"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=15)
    a = ap.parse_args()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: STOP.set())

    if a.target == "gcp":
        ctx = (sh(["kubectl", "config", "current-context"]) or "").strip()
        if "ninetyplus" not in ctx:
            print(f"[collect] kube context '{ctx}' is not the ninetyplus cluster: kubectl metrics off", flush=True)
            probes = []
        else:
            probes = [k_hpa, k_pods, k_nodes, k_top]
        try:
            origin = OriginCounterGCP(max(5, int(a.interval) // 3))
        except Exception as e:
            print(f"[collect] origin counter off: {e}", flush=True)
            origin = None
    else:
        probes = [d_stats]
        origin = OriginCounterLocal()

    new = not os.path.exists(a.out)
    with open(a.out, "a", newline="") as f, ThreadPoolExecutor(8) as ex:
        w = csv.writer(f)
        if new:
            w.writerow(["ts", "metric", "value"])
        while not STOP.is_set():
            t0 = time.time()
            futs = [ex.submit(p) for p in probes]
            if origin:
                futs.append(ex.submit(origin.rows))
            for fu in futs:
                try:
                    for k, v in fu.result(timeout=30):
                        w.writerow([f"{t0:.1f}", k, v])
                except Exception:
                    pass
            f.flush()
            STOP.wait(max(0.5, a.interval - (time.time() - t0)))
    if origin:
        origin.close()


if __name__ == "__main__":
    main()
