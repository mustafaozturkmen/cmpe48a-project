# Experiment 3: edge cache off vs on

## Setup
- Same load profile for both runs, back to back: viewers only (login, ticket, token, signed HLS playback with playlist every 2 s, newest segments, live stats every 3 s, hopping between 2-3 live broadcasts), steps 100 users 60 s, 300 users 90 s, 500 users 120 s, spawn 10/s (~5.5 min). Kept at <= 500 viewers so the api/db/node-cap limit found in experiment 2 does not mask the cache effect.
- Load generator: `ninetyplus-locust-vm` (4 workers). Cluster at 8 nodes (cap), api HPA 3-10 @50%, video-edge HPA 2-8 @70% (100m/500m), 1 s playlist micro-cache in both runs. Origin and db VMs untouched.
- Only difference: `EDGE_CACHE=off` (every segment request is proxied to the origin VM, `X-Cache-Status: BYPASS`) vs `EDGE_CACHE=on` (segments cached per edge pod, MISS then HIT). Both states verified before each run.
- One run per state (no repeat: the gap is two orders of magnitude, far above run-to-run noise).

## Results (steady state = second half of each step; full tables in `<run>/steps.md`)
| Users | Cache | req/s | fail % | p50 ms | p95 ms | edge pods | origin seg req/s | origin req/s (all) |
|---|---|---|---|---|---|---|---|---|
| 100 | off | 136 | 0.00 | 7 | 19 | 2 | 56.8 | 106.9 |
| 100 | on | 128 | 0.00 | 6 | 22 | 2 | 3.3 | 6.3 |
| 300 | off | 390 | 0.00 | 6 | 39 | 4 | 148.2 | 291.7 |
| 300 | on | 396 | 0.00 | 5 | 10 | 2 | 1.1 | 2.2 |
| 500 | off | 616 | 0.07 | 8 | 695 | 8 | 214.9 | 433.0 |
| 500 | on | 549 | 0.49 | 5 | 11 | 3 | 1.3 | 2.7 |

Origin VM (Cloud Monitoring, 1 min points, 100 -> 300 -> 500 users):

| Cache | origin CPU % | origin sent MB/s | total video |
|---|---|---|---|
| off | 15 -> 29-36 -> 43-77 (peak 77) | 0.1 -> 6-21 -> 39-59 (peak 59) | 10.7 GB |
| on | 16 -> 19 -> 15-16 (flat) | 0.2-0.5 (flat) | 11.9 GB |

Charts: `compare.png` (overlay), `cache-off/charts.png`, `cache-on/charts.png`.

## What it shows
- Without the cache the origin must serve every segment to every viewer: segment requests grow linearly with viewers (57 -> 148 -> 215 req/s) and the origin VM's CPU and egress grow with them, 77% CPU and ~59 MB/s at only 500 viewers (~120 MB/s of video leaves the edge in total, so about half of the bytes still went through the origin per request). Extrapolating linearly, the origin VM saturates at roughly 600-700 viewers: its CPU and network are the next ceiling, and it is a single VM that does not autoscale.
- With the cache, origin segment requests are about 1-3 req/s whatever the viewer count (a cache miss is paid once per segment per edge pod, so it depends on edge pods x live broadcasts, not on viewers), origin CPU stays at ~15% and egress under 1 MB/s. That is a 99% cut in origin segment requests and ~99% in origin egress at 500 viewers.
- Latency: video p95 is clearly worse without the cache during the ramp to 500 users (p95 of segments up to ~3.7 s vs < 0.6 s with cache, see `compare.png`), because the origin is queueing; steady state p95 for all requests 695 ms vs 11 ms.
- Scaling consequence: without the cache the edge tier has to add pods just to proxy (8 pods at 500 viewers, the HPA max; 3 with the cache), and every viewer adds origin load, so capacity is capped by the one origin VM. With the cache the edge pods scale horizontally and the origin stays flat; viewer capacity is then limited by the edge pods and by the api/db tier (experiment 2), not by the video source.
- The brief failure burst at ~3.5 min in both runs (0.07% vs 0.49% in steady state, with a spike when the 500-user step ramps in) is on login/purchase/token/schedule calls (api/db/HPA lag, same as experiments 1 and 2), not on video requests; it is not caused by the cache setting (the cache-on run had slightly more of those errors, within noise).
- Throughput is similar in both runs (viewer demand is fixed by the load shape); the cache's benefit is on the origin side and on tail latency, not on req/s.

## Final state
Cache restored: `EDGE_CACHE=on` in `k8s/video-edge.yaml` and in the live Deployment, verified MISS then HIT on a segment (caches are per edge pod, so a second fetch through the load balancer can land on another pod and show MISS again) and the playlist EXPIRED/HIT.

## Data used
cache-off 10.9 GB, cache-on 12.1 GB (total incl. API). Ledger total after this experiment: 61.4 GB of 80 GB.
