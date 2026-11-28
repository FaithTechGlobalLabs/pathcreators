mock_provider "digitalocean" {
  mock_resource "digitalocean_container_registry" {
    defaults = {
      endpoint   = "registry.digitalocean.com/pathcreators"
      server_url = "registry.digitalocean.com"
    }
  }

  mock_data "digitalocean_container_registry" {
    defaults = {
      endpoint   = "registry.digitalocean.com/pathcreators"
      server_url = "registry.digitalocean.com"
    }
  }
}

run "create_true_creates_registry" {
  command = apply

  assert {
    condition     = length(digitalocean_container_registry.this) == 1 && length(data.digitalocean_container_registry.existing) == 0
    error_message = "create = true must create exactly one registry and not read an existing one."
  }

  assert {
    condition     = digitalocean_container_registry.this[0].name == "pathcreators" && digitalocean_container_registry.this[0].subscription_tier_slug == "basic"
    error_message = "Defaults must be name pathcreators, tier basic."
  }

  assert {
    condition     = output.name == "pathcreators" && output.endpoint == "registry.digitalocean.com/pathcreators"
    error_message = "Outputs must expose name and endpoint."
  }
}

run "create_false_reuses_registry" {
  command = apply

  variables {
    create = false
  }

  assert {
    condition     = length(digitalocean_container_registry.this) == 0
    error_message = "create = false must not create a registry."
  }

  assert {
    condition     = length(data.digitalocean_container_registry.existing) == 1
    error_message = "create = false must look the registry up by name."
  }

  assert {
    condition     = output.name == "pathcreators" && output.endpoint == "registry.digitalocean.com/pathcreators" && output.created == false
    error_message = "Outputs must come from the existing registry."
  }
}

run "rejects_invalid_name" {
  command = plan

  variables {
    name = "PathCreators_Registry"
  }

  expect_failures = [var.name]
}

run "rejects_unknown_tier" {
  command = plan

  variables {
    subscription_tier = "enterprise"
  }

  expect_failures = [var.subscription_tier]
}
