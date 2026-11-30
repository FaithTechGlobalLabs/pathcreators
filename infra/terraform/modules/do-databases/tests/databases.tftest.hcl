mock_provider "digitalocean" {
  mock_resource "digitalocean_database_cluster" {
    defaults = {
      host         = "db-public.example.invalid"
      private_host = "db-private.example.invalid"
      port         = 25060
      user         = "doadmin"
    }
  }
}

variables {
  name_prefix           = "pathcreators-test"
  region                = "fra1"
  vpc_uuid              = "00000000-0000-0000-0000-000000000001"
  project_id            = "00000000-0000-0000-0000-0000000000aa"
  kubernetes_cluster_id = "00000000-0000-0000-0000-0000000000cc"
  platform_trusted_tag  = "pathcreators-test-system"
  tags                  = ["pathcreators", "env:staging"]
  platform_postgres = {
    size       = "db-s-1vcpu-2gb"
    node_count = 1
  }
  teams_postgres = {
    size       = "db-s-1vcpu-2gb"
    node_count = 1
  }
  cache = {
    size       = "db-s-1vcpu-1gb"
    node_count = 1
  }
}

run "two_distinct_postgres_clusters" {
  command = apply

  assert {
    condition     = digitalocean_database_cluster.platform.engine == "pg" && digitalocean_database_cluster.teams.engine == "pg"
    error_message = "Platform and teams clusters must both be Postgres."
  }

  assert {
    condition     = digitalocean_database_cluster.platform.version == "16" && digitalocean_database_cluster.teams.version == "16"
    error_message = "Postgres major version must default to 16."
  }

  assert {
    condition     = digitalocean_database_cluster.platform.id != digitalocean_database_cluster.teams.id
    error_message = "Platform and teams clusters must be distinct clusters."
  }

  assert {
    condition     = digitalocean_database_cluster.platform.name == "pathcreators-test-platform" && digitalocean_database_cluster.teams.name == "pathcreators-test-teams"
    error_message = "Cluster names must be <prefix>-platform and <prefix>-teams."
  }

  assert {
    condition = alltrue([
      for c in [digitalocean_database_cluster.platform, digitalocean_database_cluster.teams, digitalocean_database_cluster.cache] :
      c.private_network_uuid == var.vpc_uuid && c.project_id == var.project_id && c.region == "fra1"
    ])
    error_message = "Every cluster must be in the VPC, the project and the region."
  }

  assert {
    condition = alltrue([
      for c in [digitalocean_database_cluster.platform, digitalocean_database_cluster.teams, digitalocean_database_cluster.cache] :
      length(c.maintenance_window) == 1 && toset(c.tags) == toset(["pathcreators", "env:staging"])
    ])
    error_message = "Every cluster must have a maintenance window and the standard tags."
  }
}

run "platform_database_and_user" {
  command = apply

  assert {
    condition     = digitalocean_database_db.platform.cluster_id == digitalocean_database_cluster.platform.id && digitalocean_database_db.platform.name == "pathcreators"
    error_message = "Database pathcreators must be created on the platform cluster."
  }

  assert {
    condition     = digitalocean_database_user.platform.cluster_id == digitalocean_database_cluster.platform.id && digitalocean_database_user.platform.name == "pathcreators_app"
    error_message = "The app role pathcreators_app must be created on the platform cluster."
  }
}

run "firewalls_keep_the_teams_pool_out_of_platform_data" {
  command = apply

  assert {
    condition     = digitalocean_database_firewall.platform.cluster_id == digitalocean_database_cluster.platform.id
    error_message = "Platform firewall must target the platform cluster."
  }

  assert {
    condition     = digitalocean_database_firewall.teams.cluster_id == digitalocean_database_cluster.teams.id
    error_message = "Teams firewall must target the teams cluster."
  }

  assert {
    condition     = digitalocean_database_firewall.cache.cluster_id == digitalocean_database_cluster.cache.id
    error_message = "Cache firewall must target the cache cluster."
  }

  assert {
    condition = alltrue([
      for fw in [digitalocean_database_firewall.platform, digitalocean_database_firewall.cache] :
      length(fw.rule) == 1 && alltrue([for r in fw.rule : r.type == "tag" && r.value == var.platform_trusted_tag])
    ])
    error_message = "Platform DB and cache must trust only the system-pool tag (not the whole cluster)."
  }

  assert {
    condition = (
      length(digitalocean_database_firewall.teams.rule) == 1 &&
      alltrue([for r in digitalocean_database_firewall.teams.rule : r.type == "k8s" && r.value == var.kubernetes_cluster_id])
    )
    error_message = "Teams DB must trust the DOKS cluster (rule type k8s)."
  }
}

