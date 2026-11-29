variable "namespace" {
  description = "Namespace for the in-cluster Postgres and Redis (pathcreators-system)."
  type        = string
}

variable "node_selector" {
  description = "Node selector for the data pods (the system pool)."
  type        = map(string)
  default     = { "pathcreators.io/pool" = "system" }
}

variable "postgres_image" {
  description = "Postgres image. Same major version as DigitalOcean Managed Postgres (16)."
  type        = string
  default     = "postgres:16-alpine@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d"
}

variable "redis_image" {
  description = "Redis-compatible image (DigitalOcean's managed cache is Valkey, which speaks the Redis protocol)."
  type        = string
  default     = "redis:7.4-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe"
}

variable "postgres_storage" {
  description = "Size of the Postgres volume."
  type        = string
  default     = "2Gi"
}

variable "mailpit_enabled" {
  description = "Run Mailpit as the stand-in for the email provider (the API's SMTP host on local staging)."
  type        = bool
  default     = true
}

variable "mailpit_image" {
  description = "Mailpit image (same version as docker-compose.yml)."
  type        = string
  default     = "axllent/mailpit:v1.34.0@sha256:23a2ef85bc50853ab3093645d1d64679afd8887e89da5e48a88940c172591a4e"
}

variable "teams_database_enabled" {
  description = "Run the teams database server stand-in (team databases, made by the orchestrator in the worker)."
  type        = bool
  default     = true
}

variable "teams_database_namespace" {
  description = "Namespace of the teams database stand-in (the orchestrator's default teams_database_host points here)."
  type        = string
  default     = "pathcreators-teams-db"
}

variable "teams_database_ca_path" {
  description = "Where the worker finds the teams DB CA (the key teams-database-ca.crt of its Secret, mounted in /run/secrets)."
  type        = string
  default     = "/run/secrets/teams-database-ca.crt"
}
