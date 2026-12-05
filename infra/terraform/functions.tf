locals {
  functions = {
    on-match-upload     = { entry_point = "on_match_upload", sa = google_service_account.functions.email }
    broadcast-scheduler = { entry_point = "broadcast_tick", sa = google_service_account.functions.email }
    budget-guard        = { entry_point = "budget_guard", sa = google_service_account.budget_guard.email }
  }
}

data "archive_file" "fn" {
  for_each    = local.functions
  type        = "zip"
  source_dir  = "${path.module}/../../functions/${each.key}"
  output_path = "${path.module}/.build/${each.key}.zip"
}

resource "google_storage_bucket_object" "fn" {
  for_each = local.functions
  # Content hash in the name -> a code change redeploys the function.
  name   = "${each.key}/${data.archive_file.fn[each.key].output_md5}.zip"
  bucket = google_storage_bucket.functions_src.name
  source = data.archive_file.fn[each.key].output_path
}

# ---------- on-match-upload: new file in the media bucket ----------
resource "google_cloudfunctions2_function" "on_match_upload" {
  name        = "${local.p}-fn-on-match-upload"
  location    = var.region
  description = "Registers an uploaded match (video + stats) with the api"

  build_config {
    runtime         = var.functions_runtime
    entry_point     = local.functions["on-match-upload"].entry_point
    service_account = google_service_account.build.id
    source {
      storage_source {
        bucket = google_storage_bucket.functions_src.name
        object = google_storage_bucket_object.fn["on-match-upload"].name
      }
    }
  }

  service_config {
    available_memory      = "256M"
    timeout_seconds       = 60
    max_instance_count    = 2
    service_account_email = local.functions["on-match-upload"].sa
    environment_variables = {
      API_BASE_URL    = "http://${google_compute_global_address.ingress.address}"
      INTERNAL_SECRET = random_password.internal.result
    }
  }

  event_trigger {
    trigger_region        = var.region
    event_type            = "google.cloud.storage.object.v1.finalized"
    retry_policy          = "RETRY_POLICY_RETRY"
    service_account_email = google_service_account.functions.email
    event_filters {
      attribute = "bucket"
      value     = google_storage_bucket.media.name
    }
  }

  labels = {
    component = "fn-on-match-upload"
  }

  depends_on = [google_project_iam_member.gcs_agent_pubsub, google_project_iam_member.build]
}

# ---------- broadcast-scheduler: called every 5 min by Cloud Scheduler ----------
resource "google_cloudfunctions2_function" "broadcast_scheduler" {
  name        = "${local.p}-fn-broadcast-scheduler"
  location    = var.region
  description = "Keeps the broadcast schedule filled and origin-vm running"

  build_config {
    runtime         = var.functions_runtime
    entry_point     = local.functions["broadcast-scheduler"].entry_point
    service_account = google_service_account.build.id
    source {
      storage_source {
        bucket = google_storage_bucket.functions_src.name
        object = google_storage_bucket_object.fn["broadcast-scheduler"].name
      }
    }
  }

  service_config {
    available_memory      = "256M"
    timeout_seconds       = 60
    max_instance_count    = 1
    ingress_settings      = "ALLOW_ALL"
    service_account_email = local.functions["broadcast-scheduler"].sa
    environment_variables = {
      API_BASE_URL    = "http://${google_compute_global_address.ingress.address}"
      INTERNAL_SECRET = random_password.internal.result
      PROJECT_ID      = var.project_id
      ZONE            = var.zone
      ORIGIN_VM       = google_compute_instance.origin.name
    }
  }

  labels = {
    component = "fn-broadcast-scheduler"
  }

  depends_on = [google_project_iam_member.build]
}

resource "google_cloud_run_service_iam_member" "scheduler_invokes_broadcast" {
  location = var.region
  service  = google_cloudfunctions2_function.broadcast_scheduler.service_config[0].service
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_scheduler_job" "broadcast_tick" {
  name        = "${local.p}-job-broadcast-tick"
  region      = var.region
  description = "Every 5 min: extend the broadcast schedule, make sure origin-vm runs"
  schedule    = var.broadcast_tick_schedule
  time_zone   = "Europe/Istanbul"

  http_target {
    http_method = "POST"
    uri         = google_cloudfunctions2_function.broadcast_scheduler.service_config[0].uri
    oidc_token {
      service_account_email = google_service_account.scheduler.email
      audience              = google_cloudfunctions2_function.broadcast_scheduler.service_config[0].uri
    }
  }
}

# ---------- budget-guard: Pub/Sub budget notifications ----------
resource "google_cloudfunctions2_function" "budget_guard" {
  name        = "${local.p}-fn-budget-guard"
  location    = var.region
  description = "Stops VMs and scales GKE to 0 when the credit-guard budget is nearly used"

  build_config {
    runtime         = var.functions_runtime
    entry_point     = local.functions["budget-guard"].entry_point
    service_account = google_service_account.build.id
    source {
      storage_source {
        bucket = google_storage_bucket.functions_src.name
        object = google_storage_bucket_object.fn["budget-guard"].name
      }
    }
  }

  service_config {
    available_memory      = "512M" # 256M OOMs (~285 MiB used)
    timeout_seconds       = 300
    max_instance_count    = 1
    service_account_email = local.functions["budget-guard"].sa
    environment_variables = {
      PROJECT_ID          = var.project_id
      ZONE                = var.zone
      CLUSTER             = google_container_cluster.main.name
      NODE_POOL           = google_container_node_pool.main.name
      GUARD_BUDGET_NAME   = "${local.p}-budget-credit-guard"
      GUARD_MARGIN_AMOUNT = tostring(var.guard_margin_usd * local.usd)
      DRY_RUN             = "false"
    }
  }

  event_trigger {
    trigger_region        = var.region
    event_type            = "google.cloud.pubsub.topic.v1.messagePublished"
    pubsub_topic          = google_pubsub_topic.budget_alerts.id
    retry_policy          = "RETRY_POLICY_DO_NOT_RETRY"
    service_account_email = google_service_account.functions.email
  }

  labels = {
    component = "fn-budget-guard"
  }

  depends_on = [google_project_iam_member.build]
}
