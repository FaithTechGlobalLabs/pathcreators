# Everything inside a DOKS cluster that `terraform apply` sets up for staging or production:
# the shared cluster add-ons (same module as local staging), the platform namespace, the
# pathcreators-infra Secret built from the managed database outputs, and the DNS records
# that point the zone at the gateway's load balancer.

locals {
  load_balancer_name = "${var.cluster_name}-gateway"

  # Hostname and certificates (tls_mode). Without a DO DNS zone or public_domain the
  # hostname is <a-b-c-d>.sslip.io from the gateway load balancer's IP, which exists only
  # after the first apply creates the gateway Service. That apply uses pending_domain and
  # the local CA; the next one, with gateway_lb_ip set, switches to the real hostname and
  # Let's Encrypt. (The provider has no optional LB lookup, and the LB depends on the
  # hostname, so the IP comes back in as a variable.)
  dns01        = var.tls_mode == "letsencrypt-dns01"
  sslip_domain = var.gateway_lb_ip == null ? null : "${replace(var.gateway_lb_ip, ".", "-")}.sslip.io"
  domain       = local.dns01 ? var.dns_zone : coalesce(var.public_domain, local.sslip_domain, var.pending_domain)
  domain_ready = local.dns01 || var.public_domain != null || local.sslip_domain != null
  issuer_mode = {
    "letsencrypt-dns01"  = "letsencrypt"
    "letsencrypt-http01" = "letsencrypt-http01"
    "self-signed"        = "local-ca"
  }[var.tls_mode]
  certificate_hostnames = var.tls_mode == "letsencrypt-http01" ? concat(
    [local.domain], [for s in var.service_subdomains : "${s}.${local.domain}"],
  ) : []
  # Until the hostname is real, nothing is asked of Let's Encrypt.
  gateway_certificate_issuer = var.tls_mode == "letsencrypt-http01" && !local.domain_ready ? "pathcreators-local-ca" : null

  # The app connects as its least-privilege role; only the migration Job uses the owner.
  platform_db_urls = {
    for k, cred in {
      app   = [var.platform_db.user, var.platform_db.password]
      owner = [var.platform_db.owner_user, var.platform_db.owner_password]
      } : k => format(
      "postgresql+asyncpg://%s:%s@%s:%d/%s?ssl=%s",
      cred[0],
      urlencode(cred[1]),
      var.platform_db.private_host,
      var.platform_db.port,
      var.platform_db.database,
      var.platform_db.sslmode,
    )
  }
}

module "addons" {
  source = "../cluster-addons"

  environment                = var.environment
  issuer_mode                = local.issuer_mode
  acme_email                 = var.acme_email
  acme_server                = var.acme_server
  dns01_digitalocean_token   = local.dns01 ? var.dns01_digitalocean_token : null
  domain                     = local.domain
  certificate_hostnames      = local.certificate_hostnames
  gateway_certificate_issuer = local.gateway_certificate_issuer
  gateway_replicas           = var.gateway_replicas
  proxy_protocol             = true
  gateway_source_cidrs       = [var.vpc_ip_range]
  gateway_service_annotations = merge(
    {
      "service.beta.kubernetes.io/do-loadbalancer-name" = local.load_balancer_name
      # Pinned: DOKS now defaults to REGIONAL_NETWORK (a network LB that passes client IPs
      # through and sends no PROXY header), which the gateway's PROXY-only listeners and its
      # VPC-only NetworkPolicy would refuse.
      "service.beta.kubernetes.io/do-loadbalancer-type" = var.load_balancer_type
    },
    # With the PROXY protocol on, pods that call a public hostname must also go through
    # the LB (cert-manager self-checks, smoke tests); the hostname makes the CCM do that.
    # It also means the Service status carries this hostname, not the LB's IP. Left out
    # while the hostname is still the placeholder.
    local.domain_ready ? { "service.beta.kubernetes.io/do-loadbalancer-hostname" = local.domain } : {},
  )

  # Monitoring: a volume so history survives pod moves, and the go-live receivers.
  prometheus_retention      = var.prometheus_retention
  prometheus_storage_size   = var.prometheus_storage_size
  prometheus_retention_size = var.prometheus_retention_size
  alert_email               = var.alert_email
  alert_slack               = var.alert_slack
}

resource "kubernetes_namespace_v1" "platform" {
  metadata {
    name = var.namespace
    # The platform chart's ServiceMonitor, rules, probes and dashboards live here.
    labels = merge({
      "app.kubernetes.io/part-of"   = "pathcreators"
      "pathcreators.io/environment" = var.environment
    }, module.addons.monitoring_namespace_label)
  }
}

