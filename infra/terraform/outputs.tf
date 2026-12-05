output "ingress_ip" {
  description = "Public IP of the 90+ site (after the GKE Ingress is deployed)"
  value       = google_compute_global_address.ingress.address
}

output "gke_cluster" {
  value = google_container_cluster.main.name
}

output "gke_get_credentials" {
  value = "gcloud container clusters get-credentials ${google_container_cluster.main.name} --zone ${var.zone} --project ${var.project_id}"
}

output "artifact_registry" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "media_bucket" {
  value = google_storage_bucket.media.name
}

output "db_private_ip" {
  value = google_compute_address.db.address
}

output "origin_private_ip" {
  value = google_compute_address.origin.address
}

output "db_password" {
  value     = random_password.db.result
  sensitive = true
}

output "jwt_secret" {
  value     = random_password.jwt.result
  sensitive = true
}

output "watch_token_secret" {
  value     = random_password.watch_token.result
  sensitive = true
}

output "internal_secret" {
  value     = random_password.internal.result
  sensitive = true
}

# Used by scripts/deploy-gcp.sh (get-credentials, K8s Secret).
output "project_id" {
  value = var.project_id
}

output "gke_zone" {
  value = google_container_cluster.main.location
}

output "database_url" {
  description = "SQLAlchemy URL for the api/live-stats pods (db-vm private IP)"
  value       = "postgresql+psycopg://${local.p}:${random_password.db.result}@${google_compute_address.db.address}:5432/${local.p}"
  sensitive   = true
}
