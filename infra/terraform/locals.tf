locals {
  p = var.prefix

  # Network tags used by the firewall rules.
  tag_gke_node = "${local.p}-gke-node"
  tag_db       = "${local.p}-db"
  tag_origin   = "${local.p}-origin"
  tag_locust   = "${local.p}-locust"

  # Google ranges
  lb_healthcheck_ranges = ["130.211.0.0/22", "35.191.0.0/16"]
  iap_range             = ["35.235.240.0/20"]

  usd = var.usd_to_billing_rate
}
