terraform {
  required_version = ">= 1.6"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.6"
    }
  }

  # Bucket name comes from backend.hcl (created by scripts/bootstrap-tfstate.sh, gitignored).
  backend "gcs" {
    prefix = "terraform/state"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
  zone    = var.zone

  # Needed so user credentials can call the Billing Budgets API with this project as quota project.
  user_project_override = true
  billing_project       = var.project_id

  default_labels = {
    project    = var.prefix
    managed-by = "terraform"
  }
}
