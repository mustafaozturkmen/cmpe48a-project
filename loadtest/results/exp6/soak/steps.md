Steady state per step (second half of each step) for exp6/soak; video 0.0 GB, total 3.0025 GB received.

| users | step s | req/s | fail % | p50 ms | p95 ms | max replicas | nodes | node CPU % | origin req/s | origin seg/s |
|---|---|---|---|---|---|---|---|---|---|---|
| 300 | 1320 | 157.8 | 0.00 | 17 | 66 | api=10 frontend=1 live-stats=1 video-edge=2 | 8.0 | 42.4 | 0.0 | 0.0 |

## Drift over time (4-minute windows, 300 users)

| minutes | req/s | fail % | p50 ms | p95 ms | api pods | nodes | node CPU % | node mem % | api CPU m (all pods) | api MiB/pod | live-stats MiB/pod | db CPU % | db mem MB | origin mem MB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2-6 | 158.1 | 0.01 | 17 | 67 | 10 | 8 | 43 | 52 | 2080 | 75 | 67 | 41 | 1573 | 872 |
| 6-10 | 158.7 | 0.00 | 17 | 68 | 10 | 8 | 43 | 52 | 2081 | 76 | 67 | 41 | 1583 | 866 |
| 10-14 | 157.9 | 0.00 | 16 | 64 | 10 | 8 | 42 | 52 | 2053 | 76 | 68 | 41 | 1590 | 859 |
| 14-18 | 157.9 | 0.00 | 17 | 66 | 10 | 8 | 43 | 52 | 2075 | 76 | 68 | 40 | 1592 | 859 |
| 18-22 | 157.6 | 0.00 | 17 | 68 | 10 | 8 | 43 | 52 | 2066 | 76 | 68 | 40 | 1594 | 852 |
