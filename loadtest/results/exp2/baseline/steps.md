Steady state per step (second half of each step) for exp2/baseline; video 14.1502 GB, total 14.4748 GB received.

| users | step s | req/s | fail % | p50 ms | p95 ms | max replicas | nodes | node CPU % | origin req/s | origin seg/s |
|---|---|---|---|---|---|---|---|---|---|---|
| 50 | 90 | 65.3 | 0.00 | 6 | 15 | api=3 frontend=1 live-stats=1 video-edge=2 | 8.0 | 13.9 | 25.2 | 2.3 |
| 100 | 120 | 119.3 | 0.00 | 5 | 9 | api=3 frontend=1 live-stats=1 video-edge=2 | 8.0 | 14.5 | 44.6 | 1.0 |
| 200 | 120 | 248.7 | 0.00 | 6 | 32 | api=5 frontend=1 live-stats=3 video-edge=2 | 8.0 | 21.7 | 90.3 | 1.0 |
| 300 | 120 | 357.3 | 0.00 | 6 | 11 | api=9 frontend=1 live-stats=3 video-edge=4 | 8.0 | 24.0 | 138.2 | 1.8 |
| 400 | 120 | 477.3 | 0.04 | 6 | 16 | api=9 frontend=1 live-stats=4 video-edge=4 | 8.0 | 28.2 | 172.6 | 2.1 |
