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

output "public_base_url" {
  description = "Where the web app is served (sign-in links point here)."
  value       = kubernetes_config_map_v1.environment.data["PATHCREATORS_AUTH_PUBLIC_BASE_URL"]
}

output "smtp" {
  description = "In-cluster Mailpit (the email provider stand-in) and its web UI port."
  value       = module.data.smtp
}

output "monitoring" {
  description = "Monitoring add-on: namespace, services and the Grafana admin Secret (port-forward to reach them)."
  value       = module.addons.monitoring
}

output "teams_database" {
  description = "Teams database stand-in (team databases, made by the orchestrator in the worker)."
  value       = { namespace = "pathcreators-teams-db", service = "teams-postgres", admin_secret = "pathcreators-system/pathcreators-worker" }
}
