# Offline: production refuses to hand the full-access Terraform token to cert-manager.
mock_provider "digitalocean" {}
mock_provider "helm" {}
mock_provider "kubernetes" {}
mock_provider "time" {}

override_data {
  target = data.terraform_remote_state.infra
  values = {
    outputs = {
      cluster_name = "pathcreators-production"
      dns_zone     = "pathcreators.example.org"
      vpc_ip_range = "10.120.0.0/20"
      platform_db = {
        host           = "db.example.test"
        private_host   = "private-db.example.test"
        port           = 25060
        database       = "pathcreators"
        user           = "pathcreators_app"
        password       = "dummy"
        owner_user     = "doadmin"
        owner_password = "dummy"
        sslmode        = "require"
      }
      cache = { uri_private = "rediss://default:dummy@private-cache.example.test:25061" }
    }
  }
}

override_data {
  target = data.digitalocean_kubernetes_cluster.this
  values = {
    endpoint    = "https://cluster.example.test"
    kube_config = [{ token = "dummy", cluster_ca_certificate = "ZHVtbXk=" }]
  }
}

variables {
  acme_email                = "ops@example.test"
  alert_slack_webhook_url   = "https://hooks.example.test/dummy"
  alert_slack_channel       = "#oncall"
  digitalocean_token_sha256 = sha256("provider-token-dummy")
}

run "the_provider_token_is_refused_for_dns01" {
  command = plan

  variables {
    dns01_digitalocean_token  = "provider-token-dummy"
    digitalocean_token_sha256 = sha256("provider-token-dummy")
  }

  expect_failures = [terraform_data.dns01_token_is_scoped]
}

run "a_different_scoped_token_passes" {
  command = plan

  variables {
    dns01_digitalocean_token  = "scoped-dns-token-dummy"
    digitalocean_token_sha256 = sha256("provider-token-dummy")
  }
}

run "the_hash_must_look_like_a_sha256" {
  command = plan

  variables {
    dns01_digitalocean_token  = "scoped-dns-token-dummy"
    digitalocean_token_sha256 = "not-a-hash"
  }

  expect_failures = [var.digitalocean_token_sha256]
}
