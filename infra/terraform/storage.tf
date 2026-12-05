resource "google_storage_bucket" "media" {
  name                        = "${local.p}-media-${var.project_number}"
  location                    = var.region
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced" # videos are private; viewers only get them through video-edge
  force_destroy               = true       # originals stay in the local media/ folder

  labels = {
    component = "media"
  }
}

resource "google_storage_bucket" "functions_src" {
  name                        = "${local.p}-functions-src-${var.project_number}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  lifecycle_rule {
    condition {
      age = 14
    }
    action {
      type = "Delete"
    }
  }

  labels = {
    component = "functions-src"
  }
}

resource "google_artifact_registry_repository" "images" {
  repository_id = "${local.p}-images"
  location      = var.region
  format        = "DOCKER"
  description   = "90+ container images"

  cleanup_policies {
    id     = "keep-last-5"
    action = "KEEP"
    most_recent_versions {
      keep_count = 5
    }
  }

  labels = {
    component = "images"
  }
}
