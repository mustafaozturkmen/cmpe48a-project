# Experiment 5: spike test (how fast does autoscaling react?)

## Question
Experiments 1-2 ramp up in steps, so the autoscaler always gets some warning. Real football traffic does not:
everyone arrives at kick-off. What happens when the load jumps 16x within a few seconds, and does
**pre-warming** (keeping extra pods running before a known peak) help?

## Setup
- Mix 6 browser : 4 buyer (no viewers, so no video data). 1000 seeded accounts, Locust VM e2-standard-4 (4 workers).
- Shape: 50 users for 2 min (calm), then **800 users at 200 users/s** (the jump takes ~4 s), held 5 min.
- Final deployed config: db-vm e2-medium, api HPA 3-10 @ 50 % CPU, 300m/1000m CPU, node pool max 8.
- Independent variable: api pods running *before* the spike: **cold** = HPA minimum 3 (the normal setting),
  **pre-warm** = HPA minimum temporarily 10. Everything else identical. The minimum was set back to 3 afterwards.
- Dependent variables: failures/s, p95 latency, throughput, api replicas, ready vs pending pods, db CPU.
- Note: the node pool was already at its 8-node cap in both runs (left over from the earlier runs today),
  so only the pods were cold, not the nodes. A truly cold cluster (2 nodes) would add another 1-2 min of node start-up.

## What happened

| | Cold (min 3 pods) | Pre-warmed (min 10 pods) |
|---|---|---|
| api pods ready before the spike | 3 | 7 (3 stay Pending: no room on 8 nodes) |
| First 60 s after the jump | 59 req/s, 6.9 % failed, p95 up to 31 s | 99 req/s, 5.9 % failed, p95 up to 30 s |
| 60-180 s | 201 req/s, 3.5 % failed | 198 req/s, 2.7 % failed |
| 180-300 s | 291 req/s, 0.9 % failed, p95 still 30 s spikes | **347 req/s, 0.2 % failed, p95 1.5 s** |
| Steady state (second half of the 800 step) | 275 req/s, 1.25 % failed, p95 1.4 s | 321 req/s, 0.42 % failed, p95 0.87 s |
| Whole run | 67,763 requests, 2.06 % failed, p95 8.7 s | 75,180 requests, 1.44 % failed, p95 2.0 s |
| Time until stable (~380 req/s, no failures) | ~4 min after the jump | ~3 min after the jump |

Failures were 502/500 and 30 s timeouts on login, purchase, watch-token and schedule (all calls that hit the
database), never on the frontend.

Charts: `spike-cold/charts.png`, `spike-prewarm/charts.png`, overlay `compare.png`.

## What it means
1. **The HPA itself is quick:** in the cold run it went 3 -> 7 -> 10 pods within ~1.3 min of the jump. HPA
   (Horizontal Pod Autoscaler) checks CPU every 15 s and adds pods when the average is above 50 % of the request.
2. **But new pods do not all become useful.** At the 8-node cap only 6-7 api pods fit; the other 3 stay
   *Pending* (created, but no node has room for their CPU request). So "max 10" is really "max ~7" today.
3. **Overload makes it worse for a while.** Right after the jump, the ready api pods *dropped* (cold 3 -> 1,
   pre-warm 7 -> 5): pods that are 100 % busy answer their readiness probe too slowly, the load balancer takes them
   out, and the remaining pods get even more traffic. That is why throughput comes in waves (up, crash, up) for the
   first 3-4 minutes instead of rising smoothly. The db VM's CPU climbed to 70-85 % at the same time.
4. **Pre-warming helps, but does not remove the first-minute burst.** With 7 pods ready from the start the system
   settled ~1 min earlier, served 11 % more requests, and the whole-run p95 fell from 8.7 s to 2.0 s. The first
   60 s still had ~6 % failures: a 16x jump in 4 s is more than even 7 pods + one database can absorb instantly.

## Conclusion
For a known peak (a kick-off time), pre-warming is worth it: raise the api HPA minimum (and the node pool minimum)
a few minutes before kick-off and lower it after. To also remove the first-minute burst the next steps would be
more node room (a higher node cap or bigger nodes, so the 3 Pending pods can run), a less aggressive readiness
probe under overload, and caching the read-heavy `/api/schedule` so the database is not the shared choke point.
Config after the experiment: unchanged final config (api HPA minimum back to 3).
