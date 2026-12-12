# Experiment 4: mixed workload on the final configuration

## Question
Experiments 1-3 each stress one path (api or video) and were used to tune the system. How much does the system
*as delivered* handle when all three user types arrive together, and which part gives up first?

## Setup
- Realistic mix **6 browser : 2 buyer : 2 viewer** (a viewer buys a ticket and watches; buyers buy and leave;
  browsers only look around). 2-4 live broadcasts kept running with `scripts/start-now.sh gcp`.
- Steps: 100 users 90 s, then 300 / 600 / 900 / 1200 users 100 s each, spawn 20 users/s (~8.5 min).
- Final config, no tuning: db-vm e2-medium, api HPA 3-10 @ 50 %, video-edge HPA 2-8 @ 70 %, edge cache on with
  1 s playlist micro-cache, node pool max 8 (it was already at 8 from the previous runs).
- Independent variable: number of users. Dependent: req/s, fail %, p50/p95, api pods ready/pending, node CPU,
  db/origin VM CPU, origin request rate, video data.
- Video data used: 7.3 GB (ledger total 76.5 GB of the 80 GB cap).

## What happened (steady state = second half of each step)

| users | req/s | fail % | p50 ms | p95 ms | api pods (wanted / ready) | node CPU % | db CPU % | origin seg req/s |
|---|---|---|---|---|---|---|---|---|
| 100 | 73.6 | 0.00 | 11 | 53 | 5 / 5 | 24 | 9-21 | 2.8 |
| 300 | 210.9 | 0.00 | 9 | 51 | 10 / 7 | 39 | 30 | 1.0 |
| 600 | 420.4 | 0.00 | 10 | 84 | 10 / 7 | 65 | 47-72 | 1.0 |
| 900 | 628.4 | 0.01 | 10 | 200 | 10 / 7 | 92 | 87-92 | 1.0 |
| 1200 | 649.1 | 0.78 | 10 | 1500 | 10 / 4-6 | 79-90 | no sample (≥ 92 at the end of the 900 step) | 1.1 |

(db CPU: Cloud Monitoring 1-min samples; the last sample is at the end of the 900 step.)

Whole run: 184,962 requests, 439 failures (0.24 %). **Video: 56,631 playlist/segment requests with 2 failures**
(p95 9-14 ms); live stats 27,518 requests, 0 failures. All other failures were api calls that touch the database:
purchase 148, watch-token 97, schedule 74, matches 82, login 24 (502/500 and 30 s timeouts).

Charts: `mixed-overview.png` (made with `loadtest/plot_mixed.py`), all panels in `mixed/charts.png`.

## What it means
- **Healthy capacity of the delivered system: about 900 concurrent mixed users, ~630 req/s, < 0.1 % errors,
  p95 ≤ 200 ms.** Throughput grows linearly with users up to 900 (each user ≈ 0.7 req/s).
- **At 1200 users it saturates:** throughput stops growing (~650 req/s), failures appear (0.8 %), p95 rises to
  1.5 s with 30 s timeout bursts.
- **Two limits arrive at the same time:** db-vm CPU reaches ~90 % already at 900 users (one PostgreSQL behind every api call), and the
  8 GKE nodes reach ~90 % CPU. The api HPA wants 10 pods from 300 users on, but only 7 fit; 3 stay Pending at the
  node cap, and under overload the ready count drops further (6, then 4), the same effect as in Experiment 5.
- **The video path is not the limit.** Video requests almost never failed and the origin stayed at ~1 segment
  request/s and ~15 % CPU while viewers grew, which confirms Experiments 2-3 under a mixed load.

## Conclusion
No config change (this was a measurement of the final system). To go beyond ~900 users the next levers are, in order:
take read load off PostgreSQL (short-TTL cache for `/api/schedule` and `/api/matches`, which are over 80 % of api calls),
more node room (node cap above 8 or bigger nodes, so the Pending api pods can run), and a bigger or replicated database.
