"""Soak overview chart for one run: loadtest/.venv/bin/python loadtest/plot_soak.py <run dir> <out.png>"""
import csv, sys, collections
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
d = sys.argv[1]; out = sys.argv[2]
hist = [r for r in csv.DictReader(open(f"{d}/locust_stats_history.csv")) if r["Name"] == "Aggregated"]
t0 = int(hist[0]["Timestamp"])
def series(fn):
    s = collections.defaultdict(list)
    for r in csv.DictReader(open(f"{d}/{fn}")):
        s[r["metric"]].append(((float(r["ts"]) - t0) / 60, float(r["value"])))
    return {k: sorted(v) for k, v in s.items()}
m, mon = series("metrics.csv"), series("monitoring.csv")
num = lambda v: float(v) if v not in ("", "N/A") else float("nan")
ACC, INK = "#ff4a1c", "#111111"
fig, ax = plt.subplots(3, 2, figsize=(11, 8.2), sharex=True)
def line(a, pts, label, c, **kw):
    if pts: a.plot([p[0] for p in pts], [p[1] for p in pts], color=c, label=label, lw=1.8, **kw)
ht = [(int(r["Timestamp"]) - t0) / 60 for r in hist]
a = ax[0][0]; a.plot(ht, [float(r["Requests/s"]) for r in hist], color=INK, lw=1.2, label="req/s")
a.plot(ht, [float(r["Failures/s"]) * 100 for r in hist], color=ACC, lw=1.2, label="failures/s ×100")
a.set_title("Throughput and failures (300 users)", loc="left"); a.set_ylim(0, 200)
a = ax[0][1]; a.plot(ht, [num(r["50%"]) for r in hist], color=INK, lw=1.2, label="p50")
a.plot(ht, [num(r["95%"]) for r in hist], color=ACC, lw=1.2, label="p95"); a.set_ylim(0, 300)
a.set_title("Latency, ms (y axis cut at 300 ms)", loc="left")
a = ax[1][0]; line(a, m.get("pod_mem_mi_avg.api"), "api", INK); line(a, m.get("pod_mem_mi_avg.live-stats"), "live-stats", ACC)
a.set_ylim(0, 100); a.set_title("Pod memory, MiB per pod", loc="left")
a = ax[1][1]; line(a, m.get("node_cpu_pct_avg"), "node CPU % (avg)", INK); line(a, m.get("node_mem_pct_avg"), "node memory % (avg)", ACC)
a.set_ylim(0, 100); a.set_title("GKE nodes (8 × e2-medium)", loc="left")
a = ax[2][0]; line(a, mon.get("db_mem_MB"), "db-vm", INK); line(a, mon.get("origin_mem_MB"), "origin-vm", ACC)
a.set_ylim(0, 2000); a.set_title("VM memory used, MB (Cloud Monitoring)", loc="left")
a = ax[2][1]; line(a, mon.get("db_cpu_pct"), "db-vm", INK, marker="o", ms=3); line(a, mon.get("origin_cpu_pct"), "origin-vm", ACC, marker="o", ms=3)
a.set_ylim(0, 100); a.set_title("VM CPU %, 1-min samples (Cloud Monitoring)", loc="left")
for row in ax:
    for a in row:
        a.grid(alpha=.3); a.legend(fontsize=8, frameon=False, loc="lower right" if a is ax[0][0] else "upper right"); a.spines[["top", "right"]].set_visible(False)
for a in ax[2]: a.set_xlabel("minutes since the run started"); a.set_xlim(0, 23)
fig.tight_layout(); fig.savefig(out, dpi=130)
