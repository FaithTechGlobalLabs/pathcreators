# Stand-ins for DigitalOcean Managed Postgres (platform DB), the managed Redis-compatible
# cache and the email provider (Mailpit), run inside the k3d cluster for local staging. Passwords are generated here, kept in
# Terraform state (which lives in the cluster) and handed to the app as database_url and
# redis_url through the pathcreators-infra Secret, exactly as the DO outputs are.

resource "random_password" "postgres" {
  length  = 32
  special = false
}

# The app's own role (database_url); the migrations create it with this password.
resource "random_password" "app" {
  length  = 32
  special = false
}

resource "random_password" "redis" {
  length  = 32
  special = false
}

resource "helm_release" "data" {
  name      = "pathcreators-local-data"
  chart     = "${path.module}/chart"
  namespace = var.namespace
  timeout   = 300

  values = [yamlencode({
    # Terraform does not notice edits to a local chart's files; this value does.
    chartChecksum = local.chart_checksum
    nodeSelector  = var.node_selector
    postgres = {
      image    = var.postgres_image
      database = local.database
      user     = local.user
      storage  = var.postgres_storage
    }
    redis = {
      image = var.redis_image
    }
    mailpit = {
      enabled = var.mailpit_enabled
      image   = var.mailpit_image
    }
  })]

  set_sensitive = [
    { name = "postgres.password", value = random_password.postgres.result },
    { name = "redis.password", value = random_password.redis.result },
  ]
}

locals {
  chart_checksum = sha256(join("", [for f in sort(fileset("${path.module}/chart", "**")) : filesha256("${path.module}/chart/${f}")]))
  database       = "pathcreators"
  user           = "pathcreators"
  app_user       = "pathcreators_app"
  postgres_host  = "pathcreators-postgres.${var.namespace}.svc.cluster.local"
  redis_host     = "pathcreators-redis.${var.namespace}.svc.cluster.local"
  mailpit_host   = "pathcreators-mailpit.${var.namespace}.svc.cluster.local"
}
