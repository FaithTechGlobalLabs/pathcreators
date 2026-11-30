mock_provider "digitalocean" {
  mock_data "digitalocean_kubernetes_versions" {
    defaults = {
      latest_version = "1.36.5-do.0"
      valid_versions = ["1.36.5-do.0", "1.36.4-do.0"]
    }
  }
}

variables {
  name           = "pathcreators-test"
  region         = "fra1"
  vpc_uuid       = "00000000-0000-0000-0000-000000000001"
  version_prefix = "1.36."
  registry_name  = "pathcreators"
  tags           = ["pathcreators", "env:staging"]
  system_pool = {
    size       = "s-2vcpu-4gb"
    node_count = 2
  }
  teams_pool = {
    size      = "s-4vcpu-8gb"
    min_nodes = 1
    max_nodes = 3
  }
}

run "cluster_settings" {
  command = apply

  assert {
    condition     = digitalocean_kubernetes_cluster.this.version == "1.36.5-do.0"
    error_message = "Cluster version must come from the digitalocean_kubernetes_versions data source."
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.vpc_uuid == var.vpc_uuid
    error_message = "Cluster must run in the given VPC."
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.ha == false
    error_message = "HA control plane must default to false."
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.auto_upgrade == true
    error_message = "auto_upgrade must default to true."
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.maintenance_policy[0].day == "sunday" && digitalocean_kubernetes_cluster.this.maintenance_policy[0].start_time == "03:00"
    error_message = "Maintenance window must be set."
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.registry_integration == true
    error_message = "Registry integration must be on when a registry name is given."
  }

  assert {
    condition     = toset(digitalocean_kubernetes_cluster.this.tags) == toset(["pathcreators", "env:staging"])
    error_message = "Cluster must carry the pathcreators and env tags."
  }
}

run "system_pool_is_fixed_and_labelled" {
  command = apply

  assert {
    condition     = digitalocean_kubernetes_cluster.this.node_pool[0].name == "system"
    error_message = "Default node pool must be named system."
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.node_pool[0].size == "s-2vcpu-4gb" && digitalocean_kubernetes_cluster.this.node_pool[0].node_count == 2
    error_message = "System pool size/count must follow var.system_pool."
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.node_pool[0].auto_scale == false
    error_message = "System pool must not autoscale."
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.node_pool[0].labels["pathcreators.io/pool"] == "system"
    error_message = "System pool must be labelled pathcreators.io/pool=system."
  }

  assert {
    condition     = length(digitalocean_kubernetes_cluster.this.node_pool[0].taint) == 0
    error_message = "System pool must not be tainted."
  }
}

run "teams_pool_autoscales_with_label_and_taint" {
  command = apply

  assert {
    condition     = digitalocean_kubernetes_node_pool.teams.cluster_id == digitalocean_kubernetes_cluster.this.id
    error_message = "Teams pool must belong to the cluster."
  }

  assert {
    condition     = digitalocean_kubernetes_node_pool.teams.auto_scale == true
    error_message = "Teams pool must autoscale."
  }

  assert {
    condition     = digitalocean_kubernetes_node_pool.teams.min_nodes == 1 && digitalocean_kubernetes_node_pool.teams.max_nodes == 3
    error_message = "Teams pool autoscale bounds must follow var.teams_pool."
  }

  assert {
    condition     = digitalocean_kubernetes_node_pool.teams.size == "s-4vcpu-8gb"
    error_message = "Teams pool droplet size must follow var.teams_pool."
  }

  assert {
    condition     = digitalocean_kubernetes_node_pool.teams.labels["pathcreators.io/pool"] == "teams"
    error_message = "Teams pool must be labelled pathcreators.io/pool=teams."
  }

  assert {
    condition = length(digitalocean_kubernetes_node_pool.teams.taint) == 1 && alltrue([
      for t in digitalocean_kubernetes_node_pool.teams.taint :
      t.key == "pathcreators.io/pool" && t.value == "teams" && t.effect == "NoSchedule"
    ])
    error_message = "Teams pool must be tainted pathcreators.io/pool=teams:NoSchedule."
  }

  assert {
    condition     = output.teams_pool_id == digitalocean_kubernetes_node_pool.teams.id
    error_message = "teams_pool_id output must expose the teams pool."
  }
}

run "no_registry_disables_integration" {
  command = plan

  variables {
    registry_name = null
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.registry_integration == false
    error_message = "Registry integration must be off when no registry name is given."
  }
}

run "ha_can_be_enabled" {
  command = plan

  variables {
    ha = true
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.ha == true
    error_message = "ha variable must reach the cluster."
  }
}

run "rejects_scale_to_zero" {
  command = plan

  variables {
    teams_pool = {
      size      = "s-4vcpu-8gb"
      min_nodes = 0
      max_nodes = 3
    }
  }

  expect_failures = [var.teams_pool]
}

run "rejects_bad_version_prefix" {
  command = plan

  variables {
    version_prefix = "1.36"
  }

  expect_failures = [var.version_prefix]
}

run "only_the_system_pool_carries_the_system_tag" {
  command = apply

  assert {
    condition     = contains(digitalocean_kubernetes_cluster.this.node_pool[0].tags, "pathcreators-test-system")
    error_message = "System pool droplets must carry the tag the platform DB firewall trusts."
  }
  assert {
    condition     = !contains(digitalocean_kubernetes_node_pool.teams.tags, "pathcreators-test-system")
    error_message = "Teams pool droplets must not carry the system tag."
  }
  assert {
    condition     = output.system_pool_tag == "pathcreators-test-system"
    error_message = "system_pool_tag output must name the tag."
  }
}

run "control_plane_firewall_off_by_default" {
  command = apply

  assert {
    condition     = length(digitalocean_kubernetes_cluster.this.control_plane_firewall) == 0
    error_message = "No allowed CIDRs means no control plane firewall."
  }
}

run "control_plane_firewall_allows_only_listed_cidrs" {
  command = apply

  variables {
    control_plane_allowed_cidrs = ["198.51.100.0/24", "203.0.113.7/32"]
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.control_plane_firewall[0].enabled
    error_message = "Firewall must be enabled when CIDRs are given."
  }
  assert {
    condition     = toset(digitalocean_kubernetes_cluster.this.control_plane_firewall[0].allowed_addresses) == toset(["198.51.100.0/24", "203.0.113.7/32"])
    error_message = "Firewall must allow exactly the listed CIDRs."
  }
}

run "rejects_bad_control_plane_cidr" {
  command = plan

  variables {
    control_plane_allowed_cidrs = ["not-a-cidr"]
  }

  expect_failures = [var.control_plane_allowed_cidrs]
}

run "registry_integration_can_be_turned_off_with_a_registry" {
  command = plan

  variables {
    registry_integration = false
  }

  assert {
    condition     = digitalocean_kubernetes_cluster.this.registry_integration == false
    error_message = "registry_integration = false must win over a registry name (no pull secret in team namespaces)."
  }
}
