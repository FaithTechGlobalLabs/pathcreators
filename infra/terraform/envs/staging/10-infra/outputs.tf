# Consumed by envs/staging/20-cluster through terraform_remote_state. Keep names stable.

output "cluster_id" {
  description = "DOKS cluster ID."
  value       = module.kubernetes.cluster_id
}

output "cluster_name" {
  description = "DOKS cluster name (use with the digitalocean_kubernetes_cluster data source for credentials)."
  value       = module.kubernetes.cluster_name
}

output "cluster_endpoint" {
  description = "Kubernetes API server URL."
  value       = module.kubernetes.endpoint
}

output "region" {
  description = "DigitalOcean region."
  value       = var.region
}

output "vpc_id" {
  description = "VPC UUID."
  value       = module.network.vpc_id
}

output "project_id" {
  description = "DigitalOcean project ID."
  value       = module.network.project_id
}

output "registry_endpoint" {
  description = "Container registry endpoint, e.g. registry.digitalocean.com/pathcreators. null when registry_enabled = false."
  value       = one(module.registry[*].endpoint)
}

output "registry_name" {
  description = "Container registry name. null when registry_enabled = false."
  value       = one(module.registry[*].name)
}

output "platform_db" {
  description = "Platform database connection: the app role (user) and the schema owner that runs migrations (owner_user)."
  sensitive   = true
  value = {
    host           = module.databases.platform.host
    private_host   = module.databases.platform.private_host
    port           = module.databases.platform.port
    database       = module.databases.platform.database
    user           = module.databases.platform.user
    password       = module.databases.platform.password
    owner_user     = module.databases.platform.owner_user
    owner_password = module.databases.platform.owner_password
    sslmode        = module.databases.platform.sslmode
  }
}

output "teams_db" {
  description = "Teams Postgres cluster admin connection."
  sensitive   = true
  value = {
    private_host   = module.databases.teams.private_host
    port           = module.databases.teams.port
    admin_user     = module.databases.teams.admin_user
    admin_password = module.databases.teams.admin_password
    cluster_id     = module.databases.teams.cluster_id
  }
}

output "cache" {
  description = "Valkey cache connection (Redis protocol over TLS)."
  sensitive   = true
  value = {
    host         = module.databases.cache.host # public; team egress denies it (staging-do-values.sh)
    private_host = module.databases.cache.private_host
    port         = module.databases.cache.port
    password     = module.databases.cache.password
    uri_private  = module.databases.cache.uri_private
  }
}

output "dns_zone" {
  description = "DNS zone hosted on DigitalOcean. null when dns_zone = null (20-cluster then uses sslip.io or public_domain)."
  value       = one(module.dns[*].zone)
}

output "dns_nameservers" {
  description = "Name servers the parent zone must delegate to (empty without a zone)."
  value       = length(module.dns) > 0 ? module.dns[0].nameservers : []
}

output "vpc_ip_range" {
  description = "VPC CIDR. The DO load balancer reaches the gateway pods from it; 20-cluster lets only this range in."
  value       = module.network.vpc_ip_range
}

output "cluster_subnet" {
  description = "Pod network CIDR (trusted proxy range for the app)."
  value       = module.kubernetes.cluster_subnet
}