# Mounted by the chart as /run/secrets/<key>. database_migrations_url only reaches the
# migration Job; api, gateway and worker get database_url and redis_url.
# The pods reach the managed databases over the VPC (private hosts) with TLS required.
resource "kubernetes_secret_v1" "infra" {
  metadata {
    name      = "pathcreators-infra"
    namespace = kubernetes_namespace_v1.platform.metadata[0].name
    labels = {
      "app.kubernetes.io/part-of"    = "pathcreators"
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
  data = {
    database_url            = local.platform_db_urls.app
    database_migrations_url = local.platform_db_urls.owner
    redis_url               = var.cache_uri_private
  }
}

# Pulling the platform images. A read-only DOCR credential (it can pull every repository in
# the registry, push none) as a dockerconfigjson Secret in the platform namespaces only.
# DOKS registry integration is off (10-infra), because it copies its secret into every
# namespace, team namespaces included, where any team pod could mount it.
resource "digitalocean_container_registry_docker_credentials" "pull" {
  count = var.registry_name == null ? 0 : 1

  registry_name  = var.registry_name
  write          = false
  expiry_seconds = var.registry_pull_expiry_seconds
}

resource "kubernetes_namespace_v1" "registry_pull" {
  for_each = var.registry_name == null ? toset([]) : toset(var.registry_pull_namespaces)

  metadata {
    name = each.key
    labels = {
      "app.kubernetes.io/part-of"    = "pathcreators"
      "app.kubernetes.io/managed-by" = "terraform"
      "pathcreators.io/environment"  = var.environment
    }
  }
}

resource "kubernetes_secret_v1" "registry_pull" {
  for_each = var.registry_name == null ? toset([]) : toset(concat(
    [kubernetes_namespace_v1.platform.metadata[0].name],
    [for ns in kubernetes_namespace_v1.registry_pull : ns.metadata[0].name],
  ))

  metadata {
    name      = var.registry_pull_secret_name
    namespace = each.key
    labels = {
      "app.kubernetes.io/part-of"    = "pathcreators"
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
  type = "kubernetes.io/dockerconfigjson"
  data = {
    ".dockerconfigjson" = digitalocean_container_registry_docker_credentials.pull[0].docker_credentials
  }
}

# DigitalOcean's cloud controller creates the load balancer asynchronously after the
# gateway Service appears. Give it time on the first apply only, then read the LB's IP
# from the DigitalOcean API: the Service status holds the hostname annotation above, not
# an IP, so it cannot be the source.
resource "time_sleep" "load_balancer" {
  create_duration = var.load_balancer_wait
  triggers        = { name = local.load_balancer_name }
  depends_on      = [module.addons]
}

data "digitalocean_loadbalancer" "gateway" {
  name       = time_sleep.load_balancer.triggers["name"]
  depends_on = [time_sleep.load_balancer]
}

# The app on the apex, every service and team subdomain on the wildcard (DO DNS zone only;
# sslip.io answers by itself, a public_domain's records live wherever that domain is).
resource "digitalocean_record" "apex" {
  count = local.dns01 ? 1 : 0

  domain = var.dns_zone
  type   = "A"
  name   = "@"
  value  = data.digitalocean_loadbalancer.gateway.ip
  ttl    = var.record_ttl

  lifecycle {
    precondition {
      condition     = can(cidrhost("${data.digitalocean_loadbalancer.gateway.ip}/32", 0))
      error_message = "The gateway load balancer has no IPv4 address yet. Wait a minute and run apply again."
    }
  }
}

resource "digitalocean_record" "wildcard" {
  count = local.dns01 ? 1 : 0

  domain = var.dns_zone
  type   = "A"
  name   = "*"
  value  = data.digitalocean_loadbalancer.gateway.ip
  ttl    = var.record_ttl
}

# Without a DNS zone: say what to do after the first apply, and catch a stale gateway_lb_ip.
check "sslip_hostname" {
  assert {
    condition = (
      local.dns01 || var.public_domain != null ||
      data.digitalocean_loadbalancer.gateway.ip == "" ||
      var.gateway_lb_ip == data.digitalocean_loadbalancer.gateway.ip
    )
    error_message = "The gateway load balancer's IP is ${data.digitalocean_loadbalancer.gateway.ip}, but gateway_lb_ip is ${coalesce(var.gateway_lb_ip, "unset")}. Set gateway_lb_ip = \"${data.digitalocean_loadbalancer.gateway.ip}\" and apply again (docs/engineering/staging-on-digitalocean.md)."
  }
}
