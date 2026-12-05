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
  labels = {
    component = "origin"
  }
}

resource "google_compute_instance" "origin" {
  name         = "${local.p}-origin-vm"
  description  = "Fake-live origin: loops the match videos into HLS"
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
    })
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
  labels = {
    component = "locust"
  }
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
