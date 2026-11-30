output "cluster_issuer" {
  description = "Name of the ClusterIssuer the Gateway's certificates come from."
  value       = local.cluster_issuer
  depends_on  = [helm_release.cluster_issuers]
}

output "apps_cluster_issuer" {
  description = "ClusterIssuer for team-app certificates (*.apps.<domain> and the per-event listeners): the local CA in letsencrypt-http01 mode, else cluster_issuer."
  value       = local.apps_cluster_issuer
  depends_on  = [helm_release.cluster_issuers]
}

output "gateway" {
  description = "The shared Gateway apps attach HTTPRoutes to (parentRefs), and its listeners."
  value = {
    name      = local.gateway_name
    namespace = local.gateway_namespace
    listeners = {
      apex     = "https-apex"     # <domain>, routes from pathcreators-system only
      services = "https-services" # *.<domain>, routes from pathcreators-system only
      apps     = "https-apps"     # *.apps.<domain>, routes from team namespaces (label pathcreators.io/team-routes=allowed)
    }
  }
  depends_on = [helm_release.platform_gateway]
}

output "gateway_service" {
  description = "Envoy LoadBalancer Service (namespace/name); its load balancer is the DNS target."
  value       = { namespace = helm_release.envoy_gateway.namespace, name = local.gateway_service }
}

output "monitoring" {
  description = "Where the monitoring add-on lives and how to reach it (kubectl port-forward; nothing is public)."
  value = var.monitoring_enabled ? {
    namespace            = local.monitoring_namespace
    grafana_service      = "grafana"
    grafana_admin_secret = local.grafana_admin_secret
    prometheus_service   = "kps-prometheus"
    alertmanager_service = "kps-alertmanager"
    blackbox_exporter    = "blackbox-exporter.${local.monitoring_namespace}.svc:9115"
    ops_stub             = var.ops_stub_enabled ? "http://ops-stub.${local.monitoring_namespace}.svc:8080" : null
  } : null
  depends_on = [helm_release.observability]
}

output "monitoring_namespace_label" {
  description = "Label for platform namespaces that may add monitoring objects (put it on pathcreators-system; never on a team namespace)."
  value       = local.monitoring_namespace_label
}

output "gateway_service_annotations" {
  description = "Annotations on the Envoy LoadBalancer Service (DigitalOcean load balancer name, hostname, PROXY protocol)."
  value       = local.service_annotations
}
