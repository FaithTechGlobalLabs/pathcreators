# Stand-ins for DigitalOcean Managed Postgres (platform DB and the teams server), the managed Redis-compatible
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

# --- The teams database server stand-in (DigitalOcean Managed Postgres "teams", D-08) ---------
# The orchestrator (in the worker) creates one role and one database per team here. TLS with
# its own CA, generated here, so team apps and the orchestrator verify the server
# (sslmode=verify-full). The admin is not a superuser, like DigitalOcean's doadmin.

resource "random_password" "teams_admin" {
  count   = var.teams_database_enabled ? 1 : 0
  length  = 32
  special = false
}

resource "random_password" "teams_superuser" {
  count   = var.teams_database_enabled ? 1 : 0
  length  = 32
  special = false
}

resource "tls_private_key" "teams_ca" {
  count       = var.teams_database_enabled ? 1 : 0
  algorithm   = "ECDSA"
  ecdsa_curve = "P256"
}

resource "tls_self_signed_cert" "teams_ca" {
  count                 = var.teams_database_enabled ? 1 : 0
  private_key_pem       = tls_private_key.teams_ca[0].private_key_pem
  is_ca_certificate     = true
  validity_period_hours = 24 * 365
  allowed_uses          = ["cert_signing", "crl_signing"]
  subject {
    common_name  = "PathCreators local teams database CA"
    organization = "PathCreators local staging"
  }
}

resource "tls_private_key" "teams_server" {
  count       = var.teams_database_enabled ? 1 : 0
  algorithm   = "ECDSA"
  ecdsa_curve = "P256"
}

resource "tls_cert_request" "teams_server" {
  count           = var.teams_database_enabled ? 1 : 0
  private_key_pem = tls_private_key.teams_server[0].private_key_pem
  dns_names       = [local.teams_host, "teams-postgres.${var.teams_database_namespace}.svc", "teams-postgres"]
  subject {
    common_name = local.teams_host
  }
}

resource "tls_locally_signed_cert" "teams_server" {
  count                 = var.teams_database_enabled ? 1 : 0
  cert_request_pem      = tls_cert_request.teams_server[0].cert_request_pem
  ca_private_key_pem    = tls_private_key.teams_ca[0].private_key_pem
  ca_cert_pem           = tls_self_signed_cert.teams_ca[0].cert_pem
  validity_period_hours = 24 * 365
  allowed_uses          = ["digital_signature", "key_encipherment", "server_auth"]
}

resource "kubernetes_namespace_v1" "teams_db" {
  count = var.teams_database_enabled ? 1 : 0
  metadata {
    name = var.teams_database_namespace
    labels = {
      "app.kubernetes.io/part-of"    = "pathcreators"
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
}

resource "kubernetes_secret_v1" "teams_tls" {
  count = var.teams_database_enabled ? 1 : 0
  metadata {
    name      = "teams-postgres-tls"
    namespace = kubernetes_namespace_v1.teams_db[0].metadata[0].name
  }
  type = "kubernetes.io/tls"
  data = {
    "tls.crt" = tls_locally_signed_cert.teams_server[0].cert_pem
    "tls.key" = tls_private_key.teams_server[0].private_key_pem
    "ca.crt"  = tls_self_signed_cert.teams_ca[0].cert_pem
  }
}

resource "kubernetes_secret_v1" "teams_passwords" {
  count = var.teams_database_enabled ? 1 : 0
  metadata {
    name      = "teams-db-admin"
    namespace = kubernetes_namespace_v1.teams_db[0].metadata[0].name
  }
  data = {
    password  = random_password.teams_admin[0].result
    superuser = random_password.teams_superuser[0].result
  }
}

resource "helm_release" "teams_db" {
  count     = var.teams_database_enabled ? 1 : 0
  name      = "pathcreators-local-teams-db"
  chart     = "${path.module}/charts/teams-db"
  namespace = kubernetes_namespace_v1.teams_db[0].metadata[0].name
  timeout   = 300

  values = [yamlencode({
    chartChecksum = local.teams_chart_checksum
    image         = var.postgres_image
    nodeSelector  = var.node_selector
    admin         = local.teams_admin
    clients = {
      teamNamespaceLabels = { "pathcreators.io/kind" = "team" }
      platformNamespace   = var.namespace
      platformPodLabels = {
        "app.kubernetes.io/name"      = "pathcreators"
        "app.kubernetes.io/component" = "worker"
      }
    }
  })]

  depends_on = [kubernetes_secret_v1.teams_tls, kubernetes_secret_v1.teams_passwords]
}

locals {
  teams_host           = "teams-postgres.${var.teams_database_namespace}.svc.cluster.local"
  teams_admin          = "teams_admin"
  teams_chart_checksum = sha256(join("", [for f in sort(fileset("${path.module}/charts/teams-db", "**")) : filesha256("${path.module}/charts/teams-db/${f}")]))
}
