variable "region" {
  description = "DigitalOcean region for every regional resource."
  type        = string
  default     = "fra1"
}

variable "name_prefix" {
  description = "Prefix for resource names."
  type        = string
  default     = "pathcreators-production"
}

variable "dns_zone" {
  description = "DNS zone for this environment (D-13)."
  type        = string
  default     = "pathcreators.faithtech.com"
}

variable "dns_extra_records" {
  description = "Optional static records for the zone. Cluster-dependent records are created by 20-cluster. If staging.<zone> should be delegated from this zone, add NS records named \"staging\" pointing at ns1-3.digitalocean.com."
  type = list(object({
    type     = string
    name     = string
    value    = string
    ttl      = optional(number, 1800)
    priority = optional(number)
  }))
  default = []
}

variable "vpc_ip_range" {
  description = "VPC CIDR. Fixed so the chart can allow egress to the managed databases in it (values-<env>.yaml networkPolicy.egress.databaseCIDRs must match). Must not overlap the pod/service networks (10.244.0.0/16, 10.245.0.0/16)."
  type        = string
  default     = "10.120.0.0/20"
}

variable "kubernetes_version_prefix" {
  description = "DOKS minor version prefix; the newest matching patch release is used."
  type        = string
  default     = "1.36."
}

variable "kubernetes_ha" {
  description = "High-availability control plane."
  type        = bool
  default     = true
}

variable "system_pool" {
  description = "Fixed-size system node pool."
  type = object({
    size       = string
    node_count = number
  })
  default = {
    size       = "s-4vcpu-8gb"
    node_count = 3
  }
}

variable "teams_pool" {
  description = "Autoscaled, tainted node pool for team workloads."
  type = object({
    size      = string
    min_nodes = number
    max_nodes = number
  })
  default = {
    size      = "s-8vcpu-16gb"
    min_nodes = 2
    max_nodes = 10
  }
}

variable "registry_create" {
  description = "Create the container registry. Staging owns the account's single registry; production reuses it by name, so staging must be applied first."
  type        = bool
  default     = false
}

variable "registry_name" {
  description = "Container registry name (globally unique on DigitalOcean)."
  type        = string
  default     = "pathcreators"
}

variable "registry_subscription_tier" {
  description = "Registry subscription tier: starter, basic or professional."
  type        = string
  default     = "basic"
}

variable "postgres_version" {
  description = "PostgreSQL major version."
  type        = string
  default     = "16"
}

variable "platform_postgres" {
  description = "Platform Postgres cluster size (primary + standby)."
  type = object({
    size       = string
    node_count = number
  })
  default = {
    size       = "db-s-2vcpu-4gb"
    node_count = 2
  }
}

variable "teams_postgres" {
  description = "Teams Postgres cluster size (primary + standby)."
  type = object({
    size       = string
    node_count = number
  })
  default = {
    size       = "db-s-2vcpu-4gb"
    node_count = 2
  }
}

variable "cache_version" {
  description = "Valkey major version."
  type        = string
  default     = "8"
}

variable "cache" {
  description = "Valkey cache cluster size (primary + standby: the gateway hot path depends on it)."
  type = object({
    size       = string
    node_count = number
  })
  default = {
    size       = "db-s-1vcpu-1gb"
    node_count = 2
  }
}

variable "db_additional_trusted_sources" {
  description = "Temporary extra database firewall rules (e.g. an operator IP during a restore drill). Keep empty in steady state."
  type = list(object({
    type  = string
    value = string
  }))
  default = []
}

variable "control_plane_allowed_cidrs" {
  description = "CIDRs allowed to reach the Kubernetes API. Empty = control plane firewall off. Add the CD runners' and operators' addresses before go-live if they are fixed."
  type        = list(string)
  default     = []
}
