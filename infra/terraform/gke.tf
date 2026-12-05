resource "google_container_cluster" "main" {
  name        = "${local.p}-gke"
  description = "90+ application cluster (frontend, api, live-stats, video-edge)"
  location    = var.zone # zonal: covered by the GKE free tier, no inter-zone traffic

  network    = google_compute_network.vpc.id
  subnetwork = google_compute_subnetwork.main.id

  # No default node pool: we manage our own node pool below.
  initial_node_count = 0

  networking_mode = "VPC_NATIVE"
  ip_allocation_policy {
    cluster_secondary_range_name  = "${local.p}-pods-range"
    services_secondary_range_name = "${local.p}-services-range"
  }

  # Nodes get private IPs only; the control plane stays reachable for kubectl.
  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = false
    master_ipv4_cidr_block  = var.gke_master_cidr
  }

  release_channel {
    channel = "REGULAR"
  }

  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  addons_config {
    http_load_balancing {
      disabled = false # GKE Ingress -> external Application Load Balancer
    }
    horizontal_pod_autoscaling {
      disabled = false
    }
  }

  deletion_protection = false

  resource_labels = {
    component = "gke"
  }
}

resource "google_container_node_pool" "main" {
  name     = "${local.p}-gke-pool-main"
  cluster  = google_container_cluster.main.id
  location = var.zone

  initial_node_count = var.gke_min_nodes

  autoscaling {
    min_node_count = var.gke_min_nodes
    max_node_count = var.gke_max_nodes
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }

  node_config {
    machine_type    = var.gke_machine_type
    disk_size_gb    = var.gke_disk_size_gb
    disk_type       = "pd-balanced"
    image_type      = "COS_CONTAINERD"
    service_account = google_service_account.gke_nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
    tags            = [local.tag_gke_node]

    labels = {
      component = "gke-node"
    }

    resource_labels = {
      component = "gke-node"
    }

    workload_metadata_config {
      mode = "GKE_METADATA"
    }
  }

  lifecycle {
    # The budget guard may disable autoscaling and resize to 0; don't fight it on the next apply.
    ignore_changes = [initial_node_count]
  }
}
