# Experiment 1: API scaling (browser + buyer load)

## Setup
- Mix: 6 browser : 4 buyer users (no viewers, so no video data). Browsers load home/schedule/matches (wait 2-5 s); buyers log in with a seeded account (bcrypt), buy a ticket, get the watch token, list tickets (wait 3-8 s). 1000 pre-seeded accounts.
- Load generator: `ninetyplus-locust-vm` (e2-standard-4, 4 Locust processes), same region as the cluster, over the public Ingress.
- Steps (baseline and tuned-1): 300 users 60 s, 600 / 1000 / 1500 / 2000 users 90 s each, spawn 60 users/s (~8 min). The pilot used 50-400 users at spawn 10 and was cut short by the 1 GB guard (total bytes, not video).
- Cluster: e2-medium nodes, one uvicorn process per api pod, DB on the shared `db-vm` (e2-small, not touched).

## Configs
| Run | api HPA | api requests / limits | probes (api) | node pool |
|---|---|---|---|---|
| pilot, baseline | 2-8 @ 60% CPU | 150m/192Mi, 500m/512Mi | liveness 3 s timeout x4, readiness 3 s | 2-4 |
| tuned-1 | 3-10 @ 50% CPU | 300m/192Mi, 1000m/512Mi | liveness 8 s timeout x6, readiness 5 s | 2-8 |

## Results (steady state = second half of each step; full tables in `<run>/steps.md`)
| Run | users | req/s | fail % | p50 ms | p95 ms | api replicas | nodes |
|---|---|---|---|---|---|---|---|
| baseline | 300 | 23.7 | 14.7 | 6450 | 23000 | 6 | 4 |
| baseline | 600 | 157.4 | 3.8 | 21 | 30000 | 8 | 4 |
| baseline | 1000 | 153.3 | 5.7 | 30 | 30000 | 8 | 4 |
| baseline | 1500 | 150.5 | 13.2 | 340 | 35000 | 8 | 4 |
| baseline | 2000 | 74.5 | 39.8 | 21000 | 60000 | 8 | 4 |
| tuned-1 | 300 | 38.5 | 7.5 | 16 | 20000 | 7 | 6 |
| tuned-1 | 600 | 116.1 | 3.9 | 20 | 30000 | 10 | 8 |
| tuned-1 | 1000 | 135.5 | 6.1 | 30 | 30000 | 10 | 8 |
| tuned-1 | 1500 | 162.5 | 11.8 | 27 | 30000 | 10 | 8 |
| tuned-1 | 2000 | 130.0 | 24.4 | 250 | 60000 | 10 | 8 |

(The pilot, 50-300 users with HPA already at 8 from seeding, ran 0% failures, p50 13-14 ms, p95 39-130 ms, up to 160 req/s; it is kept as the healthy low-load reference.)

Charts: `baseline/charts.png`, `tuned-1/charts.png`, `pilot/charts.png`, overlay `compare.png`. Data used: 2.46 GB of the 80 GB cap (no video).

## What limited throughput
- Healthy up to ~150-160 req/s (about 300 users at this mix); beyond that the system saturates and throughput stays flat at ~150 req/s while errors (502/500) and p95 (30 s timeouts) climb.
- Cloud Monitoring shows the db VM (e2-small) at 90-97% CPU during the saturated steps (api CPU per pod was also at its limit in the baseline). The shared DB is the ceiling: adding api pods does not raise req/s (tuned-1 peak 162 vs 157).
- Baseline failure mode: api pods hit their 500m limit, liveness probes (3 s) failed and pods restarted (1-3 restarts each) -> fewer ready pods -> 502. Login (bcrypt) bursts at ramp-up make the first step the worst (HPA 2 -> 8 takes ~1 min, the Locust ramp is faster than the autoscaler).
- Node CPU only reached 40-76%, so nodes were not the limit; the autoscaler went 4 -> 6 -> 8 nodes in tuned-1 (new nodes ~1-2 min).

## What the tuning changed
Minor gains: at 2000 users 130 vs 75 req/s and 24% vs 40% failures, more headroom for the autoscaler (3 min replicas, 10 max, 8 nodes), and fewer probe-induced kills (pods still restarted 1-2 times each under saturation). Peak throughput hardly moved because the DB is the limit. Further gains need DB changes (bigger VM, larger connection pools, caching of /api/schedule and /api/matches responses, more than one uvicorn worker), which were outside this experiment's caps/rules (DB VM untouched, no code changes).

## Final config (deployed and committed)
api HPA 3-10 @ 50%, api 300m/192Mi requests with 1000m/512Mi limits, liveness 8 s x6, readiness 5 s, node pool max 8 (`gke_max_nodes` default). Locust VM left running for experiments 2 and 3.

## Rerun with a bigger db VM (tuned-db, 2026-12-06 ~13:50 TR)
Same load and api config as tuned-1; only change: db VM e2-small -> e2-medium (`db_machine_type`).

| users | req/s tuned-1 | req/s tuned-db | fail % tuned-1 | fail % tuned-db |
|---|---|---|---|---|
| 300 | 38.5 | 43.8 | 7.5 | 5.9 |
| 600 | 116.1 | 104.3 | 3.9 | 6.9 |
| 1000 | 135.5 | 274.8 | 6.1 | 2.6 |
| 1500 | 162.5 | 254.0 | 11.8 | 5.8 |
| 2000 | 130.0 | 229.9 | 24.4 | 10.1 |

- Ceiling ~160 -> ~250-275 req/s (about 1.7x); at 2000 users failures 24% -> 10%.
- db VM CPU peaked at ~62% (was 90-97%), so the db is no longer the first limit.
- New first limit: the api tier. api pods ran at 100-200% of their CPU request with the HPA pinned at its max of 10, and 3-4 pods stayed Pending because the 8-node cap was full. Remaining failures are on purchase/token/login (bcrypt and writes), p95 still hits the 30 s timeout under overload.
- Data used: 1.0 GB (no video); ledger 62.5 GB of 80 GB. `compare.png` now overlays baseline, tuned-1 and tuned-db.
