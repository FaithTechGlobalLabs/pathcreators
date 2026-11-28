output "cluster_issuer" {
  description = "Name of the ClusterIssuer the Gateway's certificates come from."
  value       = local.cluster_issuer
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
