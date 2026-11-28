locals {
  # DigitalOcean project environments are title-cased.
  project_environment = {
    staging    = "Staging"
    production = "Production"
  }
}

resource "digitalocean_project" "this" {
  name        = var.project_name
  description = var.project_description
  purpose     = "Web Application"
  environment = local.project_environment[var.environment]

  # Resources are attached by the root module (digitalocean_project_resources) or
  # via project_id on database clusters, so the project never depends on them.
  lifecycle {
    ignore_changes = [resources]
  }
}

resource "digitalocean_vpc" "this" {
  name        = "${var.name_prefix}-${var.region}"
  region      = var.region
  description = "PathCreators ${var.environment} private network"
  ip_range    = var.vpc_ip_range
}
