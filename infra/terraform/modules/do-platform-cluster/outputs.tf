output "namespace" {
  description = "Platform namespace."
  value       = kubernetes_namespace_v1.platform.metadata[0].name
}

output "cluster_issuer" {
  description = "ClusterIssuer of the Gateway's certificates."
  value       = module.addons.cluster_issuer
}

output "gateway" {
  description = "The shared Gateway the chart's HTTPRoutes attach to."
  value       = module.addons.gateway
}

output "load_balancer_ip" {
  description = "Public IP of the gateway load balancer (the zone's apex and wildcard A records)."
  value       = data.digitalocean_loadbalancer.gateway.ip
}

output "app_url" {
  description = "URL of the web app."
  value       = "https://${var.dns_zone}"
}
