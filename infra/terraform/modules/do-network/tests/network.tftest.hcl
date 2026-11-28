mock_provider "digitalocean" {}

variables {
  name_prefix  = "pathcreators-staging"
  environment  = "staging"
  region       = "fra1"
  project_name = "PathCreators Staging"
}

run "project_and_vpc" {
  command = apply

  assert {
    condition     = digitalocean_project.this.name == "PathCreators Staging" && digitalocean_project.this.environment == "Staging"
    error_message = "Project name/environment are wrong."
  }

  assert {
    condition     = digitalocean_vpc.this.name == "pathcreators-staging-fra1" && digitalocean_vpc.this.region == "fra1"
    error_message = "VPC must be named <prefix>-<region> in the region."
  }

  assert {
    condition     = output.vpc_id == digitalocean_vpc.this.id && output.project_id == digitalocean_project.this.id
    error_message = "Outputs must expose the VPC and project IDs."
  }
}

run "production_environment" {
  command = plan

  variables {
    environment  = "production"
    project_name = "PathCreators Production"
  }

  assert {
    condition     = digitalocean_project.this.environment == "Production"
    error_message = "Production must map to the Production project environment."
  }
}

run "rejects_unknown_environment" {
  command = plan

  variables {
    environment = "dev"
  }

  expect_failures = [var.environment]
}

run "rejects_bad_cidr" {
  command = plan

  variables {
    vpc_ip_range = "10.300.0.0/20"
  }

  expect_failures = [var.vpc_ip_range]
}
