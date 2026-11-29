mock_provider "digitalocean" {
  mock_data "digitalocean_kubernetes_versions" {
    defaults = {
      latest_version = "1.36.5-do.0"
    }
  }

  mock_data "digitalocean_container_registry" {
    defaults = {
      endpoint   = "registry.digitalocean.com/pathcreators"
      server_url = "registry.digitalocean.com"
    }
  }

  mock_resource "digitalocean_container_registry" {
    defaults = {
      endpoint   = "registry.digitalocean.com/pathcreators"
      server_url = "registry.digitalocean.com"
    }
  }

  mock_resource "digitalocean_kubernetes_cluster" {
    defaults = {
      endpoint = "https://cluster.k8s.example.invalid"
    }
  }

  mock_resource "digitalocean_database_cluster" {
    defaults = {
      host         = "db-public.example.invalid"
      private_host = "db-private.example.invalid"
      port         = 25060
      user         = "doadmin"
    }
  }
}

run "outputs_for_20_cluster" {
  command = apply

  assert {
    condition     = output.cluster_id == module.kubernetes.cluster_id && output.cluster_name == var.name_prefix
    error_message = "cluster_id/cluster_name outputs are wrong."
  }

  assert {
    condition     = output.cluster_endpoint == "https://cluster.k8s.example.invalid"
    error_message = "cluster_endpoint output is wrong."
  }

  assert {
    condition     = output.region == "fra1" && output.vpc_id == module.network.vpc_id && output.project_id == module.network.project_id
    error_message = "region/vpc_id/project_id outputs are wrong."
  }

  assert {
    condition     = output.registry_name == "pathcreators" && output.registry_endpoint == "registry.digitalocean.com/pathcreators"
    error_message = "registry outputs are wrong."
  }

  assert {
    condition     = toset(keys(output.platform_db)) == toset(["host", "private_host", "port", "database", "user", "password", "owner_user", "owner_password", "sslmode"])
    error_message = "platform_db output has the wrong keys."
  }

  assert {
    condition     = output.platform_db.database == "pathcreators" && output.platform_db.user == "pathcreators_app" && output.platform_db.sslmode == "require" && output.platform_db.port == 25060
    error_message = "platform_db output values are wrong."
  }

  assert {
    condition     = toset(keys(output.teams_db)) == toset(["private_host", "port", "admin_user", "admin_password", "cluster_id"])
    error_message = "teams_db output has the wrong keys."
  }

  assert {
    condition     = output.teams_db.cluster_id != module.databases.platform.cluster_id
    error_message = "teams_db must point at a different cluster than the platform DB."
  }

  assert {
    condition     = toset(keys(output.cache)) == toset(["private_host", "port", "password", "uri_private"])
    error_message = "cache output has the wrong keys."
  }

  assert {
    condition     = startswith(output.cache.uri_private, "rediss://")
    error_message = "cache.uri_private must use rediss://."
  }

  assert {
    condition     = output.dns_zone == var.dns_zone
    error_message = "dns_zone output is wrong."
  }

  assert {
    condition     = output.dns_nameservers == ["ns1.digitalocean.com", "ns2.digitalocean.com", "ns3.digitalocean.com"]
    error_message = "dns_nameservers output is wrong."
  }

  assert {
    condition     = toset(digitalocean_project_resources.this.resources) == toset([module.kubernetes.cluster_urn, module.dns.zone_urn])
    error_message = "The cluster and the zone must be attached to the project."
  }
}

run "production_defaults" {
  command = plan

  assert {
    condition     = var.dns_zone == "pathcreators.faithtech.com" && var.region == "fra1"
    error_message = "Production zone/region defaults are wrong (D-13)."
  }

  assert {
    condition     = module.registry.created == false
    error_message = "Production must reuse staging's registry (one registry per account)."
  }

  assert {
    condition     = var.kubernetes_ha == true
    error_message = "Production must use the HA control plane."
  }

  assert {
    condition     = var.teams_pool.min_nodes == 2 && var.teams_pool.max_nodes == 10
    error_message = "Production teams pool must be sized for D-04 medium (min 2, max 10)."
  }

  assert {
    condition     = var.platform_postgres.node_count == 2 && var.teams_postgres.node_count == 2
    error_message = "Production Postgres clusters must have a standby node."
  }
}
