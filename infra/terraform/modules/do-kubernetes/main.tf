locals {
  system_pool_tag = "${var.name}-system"
}

data "digitalocean_kubernetes_versions" "this" {
  version_prefix = var.version_prefix
}

resource "digitalocean_kubernetes_cluster" "this" {
  name     = var.name
  region   = var.region
  version  = data.digitalocean_kubernetes_versions.this.latest_version
  vpc_uuid = var.vpc_uuid

  ha            = var.ha
  auto_upgrade  = var.auto_upgrade
  surge_upgrade = var.surge_upgrade

  # DOKS integration copies a DOCR pull secret into EVERY namespace, team namespaces too,
  # where a team pod could mount it. Environments that run team code turn it off and create
  # a read-only pull secret in the platform namespaces only (do-platform-cluster).
  registry_integration = coalesce(var.registry_integration, var.registry_name != null)

  # Fixed pod and service ranges, so the chart's trusted-proxy CIDR and NetworkPolicies
  # can name them (VPC-native clusters; must not overlap the VPC).
  cluster_subnet = var.cluster_subnet
  service_subnet = var.service_subnet

  tags = var.tags

  # The Kubernetes API answers only these addresses (CD runners, operators). Empty list:
  # firewall off, API open to the internet but still authenticated.
  dynamic "control_plane_firewall" {
    for_each = length(var.control_plane_allowed_cidrs) > 0 ? [1] : []
    content {
      enabled           = true
      allowed_addresses = var.control_plane_allowed_cidrs
    }
  }

  maintenance_policy {
    day        = var.maintenance_day
    start_time = var.maintenance_start_time
  }

  node_pool {
    name       = var.system_pool_name
    size       = var.system_pool.size
    node_count = var.system_pool.node_count
    auto_scale = false
    # The system tag is what the platform database and cache firewalls trust, so team
    # workloads on the teams pool cannot reach them.
    tags = concat(var.tags, [local.system_pool_tag])

    labels = {
      (var.pool_label_key) = "system"
    }
  }

  lifecycle {
    precondition {
      condition     = data.digitalocean_kubernetes_versions.this.latest_version != ""
      error_message = "No DOKS version matches version_prefix \"${var.version_prefix}\". List valid versions with the digitalocean_kubernetes_versions data source and update the prefix."
    }

    # auto_upgrade moves the patch version; the data source would otherwise show a
    # diff whenever DigitalOcean publishes a newer patch than the cluster runs.
    ignore_changes = [version]
  }
}

resource "digitalocean_kubernetes_node_pool" "teams" {
  cluster_id = digitalocean_kubernetes_cluster.this.id
  name       = var.teams_pool_name
  size       = var.teams_pool.size
  auto_scale = true
  min_nodes  = var.teams_pool.min_nodes
  max_nodes  = var.teams_pool.max_nodes
  tags       = var.tags

  labels = {
    (var.pool_label_key) = "teams"
  }

  taint {
    key    = var.pool_label_key
    value  = "teams"
    effect = "NoSchedule"
  }
}
