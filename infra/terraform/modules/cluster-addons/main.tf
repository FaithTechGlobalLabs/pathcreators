# Cluster add-ons shared by every Kubernetes environment: Envoy Gateway with the shared
# Gateway (Gateway API, ADR-012), cert-manager (ClusterIssuer + the listeners' wildcard
# certificates), metrics-server and monitoring (monitoring.tf). Used by envs/local (k3d)
# and envs/*/20-cluster (DOKS), so local staging runs the same charts, versions and values
# as DigitalOcean.

locals {
  chart_checksums = {
    for c in ["cluster-issuers", "platform-gateway", "observability"] :
    c => sha256(join("", [for f in sort(fileset("${path.module}/charts/${c}", "**")) : filesha256("${path.module}/charts/${c}/${f}")]))
  }
  cluster_issuers_chart_checksum  = local.chart_checksums["cluster-issuers"]
  platform_gateway_chart_checksum = local.chart_checksums["platform-gateway"]
  observability_chart_checksum    = local.chart_checksums["observability"]

  # Namespaces that may add monitoring objects (monitoring.tf). Output for the platform
  # namespace, which the environment roots create.
  monitoring_namespace_label = { "pathcreators.io/monitoring" = "platform" }

  labels = {
    "app.kubernetes.io/part-of"    = "pathcreators"
    "app.kubernetes.io/managed-by" = "terraform"
    "pathcreators.io/environment"  = var.environment
  }
  cluster_issuer = var.issuer_mode == "local-ca" ? "pathcreators-local-ca" : "letsencrypt"
  http01         = var.issuer_mode == "letsencrypt-http01"
  # HTTP-01 cannot issue wildcards: team apps (*.apps.<domain>, per-event listeners) get
  # certificates from the local CA in that mode.
  apps_cluster_issuer = local.http01 ? "pathcreators-local-ca" : local.cluster_issuer
  gateway_issuer      = coalesce(var.gateway_certificate_issuer, local.cluster_issuer)
  dns01_secret        = "digitalocean-dns"
  gateway_namespace   = "pathcreators-gateway"
  gateway_name        = "pathcreators"
  gateway_service     = "pathcreators-gateway"
  service_annotations = merge(
    var.gateway_service_annotations,
    var.proxy_protocol ? { "service.beta.kubernetes.io/do-loadbalancer-enable-proxy-protocol" = "true" } : {},
  )
}

resource "kubernetes_namespace_v1" "envoy_gateway" {
  metadata {
    name   = "envoy-gateway-system"
    labels = merge(local.labels, local.monitoring_namespace_label) # Envoy PodMonitor lives here
  }
}

resource "kubernetes_namespace_v1" "gateway" {
  metadata {
    name   = local.gateway_namespace
    labels = local.labels
  }
}

resource "kubernetes_namespace_v1" "cert_manager" {
  metadata {
    name   = "cert-manager"
    labels = local.labels
  }
}

# The Envoy Gateway controller and the Gateway API CRDs (standard channel), pinned.
resource "helm_release" "envoy_gateway" {
  name       = "envoy-gateway"
  repository = "oci://docker.io/envoyproxy"
  chart      = "gateway-helm"
  version    = var.envoy_gateway_chart_version
  namespace  = kubernetes_namespace_v1.envoy_gateway.metadata[0].name
  timeout    = 600

  values = [yamlencode({
    deployment = { pod = { nodeSelector = var.system_node_selector } }
    certgen    = { job = { nodeSelector = var.system_node_selector } }
  })]
}

resource "helm_release" "cert_manager" {
  name       = "cert-manager"
  repository = "https://charts.jetstack.io"
  chart      = "cert-manager"
  version    = var.cert_manager_chart_version
  namespace  = kubernetes_namespace_v1.cert_manager.metadata[0].name
  timeout    = 600

  values = [yamlencode(merge({
    crds         = { enabled = true }
    nodeSelector = var.system_node_selector
    webhook      = { nodeSelector = var.system_node_selector }
    cainjector   = { nodeSelector = var.system_node_selector }
    startupapicheck = {
      nodeSelector = var.system_node_selector
    }
    # DNS-01 self-checks ask public resolvers, not the cluster's DNS.
    extraArgs = var.issuer_mode == "letsencrypt" ? [
      "--dns01-recursive-nameservers-only",
      "--dns01-recursive-nameservers=1.1.1.1:53,8.8.8.8:53",
    ] : []
    },
    # HTTP-01 through the Gateway: cert-manager creates a temporary HTTPRoute on its port-80
    # listener. Needs the Gateway API CRDs at start-up (Envoy Gateway installs them first).
    local.http01 ? { config = { gatewayAPI = { enabled = true } } } : {},
  ))]

  depends_on = [helm_release.envoy_gateway]
}

