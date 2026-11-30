output "platform" {
  description = <<-EOT
    Connection details for the platform database. DigitalOcean requires TLS. user/password is
    the app's least-privilege role (database_url); owner_user/owner_password is the cluster's
    admin, which owns the schema and runs the migrations (database_migrations_url) and grants
    the app role what it needs.
  EOT
  sensitive   = true
  value = {
    cluster_id     = digitalocean_database_cluster.platform.id
    host           = digitalocean_database_cluster.platform.host
    private_host   = digitalocean_database_cluster.platform.private_host
    port           = digitalocean_database_cluster.platform.port
    database       = digitalocean_database_db.platform.name
    user           = digitalocean_database_user.platform.name
    password       = digitalocean_database_user.platform.password
    owner_user     = digitalocean_database_cluster.platform.user
    owner_password = digitalocean_database_cluster.platform.password
    sslmode        = "require"
  }
}

output "teams" {
  description = "Admin connection details for the teams Postgres cluster (used by the orchestrator to create per-team databases)."
  sensitive   = true
  value = {
    cluster_id     = digitalocean_database_cluster.teams.id
    private_host   = digitalocean_database_cluster.teams.private_host
    port           = digitalocean_database_cluster.teams.port
    admin_user     = digitalocean_database_cluster.teams.user
    admin_password = digitalocean_database_cluster.teams.password
  }
}

output "cache" {
  description = "Connection details for the Valkey cache. uri_private uses rediss:// (TLS)."
  sensitive   = true
  value = {
    cluster_id   = digitalocean_database_cluster.cache.id
    host         = digitalocean_database_cluster.cache.host
    private_host = digitalocean_database_cluster.cache.private_host
    port         = digitalocean_database_cluster.cache.port
    password     = digitalocean_database_cluster.cache.password
    # Built explicitly so the scheme is always rediss:// (DigitalOcean only accepts TLS).
    uri_private = format(
      "rediss://%s:%s@%s:%d",
      urlencode(digitalocean_database_cluster.cache.user),
      urlencode(digitalocean_database_cluster.cache.password),
      digitalocean_database_cluster.cache.private_host,
      digitalocean_database_cluster.cache.port,
    )
  }
}

output "cluster_urns" {
  description = "URNs of all database clusters."
  value = [
    digitalocean_database_cluster.platform.urn,
    digitalocean_database_cluster.teams.urn,
    digitalocean_database_cluster.cache.urn,
  ]
}
