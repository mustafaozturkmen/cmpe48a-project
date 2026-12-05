resource "google_compute_network" "vpc" {
  name                    = "${local.p}-vpc"
  description             = "90+ VPC: one subnet, one zone"
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

resource "google_compute_subnetwork" "main" {
  name                     = "${local.p}-subnet-euw1"
  region                   = var.region
  network                  = google_compute_network.vpc.id
  ip_cidr_range            = var.subnet_cidr
  private_ip_google_access = true # VMs reach Cloud Storage / Artifact Registry without public IPs

  secondary_ip_range {
    range_name    = "${local.p}-pods-range"
    ip_cidr_range = var.pods_cidr
  }

  secondary_ip_range {
    range_name    = "${local.p}-services-range"
    ip_cidr_range = var.services_cidr
  }
}

# Outbound-only internet for private VMs / nodes (apt, pip, Docker Hub).
resource "google_compute_router" "router" {
  name    = "${local.p}-router"
  region  = var.region
  network = google_compute_network.vpc.id
}

resource "google_compute_router_nat" "nat" {
  name                               = "${local.p}-nat"
  router                             = google_compute_router.router.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"

  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}

# Public entry point, used by the GKE Ingress (annotation kubernetes.io/ingress.global-static-ip-name).
resource "google_compute_global_address" "ingress" {
  name        = "${local.p}-ingress-ip"
  description = "Static public IP of the 90+ load balancer"
}

resource "google_compute_address" "db" {
  name         = "${local.p}-db-ip"
  region       = var.region
  subnetwork   = google_compute_subnetwork.main.id
  address_type = "INTERNAL"
  address      = var.db_internal_ip
}

resource "google_compute_address" "origin" {
  name         = "${local.p}-origin-ip"
  region       = var.region
  subnetwork   = google_compute_subnetwork.main.id
  address_type = "INTERNAL"
  address      = var.origin_internal_ip
}
