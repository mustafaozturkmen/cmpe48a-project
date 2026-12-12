# 90+ — Pay-per-view live football on Google Cloud

**CMPE 48A Cloud Computing · Term Project Final Report**
Mustafa Öztürkmen · 2021400279 · 12 December 2026

| | |
|---|---|
| Demo video (≤ 2 min) | **VIDEO_LINK** |
| GitHub repository | <https://github.com/mustafaozturkmen/cmpe48a-project> |
| Load-test data | [`loadtest/results/`](https://github.com/mustafaozturkmen/cmpe48a-project/tree/main/loadtest/results) (raw CSVs, Locust HTML reports, charts) |
| Presentation slides | [`docs/90plus-presentation.pdf`](https://github.com/mustafaozturkmen/cmpe48a-project/blob/main/docs/90plus-presentation.pdf) (also submitted with this report) |

## 1. Overview

90+ is a pay-per-view platform for live football. A viewer buys a ticket for one broadcast (joining late is cheaper) and then watches it live: an HLS video stream plus live match statistics that follow the match minute. Everyone watching a broadcast sees the same moment, so the traffic looks like real live traffic: many viewers ask for the same few video segments at the same time. For this project the matches are mock. Recorded clips are streamed as if they were live, and the match events are generated.

The system uses all three compute models the project asks for, and each one does a job it suits:

- **Kubernetes (GKE)** runs the stateless, bursty web tier (frontend, api, live-stats, video-edge). Each part has its own Horizontal Pod Autoscaler (HPA), and the node pool autoscales.
- **Virtual machines** run the two stateful or steady parts: PostgreSQL (`db-vm`) and the live video origin (`origin-vm`, ffmpeg + nginx). A **Locust VM** exists only during load tests.
- **Cloud Functions** run the event-driven glue: the broadcast scheduler (every 5 minutes), match registration when a new match is uploaded, and the budget guard.

The whole infrastructure is Terraform (13 files, 57 resources). The application is deployed with one script, and the same stack also runs locally with Docker Compose.

## 2. Cloud architecture

![Architecture](img/fig-architecture.png)
*Figure 1. Architecture as deployed (region europe-west1, zone europe-west1-b). Solid arrows show requests, and the dashed Locust VM exists only during tests.*

### 2.1 Components

| Component | Runs on | Role |
|---|---|---|
| HTTP(S) Load Balancer | GKE Ingress (global external ALB, one static IP) | The only public entry point. It routes by path: `/` → frontend, `/api` → api, `/stats` → live-stats, `/live` → video-edge. Container-native NEGs send traffic straight to the pods, and every backend is health-checked. |
| frontend | GKE Deployment, HPA 1–3 @ 60% CPU | React single-page app served by nginx: schedule, match pages, checkout, and the player (hls.js). |
| api | GKE Deployment, HPA 3–10 @ 50% CPU | FastAPI: accounts (JWT, bcrypt), match catalog, broadcast schedule, ticket purchase, and **signed, expiring watch URLs**. Internal endpoints for the functions need a shared-secret header. |
| live-stats | GKE Deployment, HPA 1–4 @ 60% CPU | Live score and match events up to the current broadcast minute. |
| video-edge | GKE Deployment, HPA 2–8 @ 70% CPU | nginx. It checks the signed URL locally (`secure_link`: 403 if missing, 410 if expired), **caches** HLS segments (60 s) and playlists (1 s micro-cache), and goes to the origin only on a cache miss. |
| db-vm | Compute Engine e2-medium, private IP only | PostgreSQL: users, matches, broadcasts, tickets. |
| origin-vm | Compute Engine e2-small, private IP only | Pulls match videos from the media bucket, and `ffmpeg -re` turns each scheduled broadcast into a live HLS stream (2 s segments) served by nginx on :8082. |
| locust-vm | Compute Engine e2-standard-4, only during tests | Load generator (4 Locust worker processes). Created and destroyed with a Terraform variable. |
| fn broadcast-scheduler | Cloud Function (HTTP), called every 5 min by Cloud Scheduler | Keeps the broadcast schedule filled (plans new broadcasts and POSTs them to the api), and restarts origin-vm if it is stopped. |
| fn on-match-upload | Cloud Function (Eventarc, GCS object finalized) | When a match's `meta.json` lands in the media bucket, it registers the match through the api. |
| fn budget-guard | Cloud Function (Pub/Sub from Cloud Billing budgets) | When only $10 of credit is left, it stops every VM labelled `stop-on-budget` and scales the GKE node pool to 0. It deletes nothing. |
| Media bucket, Artifact Registry, Cloud Monitoring | Google-managed | Match videos/events, container images, metrics used in the load tests. |

### 2.2 How the components interact

1. **Browse and buy.** The browser goes to the LB, which sends it to the frontend; the frontend's API calls go to `/api`. The api reads and writes PostgreSQL on db-vm. A purchase creates a ticket.
2. **Start watching.** The player asks the api for a watch URL. The api checks the ticket *once* and returns a URL signed with an md5 hash and an expiry time. From then on the api is out of the video path.
3. **Watch.** Every ~2 s the player fetches the playlist and the newest segment from `/live/...`. video-edge verifies the signature without calling anyone and serves the request from its cache. Only the first request for each segment per pod, and at most one playlist request per second, reaches origin-vm. Live stats are polled from live-stats every few seconds.
4. **Broadcast lifecycle.** Cloud Scheduler calls broadcast-scheduler every 5 minutes. The function asks the api which broadcasts are planned and posts new ones. origin-vm polls the api for broadcasts that should be live and starts ffmpeg for each one.
5. **New match.** `scripts/upload-matches-gcp.sh` uploads video, events and `meta.json` (last). The upload event triggers on-match-upload, which registers the match through the api.
6. **Cost protection.** Cloud Billing budgets publish to Pub/Sub. The budget-guard function acts on the credit-guard budget.

### 2.3 Networking and security

- One custom VPC (10.10.0.0/20) and one zone, so there is no inter-zone traffic cost. GKE nodes are private, and the VMs have only private IPs.
- **Cloud NAT** gives outbound-only internet access (package installs). Private Google Access lets the VMs reach Cloud Storage and Artifact Registry.
- Firewall: deny all ingress by default, then allow the Google LB health-check ranges to the nodes, the GKE pod range to db-vm `:5432` and to origin-vm `:8082`, and the IAP range to `:22` (SSH only through an IAP tunnel).
- Secrets (DB password, JWT, watch-token and internal secrets) are generated by Terraform. `deploy-gcp.sh` writes them into a Kubernetes Secret, and they are never committed. Project IDs live only in gitignored `terraform.tfvars` / `backend.hcl`.

### 2.4 Design decisions (what I gained and what it cost)

| Decision | Gain | Cost (accepted knowingly) |
|---|---|---|
| Zonal GKE cluster | Free GKE management tier, no cross-zone traffic cost | One zone down means the site is down |
| DB and origin on VMs, not in the cluster | Stateful data and steady ffmpeg CPU stay away from web autoscaling; gives the VMs a real role | Two single points of failure (no replica) |
| Edge cache in front of one origin | Origin load 215 → 1.3 req/s at 500 viewers (Exp. 3); one small VM serves everyone | Playlists can be up to 1 s old, so viewers are ≤ 1 s further behind live |
| Private by default | Only the LB is reachable from the internet | Cloud NAT is needed for packages; server access only through IAP |
| No Serverless VPC connector | Functions call the api through the LB with a shared secret, saving ~$10–15/month | That call is plain HTTP (no TLS on the LB yet). The fix is HTTPS on the LB, which would also encrypt logins |
| Budget guard outside the cluster | Works even if the cluster is broken; only stops, never deletes | Reacts only on billing updates (data lags hours), hence the $10 margin |

## 3. Deployment process

Every command below is in the repository; the README has the full version with prerequisites.

1. **Project and tools.** Create a GCP project with billing, enable the APIs listed in the README, and install gcloud, Terraform, Docker, kubectl and the gke-gcloud-auth-plugin.
2. **Terraform state bucket (once).** `scripts/bootstrap-tfstate.sh` creates `gs://ninetyplus-tfstate-<project-number>`. It sits outside Terraform because Terraform cannot keep its state in a bucket it creates itself.
3. **Variables.** Copy `infra/terraform/terraform.tfvars.example` to `terraform.tfvars` (project id, billing account, alert e-mail). It is gitignored.
4. **Infrastructure.** `scripts/tf.sh init && scripts/tf.sh apply`. `tf.sh` runs Terraform with a short-lived token from the gcloud login. This creates the VPC, subnet, NAT and firewall; the GKE cluster and node pool; db-vm and origin-vm (each set up by a startup script); the media and function-source buckets; Artifact Registry; the three functions with their triggers and Cloud Scheduler job; service accounts with least-privilege IAM; the two budgets with Pub/Sub; and the generated secrets. Every resource has an explicit `ninetyplus-*` name.
5. **Images.** `scripts/build-push.sh` builds the four service images and pushes them to Artifact Registry, tagged with the git SHA.
6. **Application.** `scripts/deploy-gcp.sh` gets cluster credentials, writes the Kubernetes Secret from the Terraform outputs, applies the manifests in `k8s/` (Deployments, Services, HPAs, BackendConfigs, Ingress) through a kustomize overlay that points at the registry, waits for the rollouts, and then waits for the load balancer to report healthy.
7. **Content.** `scripts/upload-matches-gcp.sh` uploads the matches. on-match-upload registers them, and the scheduler starts filling the schedule within 5 minutes. `scripts/start-now.sh gcp` creates two live broadcasts right away.
8. **Use it.** Open `http://<ingress_ip>` (`scripts/tf.sh output -raw ingress_ip`).
9. **Load tests.** `scripts/tf.sh apply -var enable_locust_vm=true` creates the Locust VM, `loadtest/seed.py` registers the test accounts, and `loadtest/run.py <experiment> --target gcp` runs an experiment (Section 4).
10. **Teardown.** `scripts/tf.sh apply -var enable_locust_vm=false` removes the Locust VM after the tests. `scripts/tf.sh destroy` removes everything between work sessions.

A config change follows the same path. For example, the db-vm upgrade after Experiment 1 was one line in `variables.tf` (`e2-small` → `e2-medium`) and one `apply` (~1.5 min).

## 4. Performance evaluation with Locust

### 4.1 Experiment design

**Load generator.** Locust runs on its own VM (e2-standard-4, 4 worker processes) in the same region. It goes through the **public load balancer**, the same path as real users. Its CPU stayed below ~45%, so the generator was never the limit. 1,000 accounts were registered before the tests, so there is no sign-up load during a run.

**Simulated users** (`loadtest/locustfile.py`):

| User type | Behaviour | Wait between tasks |
|---|---|---|
| Browser (anonymous) | Home, schedule, catalog, match pages, sometimes live stats | 2–5 s |
| Buyer | Logs in with a seeded account (bcrypt), buys a ticket for a live broadcast, gets the watch URL, lists tickets | 3–8 s |
| Viewer | Like a buyer, then plays the signed HLS like a real player: playlist every 2 s plus each new segment, live stats every 3 s. When the 65–100 s clip ends, it moves on to the next live broadcast (new ticket and token) | player timing |

**Load shape.** Step loads (for example 300 → 600 → 1000 → 1500 → 2000 users, 60–90 s per step) let each step reach a steady state. The tables use the second half of each step. Exp. 5 uses a sudden spike, and Exp. 6 one long constant level.

**Variables.**
- *Independent* (what I changed): number of concurrent users, user mix (browser : buyer : viewer), spawn rate (how fast users arrive), and the configuration under test (HPA limits, CPU requests/limits, db-vm size, edge cache on/off).
- *Dependent* (what I measured): throughput (req/s), latency (p50/p95), failure rate (%), HPA replicas, pending pods and node count, pod CPU/memory, db-vm and origin-vm CPU, origin request rate and egress.

**Metrics collection.** Locust writes per-request CSVs and an HTML report. `loadtest/collect.py` records HPA replicas and CPU, pods, nodes, `kubectl top` (CPU/memory) and the origin request rate (from the origin's nginx log) every 15 s. Cloud Monitoring gives VM CPU and egress. `loadtest/plot.py` makes the charts and per-step tables.

**Safety caps.** Video egress is the main cost, so every run was logged in a data ledger with an 80 GB total cap (`run.py` refuses a run whose estimate does not fit), and the node pool was capped at 8 nodes.

### 4.2 Experiment 1: API scaling (where does the api saturate?)

**Initial settings.** Mix 6 browser : 4 buyer (no video). Steps 300 → 2000 users. api HPA 2–8 @ 60% CPU, 150m/500m CPU request/limit (the guaranteed / maximum CPU of a pod), node pool max 4, db-vm e2-small.

**Result (baseline).** Throughput rose to ~155 req/s at 600 users and then stayed flat while users kept rising. At 2000 users it fell to 75 req/s with 40% failures (502/500 and 30 s timeouts). The api was at its 8-pod maximum.

**Decision 1 and why.** I first suspected the api tier was too small. I raised the api HPA to 3–10 @ 50% (scale earlier and further), doubled the CPU request/limit to 300m/1000m (fewer CPU-throttled pods), loosened the liveness probe (3 s → 8 s timeout, so busy pods are not killed and restarted) and raised the node pool max to 8 (room for the extra pods).

**Result (tuned-1).** It got only a little better: ~160 req/s ceiling, and 130 req/s with 24% failures at 2000 users. **Cloud Monitoring showed the real limit: db-vm CPU at 90–97%.** All api pods share one small database, so more pods only queue on it.

**Decision 2 and why.** I made db-vm an e2-medium (twice the CPU), a one-line Terraform change.

**Result (tuned-db).** The ceiling rose to **~275 req/s**, db CPU stayed **≤ 62%**, and failures at 2000 users fell from 24% to **10%**. The limit is now the api tier itself (10 pods and the 8-node cap).

| users | req/s tuned-1 (db e2-small) | req/s tuned-db (db e2-medium) | fail % tuned-1 | fail % tuned-db |
|---|---|---|---|---|
| 300 | 38.5 | 43.8 | 7.5 | 5.9 |
| 600 | 116.1 | 104.3 | 3.9 | 6.9 |
| 1000 | 135.5 | 274.8 | 6.1 | 2.6 |
| 1500 | 162.5 | 254.0 | 11.8 | 5.8 |
| 2000 | 130.0 | 229.9 | 24.4 | 10.1 |

![Experiment 1](img/fig-exp1.png)
*Figure 2. Experiment 1: the same api config with db-vm e2-small (blue) vs e2-medium (red). Locust throughput and failures, GKE nodes and api pods (kubectl, 15 s), db-vm CPU (Cloud Monitoring).*

**Meaning.** The first bottleneck in a "scale the stateless tier" design is the shared stateful part. Autoscaling pods does not help once the database is saturated, and you have to measure the database to see this. The early failures in the 300-user step come from autoscaler lag: users arrive faster than new pods and nodes start (~1–2 min). Exp. 5 looks at this directly.

### 4.3 Experiment 2: Video scaling (does the video path scale, and does the edge protect the origin?)

**Initial settings.** Mix 1 browser : 9 viewer, 2–3 live broadcasts. video-edge HPA 2–6 @ 60%, 50m/250m CPU, playlists never cached (every playlist request went to the origin).

**Result (baseline, 50 → 400 viewers).** Request rate grows linearly, about **1.2 req/s per viewer**. Latency stayed at p50 5–7 ms and there were 0 video errors. Origin *segment* requests stayed flat at 1–5 req/s, but total origin requests grew from 25 to 255 req/s, because every playlist went through.

**Decision and why.** I added a **1 s playlist micro-cache** at the edge: a playlist changes only every 2 s, so all viewers of a pod can share one copy per second. I also gave the edge pods more CPU (100m/500m), because they were hitting the 250m limit. I let the HPA target 70% (2–8 pods), because nginx uses little CPU per request.

**Result (stress-base vs stress-tuned, 400 → 800 viewers).** At 600 viewers the capacity was the same (≈ 765 req/s, 0% failures) **with half the edge pods (3 instead of 6)**. Origin playlist load fell 98% (255 → 3.7 req/s), and average playlist/segment latency fell from 43/41 ms to 13/16 ms. **Video requests never failed in any run** (one failure in about 250,000 video requests in total). At 800 viewers 2–3% of requests failed, but **only api calls** (login/purchase/token, made when viewers move to the next broadcast). That is the same api/db limit as in Exp. 1, plus 3 api pods left Pending at the 8-node cap.

![Experiment 2](img/fig-exp2.png)
*Figure 3. Experiment 2: video scaling before (blue) and after (red) tuning, 400 → 600 → 800 users (1 browser : 9 viewers). After tuning the edge needs 3 pods instead of 6, and origin requests drop to ~4 req/s. Failures at 800 users are api calls only.*

**Meaning.** The video path scales almost for free, because each viewer costs the edge very little CPU and the origin load does not depend on the number of viewers. The capacity limit for viewers is the transactional api path.

### 4.4 Experiment 3: Edge cache off vs on (what does the cache save the origin?)

**Settings.** Viewers only, 100 → 300 → 500. Two identical runs; the only difference is `EDGE_CACHE=off/on` (one environment variable in `k8s/video-edge.yaml`).

**Result.**

| at 500 viewers | Cache off | Cache on |
|---|---|---|
| Origin segment requests | ~215 req/s, rising with every step | **~1.3 req/s, flat** |
| Origin VM CPU | 77% and rising | ~15% |
| Origin egress | ~59 MB/s | < 1 MB/s |
| Segment p95 latency | up to ~3.7 s | tens of ms |
| video-edge pods | 8 (HPA max) | 3 |

![Experiment 3](img/fig-exp3.png)
*Figure 4. Experiment 3: the same 100 → 300 → 500 viewers with the edge cache off (blue) and on (red).*

**Meaning and decision.** Without the cache, the single origin VM would saturate at roughly 600–700 viewers, and scaling it would mean more VMs plus a way to split streams between them. With the cache, the origin's work depends on *edge pods × live broadcasts*, not on viewers. The cache stays on (the default). The off switch exists only for this experiment.

### 4.5 Experiment 4: Mixed workload on the final configuration

**Question.** Experiments 1–3 each stress one path and were used to tune the system. How much does the system *as delivered* handle when all three user types arrive together, and which part gives up first?

**Settings.** Realistic mix **6 browser : 2 buyer : 2 viewer**, with 2–4 live broadcasts. Steps of 100 → 300 → 600 → 900 → 1200 users (90–100 s each, spawn 20 users/s). Final config, no tuning. The run used 7.3 GB of video data.

**Result (second half of each step).**

| users | req/s | fail % | p50 ms | p95 ms | api pods wanted / ready | GKE node CPU % | db-vm CPU % |
|---|---|---|---|---|---|---|---|
| 100 | 73.6 | 0.00 | 11 | 53 | 5 / 5 | 24 | 9–21 |
| 300 | 210.9 | 0.00 | 9 | 51 | 10 / 7 | 39 | 30 |
| 600 | 420.4 | 0.00 | 10 | 84 | 10 / 7 | 65 | 47–72 |
| 900 | 628.4 | 0.01 | 10 | 200 | 10 / 7 | 92 | 87–92 |
| 1200 | 649.1 | 0.78 | 10 | 1500 | 10 / 4–6 | 79–90 | (no sample) |

The whole run made 184,962 requests with 439 failures (0.24%). **Video had 56,631 playlist/segment requests with only 2 failures** (p95 9–14 ms), and live stats had 0 failures. Every other failure was an api call that uses the database: purchase, watch token, schedule, matches and login.

![Experiment 4](img/fig-exp4.png)
*Figure 5. Experiment 4: mixed workload on the final configuration (dashed: api pods Pending at the 8-node cap).*

**Meaning.**
- **Healthy capacity of the delivered system: about 900 concurrent mixed users, ~630 req/s, under 0.1% errors, p95 ≤ 200 ms.** Up to that point throughput grows linearly with users, at about 0.7 req/s per user.
- **At 1200 users it saturates.** Throughput stops growing at ~650 req/s, failures appear, and p95 rises to 1.5 s with 30 s timeout bursts.
- **Two limits arrive together.** db-vm CPU reaches ~90% already at 900 users, because one PostgreSQL sits behind every api call. The 8 GKE nodes reach ~90% CPU at the same time. The api HPA wants 10 pods from 300 users on, but only 7 fit on 8 nodes, and under overload the ready count falls further (the effect from Exp. 5).
- **The video path is not the limit.** The origin stayed at ~1 segment request/s and ~15% CPU as viewers grew, which confirms Experiments 2–3 under a mixed load.

**Decision.** No change (this was a measurement). To go beyond ~900 users, the next levers in order are: take read load off PostgreSQL (a short-TTL cache for `/api/schedule` and `/api/matches`, which make up over 80% of api calls), add node room (a node cap above 8 or bigger nodes), and use a bigger or replicated database.

### 4.6 Experiment 5: Spike test (how fast does autoscaling react?)

**Question.** Experiments 1–2 ramp up in steps, so the autoscaler always gets some warning. Real football traffic gives none, because everyone arrives at kick-off. What happens when the load jumps 16× within seconds, and does **pre-warming** help (keeping extra pods running before a known peak)?

**Settings.** Mix 6 browser : 4 buyer. 50 users for 2 min, then **800 users at 200 users/s** (the jump takes ~4 s), held for 5 min. Final config. The independent variable is the number of api pods running *before* the spike. **Cold** is the normal HPA minimum of 3. **Pre-warmed** temporarily raises the HPA minimum to 10 and sets it back to 3 afterwards. In both runs the node pool was already at its 8-node cap, so only the pods were cold.

**Result.**

| | Cold (min 3 pods) | Pre-warmed (min 10 pods) |
|---|---|---|
| api pods *ready* before the spike | 3 | 7 (3 stay Pending: no room on 8 nodes) |
| First 60 s after the jump | 59 req/s, 6.9% failed, p95 up to 31 s | 99 req/s, 5.9% failed, p95 up to 30 s |
| 180–300 s after the jump | 291 req/s, 0.9% failed, 30 s p95 spikes | **347 req/s, 0.2% failed, p95 1.5 s** |
| Whole run | 67,763 requests, 2.06% failed, p95 8.7 s | 75,180 requests, 1.44% failed, p95 2.0 s |
| Time until stable (~380 req/s, no failures) | ~4 min | ~3 min |

![Experiment 5](img/fig-exp5.png)
*Figure 6. Experiment 5: spike from 50 to 800 users at minute 2, cold (blue) vs pre-warmed (red).*

**Meaning.**
1. **The HPA reacts quickly.** In the cold run it went 3 → 7 → 10 pods within ~1.3 min of the jump.
2. **Not all of the new pods can run.** At the 8-node cap only 6–7 api pods fit. The other 3 stay *Pending*: they are created, but no node has room for their CPU request. So "max 10" is really "max ~7".
3. **Overload makes it worse for a while.** Right after the jump the number of *ready* api pods dropped (cold 3 → 1, pre-warmed 7 → 5). Pods that are 100% busy answer their readiness probe too slowly, the load balancer takes them out, and the remaining pods get even more traffic. That is why throughput comes in waves for the first 3–4 minutes instead of rising smoothly. db-vm CPU climbed to 70–85% at the same time.
4. **Pre-warming helps, but it does not remove the first-minute burst.** With 7 pods ready from the start, the system settled ~1 min earlier, served 11% more requests, and the whole-run p95 fell from 8.7 s to 2.0 s. The first 60 s still had ~6% failures, because a 16× jump in 4 s is more than one database and a handful of pods can absorb instantly.

**Decision.** The deployed config stays the same (HPA minimum 3, because it is cheaper when idle). The operating rule for a known kick-off is to raise the api HPA minimum and the node pool minimum a few minutes before and lower them afterwards. Removing the first-minute burst would need more node room, a more tolerant readiness probe, and caching of the read-heavy `/api/schedule`.

### 4.7 Experiment 6: Soak test (is the system stable over time?)

**Question.** Short step tests cannot show slow problems, such as a memory leak in the api, a database that keeps growing its memory, or latency that creeps up over time. Does the final system stay flat under a constant, healthy load?

**Settings.** Mix 6 browser : 4 buyer. **300 users held for 22 min** (a level that Experiment 1 handled without errors), on the final config. Here the independent variable is time. The dependent variables are throughput, errors, latency, and the memory and CPU of pods, nodes and both VMs.

**Result.** The whole run made **201,129 requests with 5 failures (0.002%)**, at a steady 158 req/s with p50 17 ms and p95 66 ms.

| minutes | req/s | fail % | p95 ms | api MiB/pod | live-stats MiB/pod | node mem % | db CPU % | db mem MB | origin mem MB |
|---|---|---|---|---|---|---|---|---|---|
| 2–6 | 158.1 | 0.01 | 67 | 75 | 67 | 52 | 41 | 1573 | 872 |
| 10–14 | 157.9 | 0.00 | 64 | 76 | 68 | 52 | 41 | 1590 | 859 |
| 18–22 | 157.6 | 0.00 | 68 | 76 | 68 | 52 | 40 | 1594 | 852 |

![Experiment 6](img/fig-exp6.png)
*Figure 7. Experiment 6: 22 minutes at 300 users. Every series stays flat after the first minute.*

**Meaning.** There is no drift and no leak. Latency and errors in the last 4 minutes match the first 4 minutes. api and live-stats pods stay at the same memory for 20 minutes. db-vm memory grew by only 21 MB, as PostgreSQL filled its page cache, and the database sits at a comfortable 40% CPU. The only bump is the first minute: the api had just been scaled down after Experiment 5 and climbed back from 3 to 10 pods (the autoscaler lag again). There is one side finding. Even at 300 users the api HPA asks for all 10 pods, and 3 of them stay Pending at the 8-node cap. The system is stable, but it has little headroom. **Decision:** no change; the final config is stable under sustained load.

### 4.8 Summary of results

| Exp | Question | Key result | Change it led to |
|---|---|---|---|
| 1 API scaling | Where does the api saturate? | Flat at ~160 req/s; db-vm at 90–97% CPU | db-vm e2-small → e2-medium: ~275 req/s, failures at 2000 users 24% → 10% |
| 2 Video scaling | Does video scale, and does the edge protect the origin? | ~1.2 req/s per viewer, 0 video errors up to 800 viewers; origin segments flat | 1 s playlist micro-cache: half the edge pods, origin playlist load −98% |
| 3 Edge cache | What does the cache save? | Off: 215 origin req/s, 77% CPU; on: 1.3 req/s, ~15% CPU | Cache stays on |
| 4 Mixed, final config | What does the delivered system handle? | ~900 users / ~630 req/s with < 0.1% errors; saturates at 1200 (db + node CPU ~90%) | None (measurement) |
| 5 Spike 50 → 800 | How fast does autoscaling react? | 3–4 min of failure waves; pre-warming: p95 8.7 → 2.0 s, failures 2.1% → 1.4% | Pre-warm before a known kick-off |
| 6 Soak 22 min | Is it stable over time? | 201k requests, 0.002% errors, flat memory and latency | None (stable) |

Over the six experiments (13 runs) Locust sent about 1.35 million requests through the public load balancer and used 76.5 GB of the 80 GB video-data cap.

**Bottlenecks, in the order they appear:**
1. **db-vm** (one shared PostgreSQL): capped the api at ~160 req/s on e2-small, and at ~275 req/s on e2-medium.
2. **api tier + node cap**: with the larger DB, only ~7 of the 10 api pods fit on 8 nodes (3 stay Pending); at ~900 mixed users the db-vm and the nodes both reach ~90% CPU (Exp. 4).
3. **Autoscaler lag**: HPA reacts in ~1 min and a new node takes 1–2 min, and overloaded pods briefly fail their readiness checks, so a sudden 16× spike causes 3–4 min of failure waves (Exp. 5); pre-warming shortens it.
4. **Origin VM**: not a limit with the edge cache (15–30% CPU), but it would be without it (Exp. 3).

**Configuration: original vs final (deployed and committed)**

| Component | Original | Final | Why |
|---|---|---|---|
| db-vm | e2-small | e2-medium | It was the api's bottleneck (90–97% CPU) |
| api HPA | 2–8 @ 60% | 3–10 @ 50% | Scale earlier and further; one more warm pod |
| api CPU request / limit | 150m / 500m | 300m / 1000m | Pods were CPU-throttled under load |
| api probes | liveness 3 s ×4 | liveness 8 s ×6, readiness 5 s | Busy pods were restarted by mistake |
| video-edge HPA | 2–6 @ 60% | 2–8 @ 70% | nginx is light; fewer, fuller pods |
| video-edge CPU | 50m / 250m | 100m / 500m | Pods hit the 250m limit |
| Playlist caching | none | 1 s micro-cache | Origin playlist load −98% |
| Node pool max | 4 | 8 | Room for the larger HPAs (hard cap) |

**Possible next steps:** more than one uvicorn worker per api pod and short-TTL caching of `/api/schedule` and `/api/matches` (cuts db reads for browsing); a higher node cap or larger nodes; a read replica or Cloud SQL for the database; pre-warming (higher HPA minimum) before a known kick-off; HTTPS on the load balancer.

## 5. Cost breakdown and the $300 budget

### 5.1 Estimate (Phase 1, list prices for europe-west1)

| Component | Realistic (~120 h on) | Worst case (6 weeks always on) |
|---|---:|---:|
| GKE management fee (1 zonal cluster, free tier) | $0.00 | $0.00 |
| GKE nodes, 2 × e2-medium (+2 during tests) | $10.32 | $75.78 |
| GKE node disks | $0.99 | $8.28 |
| db-vm | $2.21 | $18.58 |
| origin VM | $0.74 | $0.74 |
| VM disks | $2.76 | $2.76 |
| Locust VM (tests only) | $2.95 | $2.95 |
| LB forwarding rule + data processing | $4.32 | $26.52 |
| Cloud NAT | $0.65 | $5.73 |
| Internet egress (~165 GB of video) | $19.80 | $19.80 |
| Functions, Scheduler, Storage, Artifact Registry | $0.27 | $0.27 |
| **Total** | **≈ $45** | **≈ $161** |

Both plans fit in the $300 trial credit; even the worst case uses about half of it.

### 5.2 Actual spend

**Source.** Cloud Billing sends a notification for each budget to Pub/Sub several times a day. The `budget-guard` function logs each one (budget name, cost so far, budget amount). Reading those logs with `gcloud logging read` gives the real cost curve; the budget settings come from `gcloud billing budgets list`. Budgets count cost **before credits**, so these figures are the gross cost and include charges that the GKE free tier covers.

| Date (2026) | Cost since 5 Dec (TRY) | Added that day (TRY) |
|---|---:|---:|
| 5 Dec (stack created) | 0.29 | 0 |
| 6 Dec (experiments 1–3) | 497.24 | 497 |
| 7 Dec (presentation) | 1,029.95 | 533 |
| 8 Dec | 1,463.90 | 434 |
| 9 Dec | 2,023.50 | 560 |
| 10 Dec | 2,551.21 | 528 |
| 11 Dec | 3,038.34 | 487 |
| 12 Dec (experiments 4–6), last notification 20:18 | **3,478.39** | 440 so far |

**Total: ₺3,478.39 ≈ $68** (at 1 USD ≈ 51 TRY). The Billing console report for 1–12 December shows almost the same figure, ₺3,347.93; it was read a little earlier and billing data lags by a few hours.

![Cost](img/fig-cost.png)
*Figure 8. Cumulative cost from the budget notifications, with the monthly e-mail alert levels and the credit-guard trigger.*

### 5.3 Where the money goes

The cost grows by an almost constant ~₺500 (≈ $10) a day. That is the price of keeping the stack up around the clock from 6 December, through the experiments, the presentation and the demo video. A `gcloud` inventory of what is running, priced at the list prices from 5.1, explains it:

| Resource (running now) | Quantity | ≈ $ / day |
|---|---|---:|
| GKE nodes, e2-medium | 4 (autoscaler range 2–8; 8 during the load tests) | 3.54 |
| GKE management fee | 1 zonal cluster | 2.40 (covered by the GKE free tier, but counted by the budget) |
| db-vm e2-medium + origin-vm e2-small | 2 | 1.33 |
| Persistent disks, pd-balanced | 6 disks, 150 GB | 0.50 |
| Load balancer forwarding rule | 1 | 0.60 |
| Static external IPs + Cloud NAT | 2 IPs, NAT for 6 VMs | ≈ 0.45 |
| Cloud Functions, Scheduler, Storage, Artifact Registry | 3 functions, < 0.1 GB stored | ≈ 0 |
| **Always-on total** | | **≈ 8.8 / day ≈ ₺450** |

The rest of the daily ~₺500 is test and demo traffic. Six experiments (13 runs, 1.35 million requests) moved 76.5 GB through the load balancer, mostly video, and the e2-standard-4 Locust VM ran only during the tests.

Compared with the Phase 1 estimate, the realistic plan (≈ $45) assumed the stack would be destroyed between short sessions, with 2 nodes. The project instead kept it up for 7 days with 4–8 nodes, which is the worst-case pattern for a shorter period. The worst-case estimate of ≈ $161 for 6 weeks always on works out to ≈ $3.8 a day for compute, LB and NAT. The measured ≈ $8.8 a day is higher, because the final system needs 4 nodes plus a bigger DB VM instead of 2 nodes, and because the budget also counts the GKE management fee.

### 5.4 Budgets, alerts and the $300 limit

Read with `gcloud billing budgets list`:

| Budget | Amount | Period | Thresholds | Action |
|---|---|---|---|---|
| `ninetyplus-budget-monthly` | ₺4,080 (≈ $80) | calendar month | 37.5% / 75% / 100% (= $30 / $60 / $80) | e-mail only |
| `ninetyplus-budget-credit-guard` | ₺9,506 (the credit left on 5 Dec, ≈ $186) | 5 Dec 2026 – 31 Mar 2027 | 50% / 90% / 94.6% (= ₺9,000, i.e. ~$10 left) | Pub/Sub → `budget-guard` stops the labelled VMs and scales GKE to 0 |

**Status on 12 December:**
- December's cost (₺3,478) has crossed the $30 and $60 thresholds, which send the default e-mail alerts to the billing admins. The $80 threshold is at ₺4,080.
- The credit guard is at **37% of its budget**. About **₺6,028 (≈ $118) of credit is left** before it stops compute.
- At the measured ~₺500 a day, an untouched stack would reach the guard in about 12 days. Without the guard it would use up the credit a few days later. This is why the guard exists, and why the plan is to destroy the stack with `scripts/tf.sh destroy` once the project has been graded.

**Against the $300 trial credit:** the project used ≈ $68 (≈ 23% of $300). Together with the earlier course homework on the same account (≈ $114 before 5 Dec), the account has used ≈ $182 of $300. Everything stayed inside the trial credit, and nothing was paid out of pocket.

### 5.5 How the budget is enforced

- **Local first.** Development ran on the local Docker Compose copy of the stack. Before 5 December nothing ran on GCP, and the Locust VM existed only during tests.
- **Data cap on load tests.** An 80 GB cap on test traffic, tracked per run in `loadtest/results/data-ledger.csv`. `run.py` refuses any run whose estimate does not fit.
- **Monthly e-mail alerts** at $30, $60 and $80 (the first two thresholds were crossed in December).
- **Credit guard.** When only ~$10 of credit is left, it stops the VMs and scales GKE to 0. It deletes nothing, and `terraform apply` brings everything back.
- **Lesson.** An always-on stack costs ~$10 a day here, much more than the per-hour prices suggest, because 4+ nodes, two VMs, the LB, NAT and the management fee all run around the clock. Destroying it between sessions, which Terraform makes a 5-minute job, is the most effective cost control.

## 6. Conclusion

90+ combines GKE (autoscaled stateless services behind one load balancer), Compute Engine VMs (database and live origin, plus a temporary load generator) and Cloud Functions (scheduling, upload handling, budget protection). Everything is defined in Terraform and can be rebuilt with a handful of scripts. The load tests changed the design rather than just measuring it. They showed that the shared database, not the pods, limited the api, and one Terraform line fixed it (+70% throughput). They showed that a 1 s playlist cache halved the edge pods and removed 98% of the origin's playlist load. And they showed that the edge cache is what lets one small origin VM serve hundreds of viewers. On the final configuration, the delivered system handles about 900 concurrent mixed users (~630 req/s) with under 0.1% errors. It stays flat for 22 minutes under sustained load, and a sudden kick-off spike is absorbed within 3–4 minutes, faster when pre-warmed. The next limits are clear and measured: the single PostgreSQL VM and the 8-node cap, not the video path. The whole project cost ≈ $68 of the $300 credit, with alerts and an automatic guard in place (Section 5).

## Appendix: repository map

| Path | Content |
|---|---|
| `app/` | api (FastAPI), frontend (React + nginx), live-stats, video-edge (nginx), origin (ffmpeg + nginx) |
| `functions/` | broadcast-scheduler, on-match-upload, budget-guard |
| `infra/terraform/` | All infrastructure (13 files, 57 resources) |
| `k8s/` | Deployments, Services, HPAs, Ingress, ConfigMap (kustomize) |
| `scripts/` | tf.sh, bootstrap-tfstate.sh, build-push.sh, deploy-gcp.sh, upload-matches-*.sh, start-now.sh, up-local.sh, test-*.sh |
| `loadtest/` | locustfile.py, seed.py, run.py, collect.py, plot.py, and `results/` with all experiment data |
| `local/` | Docker Compose stack for local development |
| `tests/` | Backend, end-to-end, origin and browser test suites |
