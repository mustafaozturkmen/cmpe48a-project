Steady state per step (second half of each step) for exp3/cache-on; video 11.9023 GB, total 12.0901 GB received.

| users | step s | req/s | fail % | p50 ms | p95 ms | max replicas | nodes | node CPU % | origin req/s | origin seg/s |
|---|---|---|---|---|---|---|---|---|---|---|
| 100 | 60 | 128.3 | 0.00 | 6 | 22 | api=4 frontend=1 live-stats=2 video-edge=2 | 8.0 | 17.2 | 6.3 | 3.3 |
| 300 | 90 | 395.9 | 0.00 | 5 | 10 | api=6 frontend=1 live-stats=4 video-edge=2 | 8.0 | 28.1 | 2.2 | 1.1 |
| 500 | 120 | 549.3 | 0.49 | 5 | 11 | api=8 frontend=1 live-stats=4 video-edge=3 | 8.0 | 32.3 | 2.7 | 1.3 |
