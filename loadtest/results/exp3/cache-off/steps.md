Steady state per step (second half of each step) for exp3/cache-off; video 10.7343 GB, total 10.916 GB received.

| users | step s | req/s | fail % | p50 ms | p95 ms | max replicas | nodes | node CPU % | origin req/s | origin seg/s |
|---|---|---|---|---|---|---|---|---|---|---|
| 100 | 60 | 136.3 | 0.00 | 7 | 19 | api=3 frontend=1 live-stats=1 video-edge=2 | 8.0 | 16.1 | 106.9 | 56.8 |
| 300 | 90 | 390.2 | 0.00 | 6 | 39 | api=7 frontend=1 live-stats=3 video-edge=4 | 8.0 | 32.5 | 291.7 | 148.2 |
| 500 | 120 | 616.0 | 0.07 | 8 | 695 | api=8 frontend=1 live-stats=4 video-edge=8 | 8.0 | 56.3 | 433.0 | 214.9 |
