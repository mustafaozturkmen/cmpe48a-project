Steady state per step (second half of each step) for exp1/tuned-1; video 0.0 GB, total 0.7684 GB received.

| users | step s | req/s | fail % | p50 ms | p95 ms | max replicas | nodes | node CPU % | origin req/s | origin seg/s |
|---|---|---|---|---|---|---|---|---|---|---|
| 300 | 60 | 38.5 | 7.48 | 16 | 20000 | api=7 frontend=1 live-stats=1 video-edge=2 | 6.0 | 26.9 | 0.0 | 0.0 |
| 600 | 90 | 116.1 | 3.93 | 20 | 30000 | api=10 frontend=1 live-stats=1 video-edge=2 | 8.0 | 58.8 | 0.0 | 0.0 |
| 1000 | 90 | 135.5 | 6.09 | 30 | 30000 | api=10 frontend=2 live-stats=1 video-edge=2 | 8.0 | 46.3 | 0.0 | 0.0 |
| 1500 | 90 | 162.5 | 11.75 | 27 | 30000 | api=10 frontend=2 live-stats=1 video-edge=2 | 8.0 | 36.7 | 0.0 | 0.0 |
| 2000 | 90 | 130.0 | 24.37 | 250 | 60000 | api=10 frontend=2 live-stats=1 video-edge=2 | 8.0 | 37.1 | 0.0 | 0.0 |
