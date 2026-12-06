# Experiment 2: video scaling (viewer-heavy load)

## Setup
- Mix 1 browser : 9 viewer. Viewers log in with a seeded account, buy a ticket, get the watch token, then play the signed HLS like a player (playlist every 2 s, each new ~200-600 KB segment, live stats every 3 s) and hop to the next live broadcast when a 65-100 s clip ends (hopping means ticket + token API calls, so api/db load grows with viewers). 2-3 broadcasts kept live with `scripts/start-now.sh gcp`.
- Load generator: `ninetyplus-locust-vm` (e2-standard-4, 4 workers). Its CPU was 20-38% user (peak ~45%) and never saturated, so the generator was not the limit.
- Cluster: 8 e2-medium nodes (cap), api HPA 3-10 @50%, `EDGE_CACHE=on`. Origin and db VMs untouched.

## Configs
| Config | video-edge HPA | requests / limits | playlists |
|---|---|---|---|
| before (baseline, stress-base) | 2-6 @ 60% | 50m/32Mi, 250m/128Mi | never cached (every playlist hits the origin) |
| after (tuned, stress-tuned) | 2-8 @ 70% | 100m/48Mi, 500m/128Mi | 1 s micro-cache at the edge (segment names are still signed per viewer on output) |

## Results (steady state = second half of each step; full tables in `<run>/steps.md`)
| Run | users | req/s | fail % | p95 ms | edge replicas | origin req/s | origin seg/s |
|---|---|---|---|---|---|---|---|
| baseline | 50 | 65 | 0.00 | 15 | 2 | 25 | 2.3 |
| baseline | 100 | 119 | 0.00 | 9 | 2 | 45 | 1.0 |
| baseline | 200 | 249 | 0.00 | 32 | 2 | 90 | 1.0 |
| baseline | 300 | 357 | 0.00 | 11 | 4 | 138 | 1.8 |
| baseline | 400 | 477 | 0.04 | 16 | 4 | 173 | 2.1 |
| stress-base | 400 | 434 | 0.00 | 290 | 2 | 151 | 3.0 |
| stress-base | 600 | 762 | 0.00 | 38 | 6 | 255 | 3.0 |
| stress-base | 800 | 503 | 2.04 | 29 | 6 | 194 | 3.2 |
| stress-tuned | 400 | 427 | 0.00 | 130 | 2 | 9.7 | 4.8 |
| stress-tuned | 600 | 765 | 0.00 | 52 | 3 | 3.7 | 1.7 |
| stress-tuned | 800 | 383 | 3.11 | 150 | 3 | 3.1 | 1.4 |

Per request type (whole run): playlist avg 43 ms -> 13 ms, segment avg 41 ms -> 16 ms, 0 failures on playlist/segment/stats in both stress runs.

Charts: `baseline/charts.png`, `stress-base/charts.png`, `stress-tuned/charts.png`, overlay `compare.png`.

## What the runs show
- Scaling with viewers: request rate grows linearly with viewers (about 1.2 req/s per viewer) and the edge HPA follows (2 -> 4 -> 6 pods); latency stays at p50 5-7 ms through 600 viewers (~100 MB/s of video) with no video errors.
- Edge keeps origin segment traffic flat: `origin_seg_rps` stays 1-5 req/s from 50 to 800 viewers. Total origin req/s was not flat before the tuning (25 -> 255 req/s) because it was all playlists; the 1 s playlist micro-cache removed that (3-10 req/s at 400-800 viewers).
- Bottleneck: not the video tier. Playlist/segment/stats requests never failed. At 800 viewers the 2-3% failures and the throughput drop (765 -> 383-500 req/s) are on the login/purchase/token/schedule API calls: the api is at its 10 pods, 3 pods stay Pending because the node pool is at its 8-node cap, and the shared db VM (e2-small) reaches ~50% CPU in the 1 min window while viewers hop broadcasts. Video-edge pods only used 140-230m of CPU (stress-base hit its 250m limit at 6 pods, which is why the old config needed 6 pods; the tuned one needs 3).
- Tuning effect: same capacity at 600 viewers with half the edge pods, origin playlist load -98%, lower video latency. It did not move the 800-viewer ceiling, which is the api/db/node cap (outside this experiment's caps).
- Not hit: edge network/CPU limits, origin CPU (15-30%), Locust VM.

## Final config (deployed and committed)
video-edge HPA 2-8 @70%, 100m/48Mi requests, 500m/128Mi limits, playlist 1 s micro-cache, `EDGE_CACHE=on` (verified: playlist EXPIRED/HIT, segment MISS then HIT per pod; playback works under load with 0 video errors). Images rebuilt from the tuning commit. Node pool max 8, api HPA 3-10 @50% as left by experiment 1.

## Data used
baseline 14.5 GB, stress-base 11.5 GB, stress-tuned 10.0 GB. Ledger total after this experiment: 38.4 GB of 80 GB (41.6 GB left for experiment 3).
