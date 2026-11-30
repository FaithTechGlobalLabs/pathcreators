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
    condition     = toset(keys(output.cache)) == toset(["host", "private_host", "port", "password", "uri_private"])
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
    condition     = tolist(output.dns_nameservers) == tolist(["ns1.digitalocean.com", "ns2.digitalocean.com", "ns3.digitalocean.com"])
    error_message = "dns_nameservers output is wrong."
  }

  assert {
    condition     = toset(digitalocean_project_resources.this.resources) == toset([module.kubernetes.cluster_urn, module.dns[0].zone_urn])
    error_message = "The cluster and the zone must be attached to the project."
  }
}

run "staging_defaults" {
  command = plan

  assert {
    condition     = module.kubernetes.registry_integration == false
    error_message = "Staging runs team code: no DOKS registry integration (it would put a pull secret in team namespaces)."
  }

  assert {
    condition     = var.platform_db_trust_cluster == false
    error_message = "Trusting the whole cluster on the platform DB is opt-in (pilot.tfvars), never the default."
  }

  assert {
    condition     = output.cluster_subnet == "10.140.0.0/16" && module.kubernetes.cluster_subnet != "10.244.0.0/16"
    error_message = "DigitalOcean reserves 10.244.0.0/16; staging's pod network must match values-staging.yaml trustedProxyCIDRs."
  }

  assert {
    condition     = var.dns_zone == "staging.pathcreators.faithtech.com" && var.region == "fra1"
    error_message = "Staging zone/region defaults are wrong (D-13)."
  }

  assert {
    condition     = module.registry[0].created == true
    error_message = "Staging owns (creates) the container registry."
  }

  assert {
    condition     = var.kubernetes_ha == false && var.system_pool.node_count == 2 && var.system_pool.size == "s-2vcpu-4gb"
    error_message = "Staging control plane / system pool defaults are wrong."
  }

  assert {
    condition     = var.teams_pool.min_nodes == 1 && var.teams_pool.max_nodes == 3 && var.teams_pool.size == "s-4vcpu-8gb"
    error_message = "Staging teams pool defaults are wrong."
  }
}

# Staging on DigitalOcean without a domain (the sslip.io fallback of
# docs/engineering/staging-on-digitalocean.md): every name prefixed pc-staging, its own registry.
run "pilot_without_domain" {
  command = apply

  variables {
    name_prefix                = "pc-staging"
    project_name               = "pc-staging"
    dns_zone                   = null
    registry_name              = "pathcreators-staging"
    registry_subscription_tier = "basic"
    system_pool_name           = "pc-staging-system"
    teams_pool_name            = "pc-staging-teams"
    teams_postgres             = { size = "db-s-1vcpu-1gb", node_count = 1 }
  }

  assert {
    condition     = length(module.dns) == 0 && output.dns_zone == null && length(output.dns_nameservers) == 0
    error_message = "Without a zone there must be no DNS module and null/empty DNS outputs."
  }

  assert {
    condition     = module.registry[0].created && module.kubernetes.cluster_name == "pc-staging" && output.cluster_name == "pc-staging"
    error_message = "The pilot creates its registry and the pc-staging cluster."
  }

  assert {
    condition     = toset(digitalocean_project_resources.this.resources) == toset([module.kubernetes.cluster_urn])
    error_message = "Without a zone only the cluster is attached to the project."
  }

  assert {
    condition     = digitalocean_project_resources.this.project == module.network.project_id && module.kubernetes.cluster_id != null
    error_message = "The cluster must be attached to the pc-staging project."
  }

  assert {
    condition     = module.kubernetes.system_pool_tag == "pc-staging-system"
    error_message = "The system pool tag (trusted by the DB firewalls) must carry the prefix."
  }
}

# An account whose one registry belongs to another workload: no registry module, no DOKS
# registry integration.
run "without_a_registry" {
  command = plan

  variables {
    registry_enabled = false
  }

  assert {
    condition     = length(module.registry) == 0 && output.registry_name == null && output.registry_endpoint == null
    error_message = "registry_enabled = false must create and read no registry."
  }
}
