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
  value       = "https://${local.domain}"
}

output "domain" {
  description = "The platform's hostname: the DNS zone, public_domain, <lb-ip>.sslip.io, or pending_domain before the load balancer exists. Pass it to scripts/helm-deploy.sh --domain."
  value       = local.domain
}

output "domain_ready" {
  description = "false while the hostname is still the placeholder: run terraform apply again once the load balancer has an IP."
  value       = local.domain_ready
}

output "apps_cluster_issuer" {
  description = "ClusterIssuer for team-app certificates (team-namespace chart listeners.issuers, PATHCREATORS_DEPLOYMENTS_CLUSTER_ISSUER)."
  value       = module.addons.apps_cluster_issuer
}

output "registry_pull" {
  description = "The read-only pull secret (name, namespaces) and when its credential expires. null without a registry."
  value = var.registry_name == null ? null : {
    secret     = var.registry_pull_secret_name
    namespaces = sort(keys(kubernetes_secret_v1.registry_pull))
    expires_at = digitalocean_container_registry_docker_credentials.pull[0].credential_expiration_time
  }
}