resource "helm_release" "metrics_server" {
  name       = "metrics-server"
  repository = "https://kubernetes-sigs.github.io/metrics-server/"
  chart      = "metrics-server"
  version    = var.metrics_server_chart_version
  namespace  = "kube-system"
  timeout    = 300

  values = [yamlencode({
    nodeSelector = var.system_node_selector
    args         = var.metrics_server_kubelet_insecure_tls ? ["--kubelet-insecure-tls"] : []
  })]
}

# Token for cert-manager's DigitalOcean DNS-01 solver (letsencrypt mode only).
resource "kubernetes_secret_v1" "dns01" {
  count = var.issuer_mode == "letsencrypt" ? 1 : 0

  metadata {
    name      = local.dns01_secret
    namespace = kubernetes_namespace_v1.cert_manager.metadata[0].name
    labels    = local.labels
  }
  data = {
    "access-token" = var.dns01_digitalocean_token
  }

  lifecycle {
    precondition {
      condition     = var.dns01_digitalocean_token != null && var.dns01_digitalocean_token != ""
      error_message = "letsencrypt mode needs dns01_digitalocean_token (TF_VAR_dns01_digitalocean_token from .secrets/digitalocean_dns_token)."
    }
    precondition {
      # Optional: Let's Encrypt no longer sends expiry mail, so the account needs no contact.
      condition     = var.acme_email == "" || can(regex("^[^@\\s]+@[^@\\s]+$", var.acme_email))
      error_message = "acme_email must be empty or an email address."
    }
  }
}

# ClusterIssuers live in a small local chart so Terraform can plan them before the
# cert-manager CRDs exist (kubernetes_manifest cannot).
resource "helm_release" "cluster_issuers" {
  name      = "pathcreators-cluster-issuers"
  chart     = "${path.module}/charts/cluster-issuers"
  namespace = kubernetes_namespace_v1.cert_manager.metadata[0].name

  values = [yamlencode({
    # Terraform does not notice edits to a local chart's files; this value does.
    chartChecksum = local.cluster_issuers_chart_checksum
    mode          = var.issuer_mode
    localCA = {
      name       = "pathcreators-local-ca"
      secretName = "pathcreators-local-ca"
      commonName = "PathCreators ${var.environment} CA"
    }
    letsencrypt = {
      name            = "letsencrypt"
      server          = var.acme_server
      email           = var.acme_email
      tokenSecretName = local.dns01_secret
      tokenSecretKey  = "access-token"
      # HTTP-01 mode: the solver's temporary HTTPRoute attaches to the Gateway's port-80
      # listener, which accepts routes from the Gateway's own namespace, where the
      # platform Certificate lives.
      gatewayRef = {
        name        = local.gateway_name
        namespace   = local.gateway_namespace
        sectionName = "http"
      }
    }
  })]

  lifecycle {
    precondition {
      condition     = var.acme_email == "" || can(regex("^[^@\\s]+@[^@\\s]+$", var.acme_email))
      error_message = "acme_email must be empty or an email address."
    }
  }

  depends_on = [helm_release.cert_manager, kubernetes_secret_v1.dns01]
}

# The shared Gateway: EnvoyProxy (LB Service, replicas), GatewayClass, the Gateway with its
# listeners and wildcard certificates, the client traffic policy, the HTTP->HTTPS redirect
# and the NetworkPolicy that admits only the load balancer. A local chart, so it can be
# planned before the CRDs exist. Apps attach HTTPRoutes to its listeners.
resource "helm_release" "platform_gateway" {
  name      = "pathcreators-platform-gateway"
  chart     = "${path.module}/charts/platform-gateway"
  namespace = kubernetes_namespace_v1.gateway.metadata[0].name
  timeout   = 600

  values = [yamlencode({
    # Terraform does not notice edits to a local chart's files; this value does.
    chartChecksum      = local.platform_gateway_chart_checksum
    environment        = var.environment
    domain             = var.domain
    clusterIssuer      = local.gateway_issuer
    appsClusterIssuer  = local.apps_cluster_issuer
    certificateNames   = var.certificate_hostnames
    gatewayName        = local.gateway_name
    proxyNamespace     = kubernetes_namespace_v1.envoy_gateway.metadata[0].name
    serviceName        = local.gateway_service
    serviceAnnotations = local.service_annotations
    replicas           = var.gateway_replicas
    nodeSelector       = var.system_node_selector
    proxyProtocol      = var.proxy_protocol
    sourceCIDRs        = var.gateway_source_cidrs
    httpsRedirectPort  = var.https_redirect_port
  })]

  lifecycle {
    precondition {
      condition     = !local.http01 || length(var.certificate_hostnames) > 0
      error_message = "letsencrypt-http01 cannot issue wildcards: set certificate_hostnames (e.g. [<domain>, gateway.<domain>])."
    }
    precondition {
      condition     = alltrue([for h in var.certificate_hostnames : !startswith(h, "*.")]) || !local.http01
      error_message = "certificate_hostnames cannot contain wildcards in letsencrypt-http01 mode."
    }
  }

  depends_on = [helm_release.envoy_gateway, helm_release.cluster_issuers]
}
