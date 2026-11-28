output "app_url" {
  description = "Production web app."
  value       = module.platform.app_url
}

output "load_balancer_ip" {
  description = "Gateway load balancer IP (the zone's apex and wildcard A records)."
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
