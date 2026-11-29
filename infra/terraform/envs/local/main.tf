# Local staging: everything `terraform apply` builds for staging that is not a paid
# DigitalOcean resource, applied to the k3d stand-in (ADR-011). The DOKS cluster, managed
# Postgres x2, managed cache, registry and DNS are in envs/staging/10-infra (validated, not
# applied); here k3d, in-cluster Postgres/Redis and a k3d registry stand in for them.

module "addons" {
  source = "../../modules/cluster-addons"

  environment                         = "local-staging"
  issuer_mode                         = "local-ca"
  domain                              = var.base_domain
  metrics_server_kubelet_insecure_tls = true
  # k3d's load balancer reaches Envoy from the Docker network / pod range; it sends no
  # PROXY protocol header.
  proxy_protocol       = false
  gateway_source_cidrs = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
  https_redirect_port  = var.https_port

  # Monitoring sized for a shared laptop: short retention, no volume, fast scrapes so the
  # demo alerts fire quickly. The ops stub stands in for the go-live receivers (email,
  # Slack) and for Sentry.
  scrape_interval           = "15s"
  prometheus_retention      = "12h"
  prometheus_retention_size = "1GB"
  prometheus_memory_request = "256Mi"
  prometheus_memory_limit   = "1Gi"
  blackbox_insecure_tls     = true # the local CA; DigitalOcean verifies Let's Encrypt certs
  alert_group_wait          = "10s"
  alert_group_interval      = "1m"
  ops_stub_enabled          = true
  alert_webhook_url         = "http://ops-stub.monitoring.svc:8080/alertmanager"
}

# Pods resolve the zone to the Envoy gateway Service, as clients outside resolve it to the
# load balancer. On k3d *.localtest.me means 127.0.0.1, which inside a pod is the pod
# itself; this lets the uptime probes (and any in-cluster caller) go through the real edge.
# On DigitalOcean the LB hostname annotation gives the same effect. k3s imports
# coredns-custom *.override into its Corefile.
locals {
  zone_regex = replace(var.base_domain, ".", "\\.")
}

resource "kubernetes_config_map_v1" "coredns_custom" {
  metadata {
    name      = "coredns-custom"
    namespace = "kube-system"
    labels = {
      "app.kubernetes.io/part-of"    = "pathcreators"
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
  data = {
    "pathcreators-zone.override" = <<-EOT
      rewrite stop {
        name regex (.*\.)?${local.zone_regex}\.$ ${module.addons.gateway_service.name}.${module.addons.gateway_service.namespace}.svc.cluster.local.
        answer auto
      }
    EOT
  }
}

resource "kubernetes_namespace_v1" "platform" {
  metadata {
    name = var.namespace
    # The platform chart's ServiceMonitor, rules, probes and dashboards live here.
    labels = merge({
      "app.kubernetes.io/part-of"   = "pathcreators"
      "pathcreators.io/environment" = "local-staging"
    }, module.addons.monitoring_namespace_label)
  }
}

module "data" {
  source = "../../modules/local-data"

  namespace = kubernetes_namespace_v1.platform.metadata[0].name
}

# database_url (the app's role), database_migrations_url (the schema owner, migration Job
# only) and redis_url, mounted by the chart as /run/secrets/<name> next to the app
# secrets. On DigitalOcean the same Secret is built from the managed database outputs.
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
    database_url            = module.data.database_url
    database_migrations_url = module.data.database_migrations_url
    redis_url               = module.data.redis_url
  }
}

# The stand-in accepts any key; a random one keeps the DSN shaped like a real one.
resource "random_id" "sentry_key" {
  byte_length = 16
}

# Facts only Terraform knows about this environment, handed to the platform chart as
# environment variables (values-local-staging.yaml: environmentConfigMap). Sign-in links
# must carry the k3d gateway's published HTTPS port, which the chart cannot know. On
# DigitalOcean the chart derives the same URL from its domain (https://<zone>).
resource "kubernetes_config_map_v1" "environment" {
  metadata {
    name      = "pathcreators-environment"
    namespace = kubernetes_namespace_v1.platform.metadata[0].name
    labels = {
      "app.kubernetes.io/part-of"    = "pathcreators"
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
  data = {
    PATHCREATORS_AUTH_PUBLIC_BASE_URL = "https://${var.base_domain}:${var.https_port}"
    # Errors go to the in-cluster Sentry stand-in (the ops stub). An env var, so it beats a
    # sentry_dsn secret file; on DigitalOcean the real DSN is the sentry_dsn secret (CD).
    PATHCREATORS_SENTRY_DSN = "http://${random_id.sentry_key.hex}@ops-stub.monitoring.svc:8080/1"
  }
}

# The worker's own credentials (E05.S3): the teams database admin URL and the server's CA,
# mounted into the worker pod alone (chart: worker.secretSources). On DigitalOcean the same
# Secret holds doadmin's URL for the managed teams cluster (GO-LIVE G-11).
resource "kubernetes_secret_v1" "worker" {
  metadata {
    name      = "pathcreators-worker"
    namespace = kubernetes_namespace_v1.platform.metadata[0].name
    labels = {
      "app.kubernetes.io/part-of"    = "pathcreators"
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
  data = {
    teams_database_admin_url = module.data.teams_database_admin_url
    "teams-database-ca.crt"  = module.data.teams_database_ca_pem
  }
}

# The team-namespace chart in cluster mode, once per cluster: the admission policies for team
# namespaces and the orchestrator, and the least-privilege ClusterRoles the worker's
# ServiceAccount (pathcreators-worker) is bound to. Without it the orchestrator refuses to
# build a team namespace. Same as:
#   helm upgrade --install pathcreators-team-policies infra/helm/team-namespace --set mode=cluster
resource "helm_release" "team_policies" {
  name      = "pathcreators-team-policies"
  chart     = "${path.module}/../../../helm/team-namespace"
  namespace = kubernetes_namespace_v1.platform.metadata[0].name
  timeout   = 120

  values = [yamlencode({
    mode = "cluster"
    # Terraform does not notice edits to a local chart's files; this value does.
    chartChecksum = sha256(join("", [for f in sort(fileset("${path.module}/../../../helm/team-namespace", "**")) : filesha256("${path.module}/../../../helm/team-namespace/${f}")]))
    orchestrator = {
      serviceAccount = "pathcreators-worker"
      namespace      = kubernetes_namespace_v1.platform.metadata[0].name
    }
    # What the orchestrator may write next to the Gateway: per-event listeners for
    # *.<event slug>.apps.<zone>, certificates from the local CA (E07.S4).
    listeners = {
      appsDomain = "apps.${var.base_domain}"
      issuers    = [module.addons.cluster_issuer]
    }
  })]
}