run "cache_is_valkey_over_tls" {
  command = apply

  assert {
    condition     = digitalocean_database_cluster.cache.engine == "valkey" && digitalocean_database_cluster.cache.version == "8"
    error_message = "Cache must be Valkey 8 (DigitalOcean's Redis replacement)."
  }

  assert {
    condition     = digitalocean_database_cluster.cache.eviction_policy == "volatile_lru"
    error_message = "Cache eviction policy must default to volatile_lru."
  }

  assert {
    # Passwords are generated by the mock provider at runtime.
    condition     = output.cache.password != "" && output.cache.uri_private == format("rediss://doadmin:%s@db-private.example.invalid:25060", urlencode(output.cache.password))
    error_message = "Cache private URI must be rediss://<user>:<password>@<private_host>:<port>."
  }
}

run "output_shapes" {
  command = apply

  assert {
    condition     = toset(keys(output.platform)) == toset(["cluster_id", "host", "private_host", "port", "database", "user", "password", "owner_user", "owner_password", "sslmode"])
    error_message = "platform output has the wrong keys."
  }

  assert {
    condition     = output.platform.sslmode == "require" && output.platform.database == "pathcreators" && output.platform.user == "pathcreators_app"
    error_message = "platform output values are wrong."
  }

  assert {
    condition     = output.platform.private_host == "db-private.example.invalid" && output.platform.port == 25060
    error_message = "platform output must expose the private host and port."
  }

  assert {
    condition     = toset(keys(output.teams)) == toset(["cluster_id", "private_host", "port", "admin_user", "admin_password"])
    error_message = "teams output has the wrong keys."
  }

  assert {
    condition     = output.teams.cluster_id == digitalocean_database_cluster.teams.id && output.teams.admin_user == "doadmin"
    error_message = "teams output must expose the teams cluster admin."
  }

  assert {
    condition     = toset(keys(output.cache)) == toset(["cluster_id", "host", "private_host", "port", "password", "uri_private"])
    error_message = "cache output has the wrong keys."
  }
}

run "additional_trusted_sources_are_appended" {
  command = plan

  variables {
    additional_trusted_sources = [{ type = "ip_addr", value = "203.0.113.10" }]
  }

  assert {
    condition     = length(digitalocean_database_firewall.platform.rule) == 2
    error_message = "Extra trusted sources must be added next to the steady-state rule."
  }
}

run "rejects_redis_engine" {
  command = plan

  variables {
    cache_engine = "redis"
  }

  expect_failures = [var.cache_engine]
}

run "rejects_bad_trusted_source_type" {
  command = plan

  variables {
    additional_trusted_sources = [{ type = "anywhere", value = "0.0.0.0/0" }]
  }

  expect_failures = [var.additional_trusted_sources]
}

# VPC-native clusters: pods reach the VPC with pod IPs, so the platform DB and cache also
# trust the cluster (staging, docs/engineering/staging-on-digitalocean.md).
run "platform_can_trust_the_cluster" {
  command = plan

  variables {
    platform_trust_cluster = true
  }

  assert {
    condition = alltrue([
      for fw in [digitalocean_database_firewall.platform, digitalocean_database_firewall.cache] :
      length([for r in fw.rule : r if r.type == "k8s" && r.value == var.kubernetes_cluster_id]) == 1 &&
      length([for r in fw.rule : r if r.type == "tag" && r.value == var.platform_trusted_tag]) == 1
    ])
    error_message = "platform_trust_cluster adds the cluster rule and keeps the system-pool tag"
  }
}
