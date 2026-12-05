# One service account per component, least privilege.

resource "google_service_account" "gke_nodes" {
  account_id   = "${local.p}-gke-nodes-sa"
  display_name = "90+ GKE nodes"
}

resource "google_service_account" "db" {
  account_id   = "${local.p}-db-sa"
  display_name = "90+ db-vm"
}

resource "google_service_account" "origin" {
  account_id   = "${local.p}-origin-sa"
  display_name = "90+ origin-vm (reads match videos)"
}

resource "google_service_account" "locust" {
  account_id   = "${local.p}-locust-sa"
  display_name = "90+ Locust load generator"
}

resource "google_service_account" "functions" {
  account_id   = "${local.p}-functions-sa"
  display_name = "90+ Cloud Functions runtime (on-match-upload, broadcast-scheduler)"
}

resource "google_service_account" "budget_guard" {
  account_id   = "${local.p}-budget-guard-sa"
  display_name = "90+ budget guard (stops compute near the credit limit)"
}

resource "google_service_account" "scheduler" {
  account_id   = "${local.p}-scheduler-sa"
  display_name = "90+ Cloud Scheduler invoker"
}

resource "google_service_account" "build" {
  account_id   = "${local.p}-build-sa"
  display_name = "90+ Cloud Functions build"
}

# ---------- basic logging/metrics for every VM / node ----------
locals {
  vm_sas = {
    gke_nodes = google_service_account.gke_nodes.email
    db        = google_service_account.db.email
    origin    = google_service_account.origin.email
    locust    = google_service_account.locust.email
  }
  vm_roles = ["roles/logging.logWriter", "roles/monitoring.metricWriter"]
  vm_sa_role_pairs = {
    for pair in setproduct(keys(local.vm_sas), local.vm_roles) :
    "${pair[0]}-${pair[1]}" => { email = local.vm_sas[pair[0]], role = pair[1] }
  }
}

resource "google_project_iam_member" "vm_basics" {
  for_each = local.vm_sa_role_pairs
  project  = var.project_id
  role     = each.value.role
  member   = "serviceAccount:${each.value.email}"
}

resource "google_project_iam_member" "gke_nodes_extra" {
  for_each = toset([
    "roles/monitoring.viewer",
    "roles/stackdriver.resourceMetadata.writer",
    "roles/autoscaling.metricsWriter",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.gke_nodes.email}"
}

resource "google_artifact_registry_repository_iam_member" "gke_nodes_pull" {
  location   = google_artifact_registry_repository.images.location
  repository = google_artifact_registry_repository.images.name
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.gke_nodes.email}"
}

# ---------- origin reads videos ----------
resource "google_storage_bucket_iam_member" "origin_reads_media" {
  bucket = google_storage_bucket.media.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.origin.email}"
}

# ---------- functions ----------
resource "google_storage_bucket_iam_member" "functions_read_media" {
  bucket = google_storage_bucket.media.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.functions.email}"
}

resource "google_project_iam_member" "functions_eventarc" {
  for_each = toset(["roles/eventarc.eventReceiver", "roles/run.invoker"])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.functions.email}"
}

# broadcast-scheduler may start origin-vm if it is down (only that VM).
resource "google_compute_instance_iam_member" "functions_start_origin" {
  instance_name = google_compute_instance.origin.name
  zone          = var.zone
  role          = "roles/compute.instanceAdmin.v1"
  member        = "serviceAccount:${google_service_account.functions.email}"
}

# Cloud Storage service agent must publish to Pub/Sub for the storage trigger.
data "google_storage_project_service_account" "gcs_agent" {}

resource "google_project_iam_member" "gcs_agent_pubsub" {
  project = var.project_id
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${data.google_storage_project_service_account.gcs_agent.email_address}"
}

# ---------- budget guard ----------
resource "google_project_iam_member" "budget_guard" {
  for_each = toset(["roles/compute.instanceAdmin.v1", "roles/container.clusterAdmin"])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.budget_guard.email}"
}

# ---------- function builds ----------
resource "google_project_iam_member" "build" {
  for_each = toset([
    "roles/logging.logWriter",
    "roles/artifactregistry.writer",
    "roles/storage.objectViewer",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.build.email}"
}
