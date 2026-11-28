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

output "postgres_service" {
  description = "In-cluster Postgres, for backups (scripts/db-backup.sh)."
  value       = module.data.postgres_service
}
