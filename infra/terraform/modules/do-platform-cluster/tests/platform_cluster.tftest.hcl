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
    condition     = digitalocean_record.apex[0].value == "203.0.113.10" && digitalocean_record.apex[0].name == "@"
    error_message = "apex A record must point at the load balancer IP"
  }
  assert {
    condition     = digitalocean_record.wildcard[0].name == "*" && digitalocean_record.wildcard[0].value == "203.0.113.10"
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
    condition     = module.addons.gateway_service_annotations["service.beta.kubernetes.io/do-loadbalancer-type"] == "REGIONAL"
    error_message = "The LB type must be pinned to REGIONAL (PROXY protocol, VPC source); DOKS defaults to a network LB"
  }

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

# --- No DO DNS zone (docs/engineering/staging-on-digitalocean.md) -------------------------

run "http01_first_apply_uses_the_placeholder_and_the_local_ca" {
  command = plan

  # After the first apply the load balancer has an IP (mocked) and the check tells the
  # operator to pass it back in as gateway_lb_ip. A check is a warning, not an error.
  expect_failures = [check.sslip_hostname]

  variables {
    tls_mode                 = "letsencrypt-http01"
    dns_zone                 = null
    acme_email               = ""
    dns01_digitalocean_token = null
  }

  assert {
    condition     = output.domain == "pending.pathcreators.invalid" && output.domain_ready == false
    error_message = "Before the load balancer exists the hostname is the placeholder"
  }
  assert {
    condition     = length(digitalocean_record.apex) == 0 && length(digitalocean_record.wildcard) == 0
    error_message = "No DNS records without a DO DNS zone"
  }
  assert {
    condition     = length(module.addons.apps_cluster_issuer) > 0 && module.addons.apps_cluster_issuer == "pathcreators-local-ca"
    error_message = "Team apps use the local CA in HTTP-01 mode"
  }
  assert {
    condition     = local.gateway_certificate_issuer == "pathcreators-local-ca"
    error_message = "Nothing is asked of Let's Encrypt for the placeholder"
  }
  assert {
    condition     = !contains(keys(module.addons.gateway_service_annotations), "service.beta.kubernetes.io/do-loadbalancer-hostname")
    error_message = "No hostname annotation while the hostname is the placeholder"
  }
}

run "http01_second_apply_switches_to_sslip_and_lets_encrypt" {
  command = plan

  variables {
    tls_mode                 = "letsencrypt-http01"
    dns_zone                 = null
    acme_email               = ""
    dns01_digitalocean_token = null
    gateway_lb_ip            = "203.0.113.10"
  }

  assert {
    condition     = output.domain == "203-0-113-10.sslip.io" && output.domain_ready && output.app_url == "https://203-0-113-10.sslip.io"
    error_message = "The hostname is <lb-ip-dashed>.sslip.io once the load balancer has an IP"
  }
  assert {
    condition     = tolist(local.certificate_hostnames) == tolist(["203-0-113-10.sslip.io", "gateway.203-0-113-10.sslip.io"])
    error_message = "HTTP-01 certificate lists the apex and the AI gateway host"
  }
  assert {
    condition     = local.gateway_certificate_issuer == null && module.addons.cluster_issuer == "letsencrypt"
    error_message = "The platform certificate comes from Let's Encrypt once the hostname is real"
  }
  assert {
    condition     = module.addons.gateway_service_annotations["service.beta.kubernetes.io/do-loadbalancer-hostname"] == "203-0-113-10.sslip.io"
    error_message = "In-cluster callers must go through the load balancer (PROXY protocol)"
  }
}

run "public_domain_skips_the_lookup" {
  command = plan

  variables {
    tls_mode                 = "letsencrypt-http01"
    dns_zone                 = null
    public_domain            = "staging.example.org"
    dns01_digitalocean_token = null
  }

  assert {
    condition     = output.domain == "staging.example.org" && output.domain_ready
    error_message = "public_domain is used as is"
  }
}

run "dns01_needs_a_zone" {
  command = plan

  variables {
    dns_zone = null
  }

  expect_failures = [var.dns_zone]
}

run "read_only_pull_secret_only_in_platform_namespaces" {
  command = apply

  variables {
    registry_name            = "pathcreators-staging"
    registry_pull_namespaces = ["pc-staging-mock"]
  }

  assert {
    condition     = digitalocean_container_registry_docker_credentials.pull[0].write == false
    error_message = "The cluster's registry credential must be read-only"
  }
  assert {
    condition     = toset(keys(kubernetes_secret_v1.registry_pull)) == toset(["pathcreators-system", "pc-staging-mock"])
    error_message = "The pull secret goes into the platform namespaces only"
  }
  assert {
    condition     = alltrue([for s in kubernetes_secret_v1.registry_pull : s.type == "kubernetes.io/dockerconfigjson" && s.metadata[0].name == "pathcreators-registry"])
    error_message = "The pull secret must be a dockerconfigjson named pathcreators-registry"
  }
}

run "no_registry_no_pull_secret" {
  command = plan

  assert {
    condition     = length(digitalocean_container_registry_docker_credentials.pull) == 0 && length(kubernetes_secret_v1.registry_pull) == 0
    error_message = "Without registry_name there is no credential and no pull secret"
  }
}

run "team_namespaces_are_refused" {
  command = plan

  variables {
    registry_name            = "pathcreators-staging"
    registry_pull_namespaces = ["team-abc"]
  }

  expect_failures = [var.registry_pull_namespaces]
}
