# Offline test with mocked providers: no cluster, no DigitalOcean account.
# The real shape on DigitalOcean: with the do-loadbalancer-hostname annotation the
# gateway Service's status carries only the hostname, so the IP must come from the
# DigitalOcean load balancer itself (looked up by the name annotation).
mock_provider "digitalocean" {
  mock_data "digitalocean_loadbalancer" {
    defaults = {
      ip = "203.0.113.10"
    }
  }
}
mock_provider "helm" {}
mock_provider "kubernetes" {}
mock_provider "time" {}
mock_provider "random" {}

variables {
  environment  = "staging"
  cluster_name = "pathcreators-staging"
  vpc_ip_range = "10.110.0.0/20"
  dns_zone     = "staging.pathcreators.faithtech.com"
  platform_db = {
    host           = "db.example.test"
    private_host   = "private-db.example.test"
    port           = 25060
    database       = "pathcreators"
    user           = "pathcreators_app"
    password       = "not/a@secret" # dummy with characters that need URL-encoding
    owner_user     = "doadmin"
    owner_password = "own/er@dummy"
    sslmode        = "require"
  }
  cache_uri_private        = "rediss://default:<dummy>@private-cache.example.test:25061"
  acme_email               = "ops@example.test"
  dns01_digitalocean_token = "test-token-not-real"
}

run "infra_secret_points_at_private_hosts_with_tls" {
  command = apply

  assert {
    condition     = startswith(kubernetes_secret_v1.infra.data["database_url"], "postgresql+asyncpg://pathcreators_app:")
    error_message = "database_url must be an asyncpg URL for the app's least-privilege role"
  }
  assert {
    condition = alltrue([
      startswith(kubernetes_secret_v1.infra.data["database_migrations_url"], "postgresql+asyncpg://doadmin:"),
      strcontains(kubernetes_secret_v1.infra.data["database_migrations_url"], "own%2Fer%40dummy"),
      endswith(kubernetes_secret_v1.infra.data["database_migrations_url"], "@private-db.example.test:25060/pathcreators?ssl=require"),
    ])
    error_message = "database_migrations_url must be the schema owner's private, TLS, URL-encoded URL"
  }
  assert {
    condition     = strcontains(kubernetes_secret_v1.infra.data["database_url"], "@private-db.example.test:25060/pathcreators?ssl=require")
    error_message = "database_url must use the private host and require TLS"
  }
  assert {
    condition     = strcontains(kubernetes_secret_v1.infra.data["database_url"], "not%2Fa%40secret")
    error_message = "the password must be URL-encoded"
  }
  assert {
    condition     = kubernetes_secret_v1.infra.data["redis_url"] == var.cache_uri_private
    error_message = "redis_url must be the cache's private rediss:// URI"
  }
}

run "dns_points_apex_and_wildcard_at_the_gateway_load_balancer" {
  command = apply

  assert {
    condition     = digitalocean_record.apex.value == "203.0.113.10" && digitalocean_record.apex.name == "@"
    error_message = "apex A record must point at the load balancer IP"
  }
  assert {
    condition     = digitalocean_record.wildcard.name == "*" && digitalocean_record.wildcard.value == "203.0.113.10"
    error_message = "wildcard A record must point at the load balancer IP"
  }
  assert {
    condition     = module.addons.cluster_issuer == "letsencrypt"
    error_message = "DigitalOcean environments use the Let's Encrypt DNS-01 issuer"
  }
}

run "load_balancer_lookup_matches_the_service_annotation" {
  command = apply

  assert {
    condition     = data.digitalocean_loadbalancer.gateway.name == "pathcreators-staging-gateway"
    error_message = "The LB is looked up by the name the Service annotation gives it"
  }
}

run "missing_load_balancer_ip_fails_clearly" {
  command = plan

  override_data {
    target = data.digitalocean_loadbalancer.gateway
    values = { ip = "" }
  }

  expect_failures = [digitalocean_record.apex]
}
