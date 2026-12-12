# Load tests (Locust)

| File | What it does |
|---|---|
| `locustfile.py` | User types `Browser` (home, schedule, catalog, match pages, live stats), `Buyer` (log in with a seeded account, buy a ticket for a live broadcast, get the watch token, list tickets, switch account), `Viewer` (like the buyer, then plays the signed HLS like a player: playlist every 2 s + each new segment, live stats every 3 s, then moves to the next live broadcast). Step load shape + data-cap guard from env vars. |
| `seed.py` | Registers N accounts up front into the gitignored `.accounts-<local\|gcp>.csv`. |
| `run.py` | One command per experiment: collector + headless Locust (local, or on the Locust VM over IAP ssh with all its cores) + Cloud Monitoring + data ledger + charts. |
| `collect.py` | Every 15 s: HPA replicas/CPU, ready/pending pods, nodes, `kubectl top` (node CPU/memory %, pod CPU and memory per app), origin request rate (all / segments only, from the origin-vm nginx log). Locally: docker CPU + origin container log. |
| `plot.py` | `charts.png` + `steps.md` (steady-state table per step; single-step soak runs also get a 4-minute drift table) per run; `--compare` overlays runs (`--kind spike` for api replicas / pending pods / nodes). |
| `edge-cache.sh` | Turns the video-edge segment cache off/on via `k8s/video-edge.yaml` (`EDGE_CACHE`) + `scripts/deploy-gcp.sh`. |

Results go to `results/<experiment>/<run>/` (`run.json`, `locust_*.csv`, `locust_report.html`,
`metrics.csv`, `monitoring.csv`, `charts.png`, `steps.md`). Every GCP run appends a row to
`results/data-ledger.csv`; `run.py` refuses a run whose estimate does not fit under the 80 GB cap and
passes a hard stop (`LOADTEST_MAX_GB`) to Locust. Local runs go to the gitignored `results/local/`.

## Setup (laptop)

    python3 -m venv loadtest/.venv && loadtest/.venv/bin/pip install locust matplotlib pandas

`run.py`, `seed.py` and `collect.py` use only the standard library; `plot.py` uses the venv.

## Local check

    python3 loadtest/seed.py --host http://localhost:8080 --n 40
    scripts/start-now.sh                                  # make sure something is live
    python3 loadtest/run.py smoke                          # ~1.5 min, all three user types
    python3 loadtest/run.py verify-cache                   # MISS then HIT

## GCP

1. Locust VM (e2-standard-4, own external IP; Locust is installed by its startup script in `/opt/locust`):

       scripts/tf.sh apply -var enable_locust_vm=true
       gcloud compute ssh ninetyplus-locust-vm --zone europe-west1-b --tunnel-through-iap \
         --command 'until test -x /opt/locust/bin/locust; do sleep 10; done; /opt/locust/bin/locust --version'

   `run.py` copies `locustfile.py` and the accounts file to `~/lt/` on the VM for every run.
2. Accounts (once): `python3 loadtest/seed.py --host http://$(scripts/tf.sh output -raw ingress_ip) --n 1000`
3. Live broadcasts: the scheduler keeps one live; `scripts/start-now.sh gcp` adds two more (do it before
   video runs, clips only last 65-100 s).
4. Experiments (presets in `run.py`; override with `--steps 50:120,100:180 --mix browser=6,buyer=4,viewer=0 --spawn 10`):

       python3 loadtest/run.py exp1 --target gcp --run baseline --note "api hpa 2-6 @60%"
       python3 loadtest/run.py exp2 --target gcp --run baseline
       loadtest/edge-cache.sh off && python3 loadtest/run.py verify-cache --target gcp     # BYPASS
       python3 loadtest/run.py exp3 --target gcp --run cache-off
       loadtest/edge-cache.sh on  && python3 loadtest/run.py verify-cache --target gcp     # MISS, HIT
       python3 loadtest/run.py exp3 --target gcp --run cache-on
       loadtest/.venv/bin/python loadtest/plot.py --compare loadtest/results/exp3/cache-off \
         loadtest/results/exp3/cache-on --out loadtest/results/exp3/compare.png
       python3 loadtest/run.py ledger                    # data used vs the 80 GB cap

   Final-config experiments (presets, no tuning; exp4 mixed load, exp5 spike cold vs pre-warmed, exp6 soak):

       scripts/start-now.sh gcp                                        # live broadcasts for the viewers
       python3 loadtest/run.py exp4 --target gcp --run mixed           # 6:2:2 mix, 100 -> 1200 users
       python3 loadtest/run.py exp5 --target gcp --run spike-cold      # 50 -> 800 users in ~4 s, cold start
       kubectl -n ninetyplus patch hpa ninetyplus-api-hpa -p '{"spec":{"minReplicas":10}}'   # temporary pre-warm
       python3 loadtest/run.py exp5 --target gcp --run spike-prewarm
       TAG=$(kubectl -n ninetyplus get deploy api -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://') \
         NO_WAIT_LB=1 scripts/deploy-gcp.sh                            # back to the committed HPA (min 3)
       loadtest/.venv/bin/python loadtest/plot.py --compare --kind spike loadtest/results/exp5/spike-cold \
         loadtest/results/exp5/spike-prewarm --out loadtest/results/exp5/compare.png
       python3 loadtest/run.py exp6 --target gcp --run soak            # 300 users for 22 min

   `--dry-run` prints the plan and the video-data estimate. If Cloud Monitoring was late:
   `python3 loadtest/run.py monitoring loadtest/results/<exp>/<run>`.
5. Destroy the VM: `scripts/tf.sh apply -var enable_locust_vm=false`.

## Notes

- Config changes under test (HPA, requests/limits, node max) go into `k8s/*.yaml` / Terraform defaults and
  are deployed with `scripts/deploy-gcp.sh`; put the config in `--note` so it lands in `run.json`.
- The edge cache needs a video-edge image that knows `EDGE_CACHE` (added with this tooling): if the live
  image predates it, run `scripts/build-push.sh && scripts/deploy-gcp.sh` once before experiment 3.
  `edge-cache.sh` redeploys with the image tag that is live; commit `k8s/video-edge.yaml` after each
  switch and leave it `on`.
- Playlists are never cached at the edge (they change every 2 s), so `origin_rps` grows with viewers
  even with the cache on; `origin_seg_rps` (segments only) is the cache-miss measure. With the cache on
  it depends on edge pods x live broadcasts, not on viewers.
- Video costs ~1.2 Mbps per viewer (≈ 0.54 GB per viewer-hour). Viewers never sign up during a run;
  buyers re-login now and then (password hashing is part of the api load).
- Bodyless POSTs send an empty body (the Google LB answers 411 otherwise).
