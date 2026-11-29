output "database_url" {
  description = <<-EOT
    Async SQLAlchemy URL of the app's least-privilege role (the app's database_url). The
    first migration creates this role from the URL (the owner below is a superuser here, so
    it may) and grants it only what the app needs.
  EOT
  value       = "postgresql+asyncpg://${local.app_user}:${random_password.app.result}@${local.postgres_host}:5432/${local.database}"
  sensitive   = true
  depends_on  = [helm_release.data]
}

output "database_migrations_url" {
  description = "Async SQLAlchemy URL of the schema owner (database_migrations_url), used only by the migration Job."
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

output "smtp" {
  description = "In-cluster Mailpit SMTP endpoint (no auth, no TLS) and its web UI port; null when disabled."
  value       = var.mailpit_enabled ? { host = local.mailpit_host, port = 1025, ui_port = 8025 } : null
  depends_on  = [helm_release.data]
}
