output "cluster_id" {
  description = "ID (UUID) of the DOKS cluster."
  value       = digitalocean_kubernetes_cluster.this.id
}

output "cluster_name" {
  description = "Name of the DOKS cluster."
  value       = digitalocean_kubernetes_cluster.this.name
}

output "cluster_urn" {
  description = "URN of the DOKS cluster (for project assignment)."
  value       = digitalocean_kubernetes_cluster.this.urn
}

output "endpoint" {
  description = "Kubernetes API server URL."
  value       = digitalocean_kubernetes_cluster.this.endpoint
}

output "kubernetes_version" {
  description = "DOKS version slug the cluster was created with."
  value       = digitalocean_kubernetes_cluster.this.version
}

output "system_pool_id" {
  description = "ID of the system node pool."
  value       = digitalocean_kubernetes_cluster.this.node_pool[0].id
}

output "teams_pool_id" {
  description = "ID of the teams node pool."
  value       = digitalocean_kubernetes_node_pool.teams.id
}

output "pool_label_key" {
  description = "Label/taint key that identifies node pools."
  value       = var.pool_label_key
}

output "system_pool_tag" {
  description = "Droplet tag carried only by system-pool nodes (trusted by the platform DB and cache firewalls)."
  value       = local.system_pool_tag
}

output "cluster_subnet" {
  description = "Pod network CIDR."
  value       = var.cluster_subnet
}

output "registry_integration" {
  description = "Whether DOKS registry integration is on (a DOCR pull secret in every namespace)."
  value       = digitalocean_kubernetes_cluster.this.registry_integration
}
