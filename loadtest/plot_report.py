"""Report figures: six focused panels per experiment, comparing runs on one time axis.

Usage: loadtest/.venv/bin/python loadtest/plot_report.py [exp1 ... exp6] [--out docs/img]
Reads loadtest/results/<exp>/<run>/{locust_stats_history.csv,metrics.csv,monitoring.csv}.
"""
import argparse, collections, csv, os, pathlib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = pathlib.Path(__file__).resolve().parent
RES = HERE / "results"
NUM = lambda v: float(v) if v not in ("", "N/A", None) else float("nan")
COLORS = ["#1f77b4", "#d62728", "#2ca02c"]
plt.rcParams.update({"font.family": "serif", "font.serif": ["cmr10", "DejaVu Serif"], "mathtext.fontset": "cm",
                     "axes.formatter.use_mathtext": True, "axes.unicode_minus": False, "font.size": 10,
                     "axes.titlesize": 10.5, "legend.fontsize": 8.5, "axes.spines.top": False, "axes.spines.right": False})


class Run:
    def __init__(self, path):
        self.path = path
        rows = list(csv.DictReader(open(path / "locust_stats_history.csv")))
        agg = [r for r in rows if r["Name"] == "Aggregated"]
        self.t0 = int(next(r for r in agg if int(r["User Count"]) > 0)["Timestamp"])
        self.loc = collections.defaultdict(list)
        for r in rows:
            self.loc[r["Name"]].append(r)
        self.m = self._series("metrics.csv")
        self.mon = self._series("monitoring.csv")

    def _series(self, fn):
        s = collections.defaultdict(list)
        if (self.path / fn).exists():
            for r in csv.DictReader(open(self.path / fn)):
                s[r["metric"]].append(((float(r["ts"]) - self.t0) / 60, float(r["value"])))
        return {k: sorted(v) for k, v in s.items()}

    def locust(self, col, name="Aggregated", scale=1.0):
        rows = self.loc.get(name, [])
        return [((int(r["Timestamp"]) - self.t0) / 60, NUM(r[col]) * scale) for r in rows]

    def metric(self, key):
        return self.m.get(key) or self.mon.get(key) or []


def L(col, name="Aggregated", scale=1.0):
    return lambda run: run.locust(col, name, scale)


def M(key):
    return lambda run: run.metric(key)


# experiment -> (runs with labels, panels: (title, series fn, y limit or None, marker))
P_USERS = ("Users", L("User Count"), None, False)
P_RPS = ("Throughput (req/s)", L("Requests/s"), None, False)
P_FAIL = ("Failures (req/s)", L("Failures/s"), None, False)
P_P95 = ("p95 latency, all requests (ms, axis cut at 10 s)", L("95%"), 10000, False)
EXPS = {
    "exp1": ([("tuned-1", "db-vm e2-small"), ("tuned-db", "db-vm e2-medium")],
             [P_USERS, P_RPS, P_FAIL, ("GKE nodes", M("nodes"), 9, False), ("api pods (HPA)", M("hpa_replicas.api"), None, False),
              ("db-vm CPU % (Cloud Monitoring, 1-min)", M("db_cpu_pct"), 100, True)]),
    "exp2": ([("stress-base", "before tuning"), ("stress-tuned", "after tuning")],
             [P_USERS, P_RPS, ("p95 video segment latency (ms)", L("95%", "/live/[id]/seg.ts"), None, False),
              P_FAIL, ("video-edge pods (HPA)", M("hpa_replicas.video-edge"), None, False),
              ("Origin requests/s (playlists + segments)", M("origin_rps"), None, False)]),
    "exp3": ([("cache-off", "edge cache off"), ("cache-on", "edge cache on")],
             [P_USERS, ("Origin segment requests/s (cache misses)", M("origin_seg_rps"), None, False),
              ("Origin VM CPU % (Cloud Monitoring, 1-min)", M("origin_cpu_pct"), 100, True),
              ("Origin VM egress (MB/s)", M("origin_sent_MBps"), None, True),
              ("p95 video segment latency (ms)", L("95%", "/live/[id]/seg.ts"), None, False),
              ("video-edge pods (HPA)", M("hpa_replicas.video-edge"), None, False)]),
    "exp4": ([("mixed", "mixed 6:2:2")],
             [P_USERS, P_RPS, P_FAIL, ("Latency, all requests (ms, axis cut at 3 s)", L("95%"), 3000, False),
              ("api pods: ready (pending pods dashed)", M("pods_ready.api"), 11, False),
              ("db-vm CPU % (Cloud Monitoring, 1-min)", M("db_cpu_pct"), 100, True)]),
    "exp5": ([("spike-cold", "cold (HPA min 3)"), ("spike-prewarm", "pre-warmed (HPA min 10)")],
             [P_USERS, P_RPS, P_FAIL, ("p95 latency, all requests (ms)", L("95%"), None, False),
              ("api pods wanted by the HPA", M("hpa_replicas.api"), 11, False),
              ("api pods ready", M("pods_ready.api"), 11, False)]),
    "exp6": ([("soak", "300 users, 22 min")],
             [P_RPS, ("p95 latency, all requests (ms, axis cut at 300 ms)", L("95%"), 300, False),
              ("Pod memory per pod (MiB): api", M("pod_mem_mi_avg.api"), 100, False),
              ("GKE node memory % (avg)", M("node_mem_pct_avg"), 100, False),
              ("db-vm memory used (MB)", M("db_mem_MB"), 2000, True),
              ("db-vm CPU % (Cloud Monitoring, 1-min)", M("db_cpu_pct"), 100, True)]),
}


def plot(exp, outdir):
    runs, panels = EXPS[exp]
    loaded = [(Run(RES / exp / r), label) for r, label in runs]
    fig, axes = plt.subplots(3, 2, figsize=(10, 7.4), sharex=True)
    for ax, (title, fn, ylim, marker) in zip(axes.flat, panels):
        for i, (run, label) in enumerate(loaded):
            pts = fn(run)
            if pts:
                ax.plot([p[0] for p in pts], [p[1] for p in pts], color=COLORS[i], lw=1.4, label=label,
                        marker="o" if marker else None, ms=3)
            if exp == "exp4" and title.startswith("api pods"):
                pend = run.metric("pods_pending")
                ax.plot([p[0] for p in pend], [p[1] for p in pend], color=COLORS[1], lw=1.4, ls="--",
                        label="pending (no room at the 8-node cap)")
        ax.set_title(title, loc="left")
        if ylim:
            ax.set_ylim(0, ylim)
        ax.grid(alpha=0.3)
        ax.legend(frameon=False, loc="lower right" if exp == "exp6" else "upper left")
    for ax in axes[-1]:
        ax.set_xlabel("minutes since the run started")
        ax.set_xlim(left=0)
    fig.tight_layout()
    out = outdir / f"fig-{exp}.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("exps", nargs="*", default=list(EXPS))
    ap.add_argument("--out", default=str(HERE.parent / "docs" / "img"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for e in a.exps:
        plot(e, pathlib.Path(a.out))
