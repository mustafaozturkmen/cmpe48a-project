#!/usr/bin/env python3
"""Charts + step table for one run, or a comparison of several runs.

  loadtest/.venv/bin/python loadtest/plot.py <run_dir>                     -> <run_dir>/charts.png, steps.md
  loadtest/.venv/bin/python loadtest/plot.py --compare <run_dir> <run_dir>... --out <file.png> [--kind spike]

Inputs per run: locust_stats_history.csv (Locust), metrics.csv (collect.py), monitoring.csv (gcp, optional).
One panel per measure (no dual axes); x = minutes since the run started.
"""
import argparse
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#8f5bd6", "#6b6b6b"]
plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": "#e6e6e6", "grid.linewidth": 0.6, "lines.linewidth": 2,
                     "axes.prop_cycle": matplotlib.cycler(color=COLORS), "font.size": 9,
                     "legend.frameon": False, "legend.fontsize": 8})


def load(run_dir):
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    t0 = meta["start"]
    h = pd.read_csv(os.path.join(run_dir, "locust_stats_history.csv"))
    h["min"] = (h["Timestamp"] - t0) / 60
    # Locust writes 0 percentiles for windows without requests: plot those as gaps, not as 0 ms.
    for c in ("50%", "95%"):
        h[c] = pd.to_numeric(h[c], errors="coerce").where(lambda s: s > 0)
    agg = h[h["Name"] == "Aggregated"].copy()
    per = h[h["Name"] != "Aggregated"].copy()
    frames = []
    for f in ("metrics.csv", "monitoring.csv"):
        p = os.path.join(run_dir, f)
        if os.path.exists(p) and os.path.getsize(p) > 20:
            frames.append(pd.read_csv(p))
    m = pd.concat(frames) if frames else pd.DataFrame(columns=["ts", "metric", "value"])
    m["min"] = (m["ts"] - t0) / 60
    return meta, agg, per, m


def series(m, prefix):
    sub = m[m["metric"].str.startswith(prefix)]
    return {k: g.sort_values("min") for k, g in sub.groupby("metric")}


def panel(ax, title, curves, ylabel=""):
    any_ = False
    for label, (x, y) in curves.items():
        if len(x):
            ax.plot(x, y, label=label)
            any_ = True
    ax.set_title(title, loc="left", fontsize=10)
    ax.set_ylabel(ylabel)
    if not any_:
        ax.text(0.5, 0.5, "no data", transform=ax.transAxes, ha="center", va="center", color="#9c9c9c")
    elif len(curves) > 1:
        ax.legend(loc="upper left")


def single(run_dir):
    meta, agg, per, m = load(run_dir)
    p = {}
    for name in ("hpa_replicas.", "pod_cpu_m.", "hpa_cpu_pct.", "container_cpu_pct.", "lb_rps.",
                 "pod_mem_mi_avg."):
        p[name] = {k.split(".", 1)[1]: (g["min"], g["value"]) for k, g in series(m, name).items()}

    def one(k):
        g = m[m["metric"] == k].sort_values("min")
        return g["min"], g["value"]

    panels = [
        ("Users", {"users": (agg["min"], agg["User Count"])}, ""),
        ("Throughput (req/s)", {"requests/s": (agg["min"], agg["Requests/s"])}, "req/s"),
        ("Failures (req/s)", {"failures/s": (agg["min"], agg["Failures/s"])}, "req/s"),
        ("Latency, all requests (ms)", {"p50": (agg["min"], agg["50%"]), "p95": (agg["min"], agg["95%"])}, "ms"),
    ]
    key = [n for n in ("/api/schedule", "/api/watch/[id]/token", "/api/broadcasts/[id]/purchase",
                       "/live/[id]/seg.ts", "/live/[id]/index.m3u8") if n in set(per["Name"])]
    panels.append(("p95 latency per endpoint (ms)",
                   {n: (per[per["Name"] == n]["min"], per[per["Name"] == n]["95%"]) for n in key}, "ms"))
    if p["hpa_replicas."]:
        panels.append(("Replicas (HPA)", p["hpa_replicas."], "pods"))
        panels.append(("Nodes", {"nodes": one("nodes"), "ready": one("nodes_ready"),
                                 "pending pods": one("pods_pending")}, ""))
        panels.append(("HPA CPU (% of request)", p["hpa_cpu_pct."], "%"))
        panels.append(("Node CPU (%)", {"avg": one("node_cpu_pct_avg"), "max": one("node_cpu_pct_max")}, "%"))
        if (m["metric"] == "node_mem_pct_avg").any():
            panels.append(("Node memory (% of allocatable)", {"avg": one("node_mem_pct_avg"),
                                                             "max": one("node_mem_pct_max")}, "%"))
        if p["pod_mem_mi_avg."]:
            panels.append(("Pod memory, average per pod (MiB)", p["pod_mem_mi_avg."], "MiB"))
    if p["container_cpu_pct."]:
        panels.append(("Container CPU (% of a core, local)", p["container_cpu_pct."], "%"))
    panels.append(("Origin requests/s (playlists are never cached)",
                   {"all": one("origin_rps"), "segments (.ts)": one("origin_seg_rps")}, "req/s"))
    if (m["metric"] == "origin_sent_MBps").any():
        panels.append(("Origin VM (Cloud Monitoring)", {"sent MB/s": one("origin_sent_MBps")}, "MB/s"))
        panels.append(("VM CPU (Cloud Monitoring, %)", {"origin": one("origin_cpu_pct"),
                                                         "db": one("db_cpu_pct")}, "%"))
    if (m["metric"] == "db_mem_MB").any():
        panels.append(("VM memory used (Cloud Monitoring, MB)", {"origin": one("origin_mem_MB"),
                                                                 "db": one("db_mem_MB")}, "MB"))
    if p["lb_rps."]:
        panels.append(("Load balancer req/s per backend", p["lb_rps."], "req/s"))

    cols = 2
    rows = (len(panels) + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(13, 2.7 * rows), sharex=True, squeeze=False)
    for ax, (title, curves, yl) in zip(axes.flat, panels):
        panel(ax, title, curves, yl)
    for ax in list(axes.flat)[len(panels):]:
        ax.axis("off")
    for ax in axes[-1]:
        ax.set_xlabel("minutes")
    fig.suptitle(f"{meta['experiment']} / {meta['run']}  ({meta['target']}, mix {meta['mix']}, "
                 f"steps {meta['steps']}, edge cache {meta.get('edge_cache')})", fontsize=11)
    fig.tight_layout()
    out = os.path.join(run_dir, "charts.png")
    fig.savefig(out, dpi=110)
    print(f"wrote {out}")
    steps_table(run_dir, meta, agg, m)
    if len(meta["steps"].split(",")) == 1:
        windows_table(run_dir, meta, agg, m)


