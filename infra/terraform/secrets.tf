# Generated once, stored only in the (private) Terraform state.
# The deploy script copies them into a Kubernetes Secret.
resource "random_password" "db" {
  length  = 24
  special = false
}

resource "random_password" "jwt" {
  length  = 48
  special = false
}

resource "random_password" "watch_token" {
  length  = 48
  special = false
}

# Shared secret for /api/internal/* (functions, origin agent, api).
resource "random_password" "internal" {
  length  = 32
  special = false
}
