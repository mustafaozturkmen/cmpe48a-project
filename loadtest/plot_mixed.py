"""Compact overview chart for a stepped run: loadtest/.venv/bin/python loadtest/plot_mixed.py <run dir> <out.png>"""
import csv, sys, collections
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
d, out = sys.argv[1], sys.argv[2]
hist = [r for r in csv.DictReader(open(f"{d}/locust_stats_history.csv")) if r["Name"] == "Aggregated"]
t0 = int(hist[0]["Timestamp"])
num = lambda v: float(v) if v not in ("", "N/A") else float("nan")
def series(fn):
    s = collections.defaultdict(list)
    for r in csv.DictReader(open(f"{d}/{fn}")):
        s[r["metric"]].append(((float(r["ts"]) - t0) / 60, float(r["value"])))
    return {k: sorted(v) for k, v in s.items()}
m, mon = series("metrics.csv"), series("monitoring.csv")
ACC, INK, GREY = "#ff4a1c", "#111111", "#8a8a8a"
ht = [(int(r["Timestamp"]) - t0) / 60 for r in hist]
users = [int(r["User Count"]) for r in hist]
fig, ax = plt.subplots(3, 2, figsize=(11, 8.2), sharex=True)
def line(a, pts, label, c, **kw):
    if pts: a.plot([p[0] for p in pts], [p[1] for p in pts], color=c, label=label, lw=1.8, **kw)
a = ax[0][0]; a.plot(ht, users, color=INK, lw=1.8, label="users"); a.set_title("Users (steps)", loc="left")
a = ax[0][1]; a.plot(ht, [num(r["Requests/s"]) for r in hist], color=INK, lw=1.2, label="req/s"); a.set_title("Throughput, req/s", loc="left")
a = ax[1][0]; a.plot(ht, [num(r["Failures/s"]) for r in hist], color=ACC, lw=1.2, label="failures/s"); a.set_title("Failures/s (all api calls; video had 2 in 56,631)", loc="left")
a = ax[1][1]; a.plot(ht, [num(r["50%"]) for r in hist], color=INK, lw=1.2, label="p50")
a.plot(ht, [num(r["95%"]) for r in hist], color=ACC, lw=1.2, label="p95"); a.set_ylim(0, 3000); a.set_title("Latency, ms (y axis cut at 3 s)", loc="left")
a = ax[2][0]; line(a, m.get("hpa_desired.api"), "api pods wanted (HPA)", GREY, ls="--"); line(a, m.get("pods_ready.api"), "api pods ready", INK)
line(a, m.get("pods_pending"), "pending pods (no room, 8-node cap)", ACC); a.set_ylim(0, 11); a.set_title("api pods", loc="left")
a = ax[2][1]; line(a, mon.get("db_cpu_pct"), "db-vm CPU %", INK, marker="o", ms=3); line(a, m.get("node_cpu_pct_avg"), "GKE node CPU % (avg)", ACC)
line(a, mon.get("origin_cpu_pct"), "origin-vm CPU %", GREY, marker="o", ms=3); a.set_ylim(0, 100); a.set_title("CPU", loc="left")
for row in ax:
    for a in row:
        a.grid(alpha=.3); a.legend(fontsize=8, frameon=False, loc="upper left"); a.spines[["top", "right"]].set_visible(False)
for a in ax[2]: a.set_xlabel("minutes since the run started"); a.set_xlim(0, max(ht) + 0.3)
fig.tight_layout(); fig.savefig(out, dpi=130)
