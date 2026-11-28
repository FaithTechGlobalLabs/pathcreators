output "database_url" {
  description = "Async SQLAlchemy URL for the platform DB (the app's database_url)."
  value       = "postgresql+asyncpg://${local.user}:${random_password.postgres.result}@${local.postgres_host}:5432/${local.database}"
  sensitive   = true
  depends_on  = [helm_release.data]
}

output "redis_url" {
  description = "Redis URL (the app's redis_url)."
  value       = "redis://:${random_password.redis.result}@${local.redis_host}:6379/0"
  sensitive   = true
  depends_on  = [helm_release.data]
}

output "postgres_service" {
  description = "Postgres Service name and namespace, for backups and port-forwards."
  value       = { name = "pathcreators-postgres", namespace = var.namespace, database = local.database, user = local.user }
}
