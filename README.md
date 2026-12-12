# 90+ : pay-per-view live football on Google Cloud

CMPE 48A (Cloud Computing) term project. **90+** is a small pay-per-view streaming site: users register, buy a ticket for a live match, and watch it as an HLS stream with live match stats. The matches are "fake live": pre-recorded clips (Big Buck Bunny, see `data/ATTRIBUTION.md`) with generated fake events, replayed in real time by an ffmpeg origin. The page and API run on **GKE**, the database and the video origin run on **Compute Engine VMs**, the broadcast lifecycle and the budget guard run on **Cloud Functions**, and everything is created with **Terraform**. It is load-tested with **Locust**.

![Architecture](docs/img/fig-architecture.png)

*Architecture as deployed. The full write-up (components, deployment, six load-test experiments, cost) is in the [final report](docs/REPORT.md); the Phase 1 design notes and cost estimate are in the [Wiki](https://github.com/mustafaozturkmen/cmpe48a-project/wiki).*

**Demo video (81 s, silent with captions):** <https://drive.google.com/file/d/1YwuL8rK8mVQgWOaKDk4j2BiuIXhPg2gV/view?usp=sharing>

## Components

| Component | Where | Source | What it does |
|---|---|---|---|
| frontend | GKE Deployment + HPA | `app/frontend` | Web UI with the HLS player (nginx, hls.js) |
| api | GKE Deployment + HPA | `app/api` | Accounts (JWT), catalog, schedule, ticket purchase, signed watch tokens |
| live-stats | GKE Deployment | `app/live-stats` | Live match stats for the player |
| video-edge | GKE Deployment + HPA | `app/video-edge` | nginx: checks the watch token, caches HLS segments, fetches from the origin on a miss |
| Ingress | GKE (global external load balancer, static IP) | `k8s/ingress.yaml` | Only public entry point |
| db-vm | Compute Engine VM | `infra/terraform/templates/db-startup.sh.tftpl` | PostgreSQL |
| origin-vm | Compute Engine VM | `app/origin`, `infra/terraform/templates/origin-startup.sh.tftpl` | ffmpeg turns a match file into a live HLS stream; started and stopped per broadcast |
| locust VM (optional) | Compute Engine VM | `infra/terraform/templates/locust-startup.sh` | Load generator, only while experimenting (`enable_locust_vm`) |
| broadcast-scheduler | Cloud Function + Cloud Scheduler | `functions/broadcast-scheduler` | Every 5 min: starts/stops broadcasts and the origin VM |
| on-match-upload | Cloud Function (Storage trigger) | `functions/on-match-upload` | Registers a match with the api when its `meta.json` lands in the media bucket |
| budget-guard | Cloud Function (Pub/Sub from Billing budget) | `functions/budget-guard` | Stops the VMs and scales GKE to 0 when the credit-guard budget is nearly used |
| Cloud Storage, Artifact Registry, VPC, Cloud NAT, firewall, IAM, secrets | GCP | `infra/terraform/*.tf` | Media bucket, image registry, private network (VMs have no public IP) |

## Repository layout

```
app/            frontend, api, live-stats, video-edge, origin (one Dockerfile each)
functions/      Cloud Functions source (broadcast-scheduler, on-match-upload, budget-guard)
k8s/            Kubernetes manifests (kustomize): namespace, configmap, 4 services, HPAs, Ingress
infra/terraform/  all GCP infrastructure (+ terraform.tfvars.example)
scripts/        tf.sh, bootstrap-tfstate.sh, build-push.sh, deploy-gcp.sh, upload-matches-*.sh,
                start-now.sh, up-local.sh / down-local.sh / demo-local.sh, test-*.sh
local/          docker-compose stack that mimics GCP on a laptop (+ .env.example)
loadtest/       Locust file, seeding, run/collect/plot tooling, results/
tests/          backend, origin, e2e and frontend (Playwright) suites
data/           demo media + fake match event generators, ATTRIBUTION.md
docs/           backend-spec.md (API spec), REPORT.md (final report)
```

## Prerequisites

- A Google Cloud project with **billing enabled**, and `Owner` (or equivalent) on it.
- [`gcloud`](https://cloud.google.com/sdk) logged in (`gcloud auth login`) with the project selected (`gcloud config set project <PROJECT_ID>`).
- [`terraform`](https://developer.hashicorp.com/terraform) >= 1.6.
- `docker` (with buildx / `--platform linux/amd64` support), `kubectl`, and the GKE auth plugin: `gcloud components install kubectl gke-gcloud-auth-plugin`.
- `jq`, `curl`, `openssl`, `python3` (3.12+ recommended), `ffmpeg`/`ffprobe` (to prepare the demo media and for the e2e tests).

## Deploy to GCP

All commands run from the repository root. Terraform is always run through `scripts/tf.sh`, which uses a short-lived token from your `gcloud` login (no application-default credentials needed) and passes `backend.hcl` on `init`.

1. **Enable the APIs** (Terraform does not enable them):

   ```bash
   gcloud services enable compute.googleapis.com container.googleapis.com artifactregistry.googleapis.com \
     cloudfunctions.googleapis.com run.googleapis.com cloudbuild.googleapis.com eventarc.googleapis.com \
     cloudscheduler.googleapis.com pubsub.googleapis.com billingbudgets.googleapis.com \
     cloudresourcemanager.googleapis.com iam.googleapis.com iap.googleapis.com
   ```

2. **Create the Terraform state bucket** (once). This writes the gitignored `infra/terraform/backend.hcl`:

   ```bash
   scripts/bootstrap-tfstate.sh
   ```

3. **Configure the variables.** Copy the example and fill it in (project id, project number, billing account id, USD to billing-currency rate, remaining free credit, budget start date). `terraform.tfvars` is gitignored.

   ```bash
   cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars
   $EDITOR infra/terraform/terraform.tfvars
   ```

   Other settings (region `europe-west1`, node pool 2-8 x e2-medium, VM sizes, name prefix `ninetyplus`) have defaults in `infra/terraform/variables.tf`.

4. **Create the infrastructure** (VPC, NAT, GKE, VMs, bucket, registry, functions, scheduler, budgets, static Ingress IP):

   ```bash
   scripts/tf.sh init
   scripts/tf.sh plan
   scripts/tf.sh apply
   ```

5. **Build and push the four images** (api, live-stats, video-edge, frontend) to Artifact Registry. The tag is written to `.build/image-tag`:

   ```bash
   scripts/build-push.sh            # or: scripts/build-push.sh api   (one service)
   ```

6. **Deploy to GKE.** This reads the Terraform outputs, creates the `ninetyplus-secrets` Kubernetes Secret from them (nothing is written into the repo), applies `k8s/` with the image overlay, waits for the rollouts and the load balancer (first time ~5-10 min), and prints the site URL:

   ```bash
   scripts/deploy-gcp.sh            # NO_WAIT_LB=1 to skip the load balancer wait
   ```

7. **Prepare and upload the demo matches.** Videos and fake stats live in the gitignored `media/`. Create them (4 clips + generated events; needs `ffmpeg`), then upload. The last file of each match (`meta.json`) triggers the `on-match-upload` function, which registers the match in the api:

   ```bash
   data/prepare_test_media.sh
   for v in media/videos/*.mp4; do s=$(basename "$v" .mp4)
     data/generate_fake_events.py --slug "$s" --seed "${s//[!0-9]/}" \
       --duration "$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$v" | cut -d. -f1)"
   done
   scripts/upload-matches-gcp.sh
   ```

8. **Start broadcasts and open the site.** The scheduler function keeps broadcasts going on its own every 5 minutes; to get two live right now:

   ```bash
   scripts/start-now.sh gcp
   scripts/tf.sh output -raw ingress_ip      # open http://<that ip>/ , register, buy a ticket, watch
   ```

## Run locally

No GCP needed. `scripts/up-local.sh` generates `local/.env` with random secrets (or copy `local/.env.example` yourself), downloads and cuts the demo clips, generates the fake match stats, starts the whole stack with `docker compose -f local/docker-compose.yml` (gateway, api, live-stats, frontend, video-edge, origin, Postgres, a fake GCS, the upload function, a scheduler cron), then registers the matches (`scripts/upload-matches-local.sh`) and starts two broadcasts.

```bash
scripts/up-local.sh                 # also uploads the matches and starts two live broadcasts
# open http://localhost:8080/
scripts/start-now.sh                # start two more live broadcasts at any time
scripts/down-local.sh -v            # stop, -v also wipes the database
```

`scripts/demo-local.sh` (`reset`, `status`, `kickoff`, `interrupt`, ...) helps with a manual walkthrough.

## Load tests

Locust scripts and tooling are in `loadtest/`. In short: create the Locust VM with `scripts/tf.sh apply -var enable_locust_vm=true`, seed accounts with `python3 loadtest/seed.py --host http://<ingress-ip> --n 1000`, run `python3 loadtest/run.py exp1 --target gcp --run baseline` (also `exp2`, `exp3`), and destroy the VM again with `scripts/tf.sh apply -var enable_locust_vm=false`. Full instructions, experiment presets, and cost/data caps: [`loadtest/README.md`](loadtest/README.md). Results and conclusions: [`loadtest/results/SUMMARY.md`](loadtest/results/SUMMARY.md) (per experiment in `loadtest/results/exp1..3/`).

## Tests

Each script creates its own virtualenv in `tests/.venv` and needs Docker.

```bash
scripts/test-backend.sh     # api, live-stats, functions: throw-away docker stack
scripts/test-origin.sh      # origin agent + nginx + ffmpeg
scripts/up-local.sh && scripts/test-e2e.sh        # end to end against the running local stack
scripts/test-frontend.sh    # browser tests (Playwright + Chrome) against the running local stack
```

The API contract is described in [`docs/backend-spec.md`](docs/backend-spec.md).

## Teardown and cost control

- Terraform creates two Cloud Billing budgets: a **credit guard** (alerts at 50% / 90% and near the end of your remaining free credit; at the last threshold the `budget-guard` function stops the VMs and scales the GKE node pool to 0) and a **monthly** e-mail-alert budget. Set `credit_remaining_billing` and `usd_to_billing_rate` in `terraform.tfvars` correctly before applying.
- The Locust VM only exists while `enable_locust_vm = true`. The origin VM is started and stopped by the scheduler per broadcast.
- **Destroy everything** when done:

  ```bash
  scripts/tf.sh destroy
  ```

  The state bucket created by `scripts/bootstrap-tfstate.sh` is outside Terraform; delete it separately (`gcloud storage rm -r gs://<prefix>-tfstate-<project-number>`) if you also want it gone. Check the Console for leftover VMs, disks and load balancers.

## Secrets and IDs

Nothing sensitive is committed. Project id/number and the billing account live only in the gitignored `infra/terraform/terraform.tfvars`; the state bucket name in `infra/terraform/backend.hcl`. Database password, JWT, watch-token and internal secrets are generated by Terraform (`random_password`) and live in the Terraform state (private GCS bucket) and the `ninetyplus-secrets` Kubernetes Secret; read them with `scripts/tf.sh output -raw <name>` (e.g. `internal_secret`). Local secrets are in `local/.env` (generated). Image registry paths and the kustomize overlay go to the gitignored `.build/`; seeded load-test accounts to `loadtest/.accounts-*.csv`; demo videos and stats to `media/`. See `.gitignore`.

## Report and results

- Final report: [`docs/REPORT.md`](docs/REPORT.md)
- Load test results: [`loadtest/results/SUMMARY.md`](loadtest/results/SUMMARY.md)
- Design, architecture and cost estimate: [Wiki](https://github.com/mustafaozturkmen/cmpe48a-project/wiki)

Video credit: Big Buck Bunny (c) Blender Foundation, CC BY 3.0. All teams, players and events are fake.
