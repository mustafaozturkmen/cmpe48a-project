# Note: GKE also creates its own rules (gke-*, k8s-*); their names can't be set.

resource "google_compute_firewall" "allow_lb_healthcheck" {
  name        = "${local.p}-fw-allow-lb-healthcheck"
  description = "Google LB health checks and proxies -> GKE nodes/pods"
  network     = google_compute_network.vpc.id
  priority    = 1000
  direction   = "INGRESS"

  source_ranges = local.lb_healthcheck_ranges
  target_tags   = [local.tag_gke_node]

  allow {
    protocol = "tcp"
  }
}

resource "google_compute_firewall" "allow_iap_ssh" {
  name        = "${local.p}-fw-allow-iap-ssh"
  description = "SSH (22) and Locust UI (8089) only through IAP tunnels"
  network     = google_compute_network.vpc.id
  priority    = 1000
  direction   = "INGRESS"

  source_ranges = local.iap_range
  target_tags   = [local.tag_gke_node, local.tag_db, local.tag_origin, local.tag_locust]

  allow {
    protocol = "tcp"
    ports    = ["22", "8089"]
  }
}

resource "google_compute_firewall" "allow_pods_to_db" {
  name        = "${local.p}-fw-allow-pods-to-db"
  description = "GKE pods -> PostgreSQL on db-vm"
  network     = google_compute_network.vpc.id
  priority    = 1000
  direction   = "INGRESS"

  source_ranges = [var.pods_cidr]
  target_tags   = [local.tag_db]

  allow {
    protocol = "tcp"
    ports    = ["5432"]
  }
}

resource "google_compute_firewall" "allow_pods_to_origin" {
  name        = "${local.p}-fw-allow-pods-to-origin"
  description = "GKE pods (video-edge) -> HLS origin on origin-vm"
  network     = google_compute_network.vpc.id
  priority    = 1000
  direction   = "INGRESS"

  source_ranges = [var.pods_cidr]
  target_tags   = [local.tag_origin]

  allow {
    protocol = "tcp"
    ports    = ["8082"]
  }
}

# Explicit, visible version of the implied "deny all ingress" rule.
resource "google_compute_firewall" "deny_all_ingress" {
  name        = "${local.p}-fw-deny-all-ingress"
  description = "Everything not allowed above is denied"
  network     = google_compute_network.vpc.id
  priority    = 65000
  direction   = "INGRESS"

  source_ranges = ["0.0.0.0/0"]

  deny {
    protocol = "all"
  }
}
