# Everything inside a DOKS cluster that `terraform apply` sets up for staging or production:
# the shared cluster add-ons (same module as local staging), the platform namespace, the
# pathcreators-infra Secret built from the managed database outputs, and the DNS records
# that point the zone at the gateway's load balancer.

locals {
  load_balancer_name = "${var.cluster_name}-gateway"
}

module "addons" {
  source = "../cluster-addons"

  environment              = var.environment
  issuer_mode              = "letsencrypt"
  acme_email               = var.acme_email
  acme_server              = var.acme_server
  dns01_digitalocean_token = var.dns01_digitalocean_token
  domain                   = var.dns_zone
  gateway_replicas         = var.gateway_replicas
  proxy_protocol           = true
  gateway_source_cidrs     = [var.vpc_ip_range]
  gateway_service_annotations = {
    "service.beta.kubernetes.io/do-loadbalancer-name" = local.load_balancer_name
    # With the PROXY protocol on, pods that call a public hostname must also go through
    # the LB (cert-manager self-checks, smoke tests); the hostname makes the CCM do that.
    # It also means the Service status carries this hostname, not the LB's IP.
    "service.beta.kubernetes.io/do-loadbalancer-hostname" = var.dns_zone
  }
}

resource "kubernetes_namespace_v1" "platform" {
  metadata {
    name = var.namespace
    labels = {
      "app.kubernetes.io/part-of"   = "pathcreators"
      "pathcreators.io/environment" = var.environment
    }
  }
}

# Mounted by the chart as /run/secrets/database_url and /run/secrets/redis_url.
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
    database_url = format(
      "postgresql+asyncpg://%s:%s@%s:%d/%s?ssl=%s",
      var.platform_db.user,
      urlencode(var.platform_db.password),
      var.platform_db.private_host,
      var.platform_db.port,
      var.platform_db.database,
      var.platform_db.sslmode,
    )
    redis_url = var.cache_uri_private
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

# The app on the apex, every service and team subdomain on the wildcard.
resource "digitalocean_record" "apex" {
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
  domain = var.dns_zone
  type   = "A"
  name   = "*"
  value  = data.digitalocean_loadbalancer.gateway.ip
  ttl    = var.record_ttl
}
