# Offline: staging warns (a check, not an error) when cert-manager's DNS-01 token is the
# full-access provider token, compared by hash.
mock_provider "digitalocean" {}
mock_provider "helm" {}
mock_provider "kubernetes" {}
mock_provider "time" {}

override_data {
  target = data.terraform_remote_state.infra
  values = {
    outputs = {
      cluster_name  = "pc-staging"
      dns_zone      = "staging.example.org"
      registry_name = "pathcreators-staging"
      vpc_ip_range  = "10.110.0.0/20"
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
  infra_state_backend       = "local"
  infra_state_path          = "/nonexistent/terraform.tfstate"
  tls_mode                  = "letsencrypt-dns01"
  digitalocean_token_sha256 = sha256("provider-token-dummy")
}

run "the_full_access_token_is_flagged" {
  command = plan

  variables {
    dns01_digitalocean_token = "provider-token-dummy"
  }

  expect_failures = [check.dns01_token_is_scoped]
}

run "a_scoped_token_is_quiet" {
  command = plan

  variables {
    dns01_digitalocean_token = "scoped-dns-token-dummy"
  }
}

run "an_unknown_provider_hash_is_flagged_too" {
  command = plan

  variables {
    dns01_digitalocean_token  = "scoped-dns-token-dummy"
    digitalocean_token_sha256 = null
  }

  expect_failures = [check.dns01_token_is_scoped]
}