def windows_table(run_dir, meta, agg, m, every=4.0):
    """Single long step (soak): one row per `every` minutes, skipping the first window (ramp)."""
    u, s = meta["steps"].split(":")
    end = float(s) / 60
    rows, a = [], every / 2
    while a < end - 0.5:
        b = min(a + every, end)
        w = agg[(agg["min"] >= a) & (agg["min"] < b)]
        mw = m[(m["min"] >= a) & (m["min"] < b)]

        def mean(metric, fmt="{:.0f}"):
            v = mw[mw["metric"] == metric]["value"]
            return fmt.format(v.mean()) if len(v) else "-"

        rps = w["Requests/s"].mean() if len(w) else 0
        fail = w["Failures/s"].mean() if len(w) else 0
        rows.append(f"| {a:.0f}-{b:.0f} | {rps:.1f} | {100 * fail / rps if rps else 0:.2f} | "
                    f"{w['50%'].median():.0f} | {w['95%'].median():.0f} | {mean('hpa_replicas.api')} | "
                    f"{mean('nodes')} | {mean('node_cpu_pct_avg')} | {mean('node_mem_pct_avg')} | "
                    f"{mean('pod_cpu_m.api')} | {mean('pod_mem_mi_avg.api')} | {mean('pod_mem_mi_avg.live-stats')} | "
                    f"{mean('db_cpu_pct')} | {mean('db_mem_MB')} | {mean('origin_mem_MB')} |")
        a = b
    hdr = ("| minutes | req/s | fail % | p50 ms | p95 ms | api pods | nodes | node CPU % | node mem % | "
           "api CPU m (all pods) | api MiB/pod | live-stats MiB/pod | db CPU % | db mem MB | origin mem MB |\n"
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    txt = (f"\n## Drift over time ({every:.0f}-minute windows, {u} users)\n\n" + hdr + "\n" + "\n".join(rows) + "\n")
    open(os.path.join(run_dir, "steps.md"), "a").write(txt)
    print(txt)


def steps_table(run_dir, meta, agg, m):
    """One row per load step: steady-state averages over the second half of each step."""
    rows, t = [], 0.0
    for part in meta["steps"].split(","):
        u, s = part.split(":")
        a, b = (t + float(s) / 2) / 60, (t + float(s)) / 60
        t += float(s)
        w = agg[(agg["min"] >= a) & (agg["min"] < b)]
        mw = m[(m["min"] >= a) & (m["min"] < b + 0.25)]

        def mean(metric):
            v = mw[mw["metric"] == metric]["value"]
            return f"{v.mean():.1f}" if len(v) else "-"

        def mx(prefix):
            v = mw[mw["metric"].str.startswith(prefix)]
            return " ".join(f"{k.split('.', 1)[1]}={int(g.max())}" for k, g in v.groupby("metric")["value"]) or "-"

        if not len(w):                      # run stopped early (data cap / failure): step never reached
            rows.append(f"| {u} | {s} | - | - | - | - | - | - | - | - | - |")
            continue
        rps = w["Requests/s"].mean()
        fail = w["Failures/s"].mean() if len(w) else 0
        rows.append(f"| {u} | {s} | {rps:.1f} | {100 * fail / rps if rps else 0:.2f} | "
                    f"{w['50%'].median() if len(w) else 0:.0f} | {w['95%'].median() if len(w) else 0:.0f} | "
                    f"{mx('hpa_replicas.')} | {mean('nodes')} | {mean('node_cpu_pct_avg')} | {mean('origin_rps')} | {mean('origin_seg_rps')} |")
    hdr = ("| users | step s | req/s | fail % | p50 ms | p95 ms | max replicas | nodes | node CPU % | origin req/s | origin seg/s |\n"
           "|---|---|---|---|---|---|---|---|---|---|---|")
    txt = (f"Steady state per step (second half of each step) for {meta['experiment']}/{meta['run']}; "
           f"video {meta.get('video_gb', '?')} GB, total {meta.get('total_gb', '?')} GB received.\n\n"
           + hdr + "\n" + "\n".join(rows) + "\n")
    open(os.path.join(run_dir, "steps.md"), "w").write(txt)
    print(txt)


SPIKE_SPECS = [
    ("Users", lambda a, p, m: (a["min"], a["User Count"])),
    ("Throughput (req/s)", lambda a, p, m: (a["min"], a["Requests/s"])),
    ("Failures (req/s)", lambda a, p, m: (a["min"], a["Failures/s"])),
    ("p95 latency, all (ms)", lambda a, p, m: (a["min"], a["95%"])),
    ("api replicas (HPA current)", lambda a, p, m: _metric(m, "hpa_replicas.api")),
    ("api pods ready", lambda a, p, m: _metric(m, "pods_ready.api")),
    ("Pending pods", lambda a, p, m: _metric(m, "pods_pending")),
    ("Nodes", lambda a, p, m: _metric(m, "nodes")),
    ("api HPA CPU (% of request)", lambda a, p, m: _metric(m, "hpa_cpu_pct.api")),
    ("db VM CPU % (Cloud Monitoring)", lambda a, p, m: _metric(m, "db_cpu_pct")),
]


def compare(run_dirs, out, kind="video"):
    runs = [load(d) for d in run_dirs]
    names = [f"{r[0]['experiment']}/{r[0]['run']}" for r in runs]
    specs = SPIKE_SPECS if kind == "spike" else [("Users", lambda a, p, m: (a["min"], a["User Count"])),
             ("Throughput (req/s)", lambda a, p, m: (a["min"], a["Requests/s"])),
             ("p95 latency, all (ms)", lambda a, p, m: (a["min"], a["95%"])),
             ("p95 video segment latency (ms)", lambda a, p, m: _endpoint(p, "/live/[id]/seg.ts")),
             ("Failures (req/s)", lambda a, p, m: (a["min"], a["Failures/s"])),
             ("Total replicas (all HPAs)", lambda a, p, m: _sum_by_ts(m, "hpa_replicas.")),
             ("Nodes", lambda a, p, m: _metric(m, "nodes")),
             ("Origin segment requests/s (edge cache misses)", lambda a, p, m: _metric(m, "origin_seg_rps")),
             ("Origin requests/s (all, incl. playlists)", lambda a, p, m: _metric(m, "origin_rps")),
             ("Origin VM CPU % (Cloud Monitoring)", lambda a, p, m: _metric(m, "origin_cpu_pct"))]
    fig, axes = plt.subplots((len(specs) + 1) // 2, 2, figsize=(13, 2.7 * ((len(specs) + 1) // 2)), sharex=True)
    for ax, (title, fn) in zip(axes.flat, specs):
        panel(ax, title, {n: fn(a, p, m) for n, (_, a, p, m) in zip(names, runs)})
    for ax in axes[-1]:
        ax.set_xlabel("minutes")
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    print(f"wrote {out}")


def _endpoint(per, name):
    g = per[per["Name"] == name]
    return g["min"], g["95%"]


def _metric(m, k):
    g = m[m["metric"] == k].sort_values("min")
    return g["min"], g["value"]


def _sum_by_ts(m, prefix):
    g = m[m["metric"].str.startswith(prefix)].groupby("min")["value"].sum().reset_index()
    return g["min"], g["value"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dirs", nargs="+")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--out", default="compare.png")
    ap.add_argument("--kind", choices=["video", "spike"], default="video",
                    help="compare panels: video (exp2/3 style) or spike (api replicas, pending pods, nodes)")
    a = ap.parse_args()
    if a.compare:
        compare(a.run_dirs, a.out, a.kind)
    else:
        for d in a.run_dirs:
            single(d)
