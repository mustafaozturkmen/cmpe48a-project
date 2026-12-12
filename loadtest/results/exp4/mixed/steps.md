Steady state per step (second half of each step) for exp4/mixed; video 7.3304 GB, total 9.0174 GB received.

| users | step s | req/s | fail % | p50 ms | p95 ms | max replicas | nodes | node CPU % | origin req/s | origin seg/s |
|---|---|---|---|---|---|---|---|---|---|---|
| 100 | 90 | 73.6 | 0.00 | 11 | 53 | api=5 frontend=1 live-stats=1 video-edge=2 | 8.0 | 24.2 | 5.5 | 2.8 |
| 300 | 100 | 210.9 | 0.00 | 9 | 51 | api=10 frontend=1 live-stats=2 video-edge=2 | 8.0 | 39.2 | 1.9 | 1.0 |
| 600 | 100 | 420.4 | 0.00 | 10 | 84 | api=10 frontend=2 live-stats=4 video-edge=2 | 8.0 | 65.2 | 2.0 | 1.0 |
| 900 | 100 | 628.4 | 0.01 | 10 | 200 | api=10 frontend=2 live-stats=4 video-edge=2 | 8.0 | 91.7 | 2.0 | 1.0 |
| 1200 | 100 | 649.1 | 0.78 | 10 | 1500 | api=10 frontend=2 live-stats=4 video-edge=2 | 8.0 | 78.5 | 2.4 | 1.1 |
