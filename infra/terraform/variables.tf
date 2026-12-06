# ---------- project ----------
variable "project_id" {
  description = "GCP project ID (set in terraform.tfvars, never committed)."
  type        = string
}

variable "project_number" {
  description = "GCP project number, used to make bucket names globally unique."
  type        = string
}

variable "billing_account_id" {
  description = "Billing account ID for the budgets (set in terraform.tfvars)."
  type        = string
}

variable "prefix" {
  description = "Prefix of every resource name."
  type        = string
  default     = "ninetyplus"
}

variable "region" {
  type    = string
  default = "europe-west1"
}

variable "zone" {
  type    = string
  default = "europe-west1-b"
}

# ---------- network ----------
variable "subnet_cidr" {
  type    = string
  default = "10.10.0.0/20"
}

variable "pods_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "services_cidr" {
  type    = string
  default = "10.30.0.0/20"
}

variable "gke_master_cidr" {
  description = "/28 for the private GKE control plane peering."
  type        = string
  default     = "172.16.0.0/28"
}

variable "db_internal_ip" {
  type    = string
  default = "10.10.0.10"
}

variable "origin_internal_ip" {
  type    = string
  default = "10.10.0.11"
}

# ---------- GKE ----------
variable "gke_machine_type" {
  type    = string
  default = "e2-medium"
}

variable "gke_min_nodes" {
  type    = number
  default = 2
}

variable "gke_max_nodes" {
  type    = number
  default = 8
}

variable "gke_disk_size_gb" {
  type    = number
  default = 30
}

# ---------- VMs ----------
variable "db_machine_type" {
  type    = string
  default = "e2-medium"
}

variable "origin_machine_type" {
  type    = string
  default = "e2-small"
}

variable "locust_machine_type" {
  type    = string
  default = "e2-standard-4"
}

variable "enable_locust_vm" {
  description = "Create the Locust load-generator VM (only during experiments)."
  type        = bool
  default     = false
}

variable "vm_image" {
  type    = string
  default = "ubuntu-os-cloud/ubuntu-2404-lts-amd64"
}

# ---------- serverless ----------
variable "functions_runtime" {
  type    = string
  default = "python312"
}

variable "broadcast_tick_schedule" {
  description = "Cron schedule of the broadcast-scheduler job."
  type        = string
  default     = "*/5 * * * *"
}

# ---------- budgets (amounts in USD, converted to the billing currency) ----------
variable "billing_currency" {
  type    = string
  default = "TRY"
}

variable "usd_to_billing_rate" {
  description = "1 USD in the billing currency (TRY). Update before apply."
  type        = number
}

variable "credit_remaining_billing" {
  description = "Free-trial credit left today, in the billing currency (Console > Billing > Credits)."
  type        = number
}

variable "guard_margin_usd" {
  description = "Shut compute down when this much credit is left."
  type        = number
  default     = 10
}

variable "monthly_budget_usd" {
  type    = number
  default = 80
}

variable "monthly_alert_usd" {
  description = "Monthly e-mail alert levels."
  type        = list(number)
  default     = [30, 60, 80]
}

variable "budget_start_date" {
  description = "Start of the credit-guard budget period."
  type        = object({ year = number, month = number, day = number })
}

variable "budget_end_date" {
  type    = object({ year = number, month = number, day = number })
  default = { year = 2027, month = 3, day = 31 }
}
