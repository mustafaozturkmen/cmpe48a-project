# Disks are separate resources so they get readable names (instead of defaulting to the VM name).

data "google_compute_image" "ubuntu" {
  family  = split("/", var.vm_image)[1]
  project = split("/", var.vm_image)[0]
}

# ---------- db-vm: PostgreSQL ----------
resource "google_compute_disk" "db" {
  name  = "${local.p}-db-disk"
  zone  = var.zone
  type  = "pd-balanced"
  size  = 10
  image = data.google_compute_image.ubuntu.self_link
  # A newer image in the family must never replace an existing disk (it would wipe its data).
  lifecycle {
    ignore_changes = [image]
  }
  labels = {
    component = "db"
  }
}

resource "google_compute_instance" "db" {
  name         = "${local.p}-db-vm"
  description  = "PostgreSQL: users, matches, broadcasts, purchases"
  machine_type = var.db_machine_type
  zone         = var.zone
  tags         = [local.tag_db]

  boot_disk {
    source      = google_compute_disk.db.self_link
    device_name = "${local.p}-db-disk"
    auto_delete = false
  }

  network_interface {
    subnetwork = google_compute_subnetwork.main.id
    network_ip = google_compute_address.db.address
    # no access_config -> private IP only
  }

  service_account {
    email  = google_service_account.db.email
    scopes = ["cloud-platform"]
  }

  metadata = {
    enable-oslogin = "TRUE"
    startup-script = templatefile("${path.module}/templates/db-startup.sh.tftpl", {
      db_name   = local.p
      db_user   = local.p
      pods_cidr = var.pods_cidr
    })
    db-password = random_password.db.result
  }

  labels = {
    component      = "db"
    stop-on-budget = "true"
  }

  allow_stopping_for_update = true
}

# ---------- origin-vm: ffmpeg loop -> HLS ----------
resource "google_compute_disk" "origin" {
  name  = "${local.p}-origin-disk"
  zone  = var.zone
  type  = "pd-balanced"
  size  = 20 # two 480p matches + HLS window
  image = data.google_compute_image.ubuntu.self_link
  # A newer image in the family must never replace an existing disk (it would wipe its data).
  lifecycle {
    ignore_changes = [image]
  }
  labels = {
    component = "origin"
  }
}

resource "google_compute_instance" "origin" {
  name         = "${local.p}-origin-vm"
  description  = "Fake-live origin: ffmpeg HLS per broadcast (origin agent)"
  machine_type = var.origin_machine_type
  zone         = var.zone
  tags         = [local.tag_origin]

  boot_disk {
    source      = google_compute_disk.origin.self_link
    device_name = "${local.p}-origin-disk"
    auto_delete = false
  }

  network_interface {
    subnetwork = google_compute_subnetwork.main.id
    network_ip = google_compute_address.origin.address
  }

  service_account {
    email  = google_service_account.origin.email
    scopes = ["cloud-platform"]
  }

  metadata = {
    enable-oslogin = "TRUE"
    startup-script = templatefile("${path.module}/templates/origin-startup.sh.tftpl", {
      media_bucket = google_storage_bucket.media.name
      api_base_url = "http://${google_compute_global_address.ingress.address}"
    })
    internal-secret = random_password.internal.result
    # Changes when the agent code changes, so a code update is visible in the plan.
    origin-agent-md5 = google_storage_bucket_object.origin_agent["agent.py"].md5hash
  }

  labels = {
    component      = "origin"
    stop-on-budget = "true"
  }

  allow_stopping_for_update = true
}

# ---------- locust-vm: only during experiments ----------
resource "google_compute_disk" "locust" {
  count = var.enable_locust_vm ? 1 : 0
  name  = "${local.p}-locust-disk"
  zone  = var.zone
  type  = "pd-balanced"
  size  = 10
  image = data.google_compute_image.ubuntu.self_link
  # A newer image in the family must never replace an existing disk (it would wipe its data).
  lifecycle {
    ignore_changes = [image]
  }
  labels = {
    component = "locust"
  }
}

# Own public IP: the load generator opens hundreds of connections to the Ingress IP. Through Cloud NAT
# (64 ports per VM by default) they would be dropped, and NAT bills $0.045/GiB on top. No ingress
# firewall rule targets this VM besides IAP SSH, so the IP is outbound-only in practice.
resource "google_compute_address" "locust" {
  count        = var.enable_locust_vm ? 1 : 0
  name         = "${local.p}-locust-ip"
  description  = "Egress IP of the Locust load generator (temporary)"
  region       = var.region
  address_type = "EXTERNAL"
}

resource "google_compute_instance" "locust" {
  count        = var.enable_locust_vm ? 1 : 0
  name         = "${local.p}-locust-vm"
  description  = "Locust load generator (temporary)"
  machine_type = var.locust_machine_type
  zone         = var.zone
  tags         = [local.tag_locust]

  boot_disk {
    source      = google_compute_disk.locust[0].self_link
    device_name = "${local.p}-locust-disk"
    auto_delete = false
  }

  network_interface {
    subnetwork = google_compute_subnetwork.main.id
    access_config {
      nat_ip = google_compute_address.locust[0].address
    }
  }

  service_account {
    email  = google_service_account.locust.email
    scopes = ["cloud-platform"]
  }

  metadata = {
    enable-oslogin = "TRUE"
    startup-script = file("${path.module}/templates/locust-startup.sh")
  }

  labels = {
    component      = "locust"
    stop-on-budget = "true"
  }
}

# Origin agent code, installed by origin-startup.sh.tftpl at boot (deploy/ is ignored by on-match-upload).
resource "google_storage_bucket_object" "origin_agent" {
  for_each = toset(["agent.py", "requirements.txt"])
  name     = "deploy/origin/${each.key}"
  bucket   = google_storage_bucket.media.name
  source   = "${path.module}/../../app/origin/${each.key}"
}
