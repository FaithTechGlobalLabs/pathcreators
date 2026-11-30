output "app_url" {
  description = "Staging web app."
  value       = module.platform.app_url
}

output "domain" {
  description = "The platform's hostname (helm-deploy.sh --domain). pending.pathcreators.invalid until gateway_lb_ip is set (no DNS zone)."
  value       = module.platform.domain
}

output "domain_ready" {
  description = "false: set gateway_lb_ip = load_balancer_ip and apply again."
  value       = module.platform.domain_ready
}

output "apps_cluster_issuer" {
  description = "ClusterIssuer for team-app certificates."
  value       = module.platform.apps_cluster_issuer
}

output "load_balancer_ip" {
  description = "Gateway load balancer IP (the zone's apex and wildcard A records, or the sslip.io hostname)."
  value       = module.platform.load_balancer_ip
}

output "gateway" {
  description = "The shared Gateway (name, namespace, listeners) the chart's HTTPRoutes attach to."
  value       = module.platform.gateway
}

output "cluster_issuer" {
  description = "ClusterIssuer used by the chart."
  value       = module.platform.cluster_issuer
}

output "registry_pull" {
  description = "Read-only registry pull secret: name, namespaces, credential expiry."
  value       = module.platform.registry_pull
}
