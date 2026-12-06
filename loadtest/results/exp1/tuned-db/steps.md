Steady state per step (second half of each step) for exp1/tuned-db; video 0.0 GB, total 1.0055 GB received.

| users | step s | req/s | fail % | p50 ms | p95 ms | max replicas | nodes | node CPU % | origin req/s | origin seg/s |
|---|---|---|---|---|---|---|---|---|---|---|
| 300 | 60 | 43.8 | 5.93 | 20 | 20000 | api=7 frontend=1 live-stats=1 video-edge=2 | 4.0 | 22.5 | 0.0 | 0.0 |
| 600 | 90 | 104.3 | 6.94 | 24 | 30000 | api=8 frontend=1 live-stats=1 video-edge=2 | 8.0 | 47.2 | 0.0 | 0.0 |
| 1000 | 90 | 274.8 | 2.60 | 23 | 30000 | api=10 frontend=2 live-stats=2 video-edge=2 | 8.0 | 63.7 | 0.0 | 0.0 |
| 1500 | 90 | 254.0 | 5.83 | 26 | 30000 | api=10 frontend=2 live-stats=3 video-edge=2 | 8.0 | 57.5 | 0.0 | 0.0 |
| 2000 | 90 | 229.9 | 10.08 | 37 | 31000 | api=10 frontend=2 live-stats=3 video-edge=2 | 8.0 | 49.7 | 0.0 | 0.0 |
