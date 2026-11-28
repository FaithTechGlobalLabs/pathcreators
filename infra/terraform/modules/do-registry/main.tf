resource "digitalocean_container_registry" "this" {
  count = var.create ? 1 : 0

  name                   = var.name
  subscription_tier_slug = var.subscription_tier
  region                 = var.region
}

# When another environment owns the registry, read it so a typo or a missing
# registry fails at plan time instead of producing broken image references.
data "digitalocean_container_registry" "existing" {
  count = var.create ? 0 : 1

  name = var.name
}

locals {
  registry = var.create ? {
    name       = digitalocean_container_registry.this[0].name
    endpoint   = digitalocean_container_registry.this[0].endpoint
    server_url = digitalocean_container_registry.this[0].server_url
    } : {
    name       = data.digitalocean_container_registry.existing[0].name
    endpoint   = data.digitalocean_container_registry.existing[0].endpoint
    server_url = data.digitalocean_container_registry.existing[0].server_url
  }
}
