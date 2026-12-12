# Experiment 6: soak test (is the system stable over time?)

## Question
Short step tests cannot show slow problems: memory leaks in the api, a database that grows its memory until it swaps,
latency that creeps up as connections or caches pile up. Does the final system stay flat under a constant,
healthy load for a longer period?

## Setup
- Mix 6 browser : 4 buyer (no viewers, so no video data), **300 users held for 22 min** (spawn 10 users/s).
  300 users is a load that Experiment 1 showed is handled without errors.
- Final deployed config (db-vm e2-medium, api HPA 3-10 @ 50 %, node max 8). Locust VM e2-standard-4.
- Independent variable: time (the load is constant). Dependent variables: req/s, failures, p50/p95 latency,
  pod memory (api, live-stats), node CPU/memory, db-vm and origin-vm CPU and memory (Cloud Monitoring).
- Note: the run started right after the spike test, when the api HPA minimum had just been set back to 3, so the
  api went 10 -> 3 -> 10 pods during the first minute.

## What happened
Whole run: **201,129 requests, 5 failures (0.002 %)**, average 31 ms, p95 74 ms, p99 170 ms. Steady state:
157.8 req/s, p50 17 ms, p95 66 ms.

Drift in 4-minute windows (from `soak/steps.md`):

| minutes | req/s | fail % | p50 ms | p95 ms | api MiB/pod | live-stats MiB/pod | node mem % | db CPU % | db mem MB | origin mem MB |
|---|---|---|---|---|---|---|---|---|---|---|
| 2-6 | 158.1 | 0.01 | 17 | 67 | 75 | 67 | 52 | 41 | 1573 | 872 |
| 6-10 | 158.7 | 0.00 | 17 | 68 | 76 | 67 | 52 | 41 | 1583 | 866 |
| 10-14 | 157.9 | 0.00 | 16 | 64 | 76 | 68 | 52 | 41 | 1590 | 859 |
| 14-18 | 157.9 | 0.00 | 17 | 66 | 76 | 68 | 52 | 40 | 1592 | 859 |
| 18-22 | 157.6 | 0.00 | 17 | 68 | 76 | 68 | 52 | 40 | 1594 | 852 |

Charts: `soak-overview.png` (6 panels: throughput/failures, latency, pod memory, nodes, VM memory, VM CPU;
made with `loadtest/plot_soak.py`), all panels in `soak/charts.png`.

## What it means
- **No drift.** Throughput, latency and error rate are the same in the last 4 minutes as in the first (p95 67 -> 68 ms).
- **No memory leak.** api pods stay at 75-76 MiB and live-stats at 67-68 MiB per pod for 20 minutes. db-vm memory
  grew by only 21 MB (PostgreSQL filling its page cache, which levels off), and origin-vm memory went slightly down.
- **The database is comfortable at this load:** 40-41 % CPU on the e2-medium.
- **The only non-flat part is the first minute,** when the api was scaling back up from 3 to 10 pods: p95 up to
  ~4.6 s and 3 of the 5 failures. That is the autoscaler lag from Experiment 5, not a stability issue.
- **Side finding:** even at 300 users the api HPA wants all 10 pods (api CPU ~100 % of its 300m request against a
  50 % target), and 3 of them stay Pending at the 8-node cap. The system is stable, but it has little headroom at
  this load. This agrees with Experiments 4-5: node room is the next thing to raise.

## Conclusion
The final configuration is stable under sustained load: no leaks, no latency creep, 0.002 % errors over 22 minutes.
No config change.
