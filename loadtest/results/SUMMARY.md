# Load tests: overall summary

Tooling: Locust on `ninetyplus-locust-vm` (e2-standard-4, 4 workers, never CPU-bound) against the public Ingress, 1000 pre-seeded accounts, collector every 15 s (HPA, pods, nodes, origin request rate) plus Cloud Monitoring (origin/db CPU, origin egress). Details per experiment in `exp1/`, `exp2/`, `exp3/` `SUMMARY.md`.

## Findings
| Exp | Question | Key result |
|---|---|---|
| 1 API scaling (6 browser : 4 buyer) | where does the api saturate? | Healthy to ~150-160 req/s (~300 users). Above that throughput stays flat while 502/500 and 30 s timeouts climb. The ceiling is the shared db VM (e2-small, 90-97% CPU), not the api pods or nodes. Tuning (3-10 pods, bigger CPU, looser probes, 8 nodes) gave small gains: at 2000 users 130 vs 75 req/s and 24% vs 40% failures. |
| 2 Video scaling (1 browser : 9 viewer) | does video scale and does the edge shield the origin? | Request rate ~1.2 req/s per viewer; 0 video errors up to 800 viewers; origin segment requests flat at 1-5 req/s. Tuning (100m/500m CPU, 1 s playlist micro-cache, HPA 2-8 @70%): same capacity at 600 viewers with half the edge pods, origin playlist load -98% (255 -> 3.7 req/s). Above ~600 viewers the failures are on api calls (login/purchase/token) from the db VM and the 8-node cap (3 api pods Pending), not on video. |
| 3 Edge cache off vs on (500 viewers) | what does the origin absorb without the cache? | Off: origin segment requests 215 req/s, origin CPU 77%, egress 59 MB/s, segment p95 up to ~3.7 s, edge HPA pinned at 8. On: 1.3 req/s, ~15% CPU, < 1 MB/s, edge 3 pods. The single origin VM would saturate at roughly 600-700 viewers without the cache. |
| 4 Mixed workload, final config (6 browser : 2 buyer : 2 viewer, 100-1200 users) | what does the delivered system handle? | Healthy to ~900 users: 628 req/s, 0.01% failures, p95 200 ms. At 1200 users throughput flattens at ~650 req/s, 0.78% failures, p95 1.5 s. db-vm and node CPU both ~90%; only 7 of 10 api pods fit on 8 nodes. Video: 2 failures in 56,631 requests. |
| 5 Spike 50 -> 800 users in ~4 s (cold vs pre-warmed api) | how fast does autoscaling react? | Cold: HPA 3 -> 10 in ~1.3 min, but 3-4 min of failure waves (overloaded pods fail readiness); run 2.06% failed, p95 8.7 s. Pre-warmed (HPA min 10 for the run): 1.44% failed, p95 2.0 s, stable ~1 min sooner. First 60 s ~6% failures either way. |
| 6 Soak, 300 users for 22 min | is it stable over time? | 201,129 requests, 5 failures (0.002%); req/s, p95 (66-68 ms), pod memory (api 75-76 MiB) and VM memory flat. No leak or drift. |

## Bottlenecks (in the order they appear)
1. db VM (e2-small): caps api throughput at ~150-160 req/s and causes the failures above ~600 viewers (login/purchase/token/schedule). Fixed after the night run: db VM -> e2-medium raised the ceiling to ~250-275 req/s (exp1 `tuned-db`, db CPU ~62%); the api tier (HPA max 10 + 8-node cap) is now the first limit.
2. Node pool cap of 8 e2-medium: at the cap pods stay Pending (3 api pods in experiment 2); new nodes also take 1-2 min, slower than the Locust ramp.
3. Autoscaler lag: HPA 2 -> 8 takes ~1 min, so each ramp step has a short error burst on api calls.
4. Origin VM: not a limit with the edge cache (15-30% CPU); would be without it (exp 3).

## Config: original vs final deployed
| Component | Original | Final |
|---|---|---|
| api HPA | 2-8 @ 60% CPU | 3-10 @ 50% CPU |
| api requests / limits | 150m/192Mi, 500m/512Mi | 300m/192Mi, 1000m/512Mi |
| api probes | liveness 3 s x4, readiness 3 s | liveness 8 s x6, readiness 5 s |
| video-edge HPA | 2-6 @ 60% CPU | 2-8 @ 70% CPU |
| video-edge requests / limits | 50m/32Mi, 250m/128Mi | 100m/48Mi, 500m/128Mi |
| video-edge cache | segments cached, playlists never | `EDGE_CACHE=on`, segments cached per pod + 1 s playlist micro-cache |
| node pool | max 4 | max 8 (user-set hard cap) |
| db VM | e2-small | e2-medium (after the night run) |

## Data and cost
Experiments 4-6 (12 Dec 2026, final config): exp4 9.0 GB (7.3 GB video), exp5 2 x ~1 GB, exp6 3.0 GB; ledger total 76.5 GB of the 80 GB cap. Details in `exp4/`, `exp5/`, `exp6/` `SUMMARY.md`.

Video data (ledger `data-ledger.csv`): exp1 2.5 GB (no video), exp2 36.0 GB (14.5 + 11.5 + 10.0), exp3 23.0 GB (10.9 + 12.1). Total 61.4 GB of the 80 GB cap (62.5 GB with the exp1 db rerun). At the observed egress price this is well under the ~$15 worst case the cap was sized for. The Locust VM is destroyed by the orchestrator after the experiments.

## Open suggestions (need the user's decision)
- Done: db VM e2-medium (~1.7x api ceiling). Next levers: api HPA max above 10 together with a node cap above 8, or more than one uvicorn worker per pod.
- API response caching for `/api/schedule` and `/api/matches` (short TTL at the edge or in the app) and more than one uvicorn worker per pod: cuts db load for read-heavy browsing.
- Node pool max above 8 (needs the user to raise the cap; vCPU quota is 32) or larger nodes, so HPA-requested pods are not Pending.
- Pre-warm: raise the api HPA min / node pool min before an expected peak, since scale-up is slower than a fast ramp.
- Keep `EDGE_CACHE=on` (the default); the off switch is only for the experiment.
