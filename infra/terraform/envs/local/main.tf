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
}

resource "kubernetes_namespace_v1" "platform" {
  metadata {
    name = var.namespace
    labels = {
      "app.kubernetes.io/part-of"   = "pathcreators"
      "pathcreators.io/environment" = "local-staging"
    }
  }
}

module "data" {
  source = "../../modules/local-data"

  namespace = kubernetes_namespace_v1.platform.metadata[0].name
}

# database_url and redis_url, mounted by the chart as /run/secrets/<name> next to the app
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
    database_url = module.data.database_url
    redis_url    = module.data.redis_url
  }
}
