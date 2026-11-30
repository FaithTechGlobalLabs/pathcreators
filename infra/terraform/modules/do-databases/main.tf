# Backups: DigitalOcean Managed PostgreSQL takes a full backup daily and keeps WAL
# for point-in-time recovery over the last 7 days. Nothing to configure here;
# restores create a new cluster (backup_restore block or the control panel).

locals {
  # Platform DB and cache: only system-pool droplets (tag), so team workloads, which run
  # on the tainted teams pool, cannot open a connection even with leaked credentials.
  #
  # On a VPC-native cluster pods reach the VPC with their own pod IPs, not the node's, so a
  # tag rule matches only host-network pods. platform_trust_cluster adds the cluster rule
  # (pods included, team pods too): team pods are then kept away from the platform DB and
  # cache by the team namespaces' egress NetworkPolicy (no private ranges but the teams DB)
  # and by never holding their credentials.
  platform_sources = concat(
    [{ type = "tag", value = var.platform_trusted_tag }],
    var.platform_trust_cluster ? [{ type = "k8s", value = var.kubernetes_cluster_id }] : [],
    var.additional_trusted_sources,
  )
  # Teams DB: the whole cluster (team apps on the teams pool, the orchestrator on system).
  teams_sources = concat(
    [{ type = "k8s", value = var.kubernetes_cluster_id }],
    var.additional_trusted_sources,
  )
}

# --- Platform Postgres --------------------------------------------------------

resource "digitalocean_database_cluster" "platform" {
  name                 = "${var.name_prefix}-platform"
  engine               = "pg"
  version              = var.postgres_version
  size                 = var.platform_postgres.size
  node_count           = var.platform_postgres.node_count
  region               = var.region
  private_network_uuid = var.vpc_uuid
  project_id           = var.project_id
  tags                 = var.tags

  maintenance_window {
    day  = var.maintenance_day
    hour = var.maintenance_hours.platform
  }
}

resource "digitalocean_database_db" "platform" {
  cluster_id = digitalocean_database_cluster.platform.id
  name       = var.platform_database_name
}

resource "digitalocean_database_user" "platform" {
  cluster_id = digitalocean_database_cluster.platform.id
  name       = var.platform_user_name

  # The API returns an empty settings block for a Postgres user, which the provider would
  # otherwise "remove" on every plan (a no-op update).
  lifecycle {
    ignore_changes = [settings]
  }
}

resource "digitalocean_database_firewall" "platform" {
  cluster_id = digitalocean_database_cluster.platform.id

  dynamic "rule" {
    for_each = local.platform_sources
    content {
      type  = rule.value.type
      value = rule.value.value
    }
  }
}

# --- Teams Postgres -------------------------------------------------------------
# A separate cluster so team workloads cannot exhaust the platform DB; its firewall
# (platform_sources) keeps the teams pool out of the platform DB and cache.
# Per-team databases and roles are created at runtime by the orchestrator.

resource "digitalocean_database_cluster" "teams" {
  name                 = "${var.name_prefix}-teams"
  engine               = "pg"
  version              = var.postgres_version
  size                 = var.teams_postgres.size
  node_count           = var.teams_postgres.node_count
  region               = var.region
  private_network_uuid = var.vpc_uuid
  project_id           = var.project_id
  tags                 = var.tags

  maintenance_window {
    day  = var.maintenance_day
    hour = var.maintenance_hours.teams
  }
}

resource "digitalocean_database_firewall" "teams" {
  cluster_id = digitalocean_database_cluster.teams.id

  dynamic "rule" {
    for_each = local.teams_sources
    content {
      type  = rule.value.type
      value = rule.value.value
    }
  }
}

# --- Cache (Valkey, Redis protocol) --------------------------------------------

resource "digitalocean_database_cluster" "cache" {
  name                 = "${var.name_prefix}-cache"
  engine               = var.cache_engine
  version              = var.cache_version
  size                 = var.cache.size
  node_count           = var.cache.node_count
  region               = var.region
  private_network_uuid = var.vpc_uuid
  project_id           = var.project_id
  eviction_policy      = var.cache_eviction_policy
  tags                 = var.tags

  maintenance_window {
    day  = var.maintenance_day
    hour = var.maintenance_hours.cache
  }
}

resource "digitalocean_database_firewall" "cache" {
  cluster_id = digitalocean_database_cluster.cache.id

  dynamic "rule" {
    for_each = local.platform_sources
    content {
      type  = rule.value.type
      value = rule.value.value
    }
  }
}
