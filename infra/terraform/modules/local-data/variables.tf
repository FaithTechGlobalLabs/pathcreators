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
