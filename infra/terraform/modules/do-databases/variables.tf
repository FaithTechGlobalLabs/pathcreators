variable "name_prefix" {
  description = "Prefix for database cluster names, e.g. \"pathcreators-staging\"."
  type        = string
}

variable "region" {
  description = "DigitalOcean region slug."
  type        = string
}

variable "vpc_uuid" {
  description = "UUID of the VPC; every cluster gets a private network address in it."
  type        = string
}

variable "project_id" {
  description = "DigitalOcean project the clusters are assigned to."
  type        = string
}

variable "kubernetes_cluster_id" {
  description = "ID of the DOKS cluster: the trusted source of the teams DB firewall (rule type k8s)."
  type        = string
}

variable "platform_trusted_tag" {
  description = "Droplet tag of the system node pool (do-kubernetes output system_pool_tag): the only steady-state source the platform DB and cache firewalls trust."
  type        = string
}

variable "platform_trust_cluster" {
  description = "Also trust the whole Kubernetes cluster (rule type k8s) on the platform DB and cache. Needed on VPC-native clusters, whose pods reach the VPC with pod IPs that the system-pool tag rule never matches; team pods are then kept out by NetworkPolicy and credentials, not by this firewall."
  type        = bool
  default     = false
}

variable "additional_trusted_sources" {
  description = "Extra firewall rules added to every cluster, e.g. a temporary operator IP for a restore drill. Types: droplet, k8s, ip_addr, tag, app. Keep empty in steady state."
  type = list(object({
    type  = string
    value = string
  }))
  default = []

  validation {
    condition     = alltrue([for r in var.additional_trusted_sources : contains(["droplet", "k8s", "ip_addr", "tag", "app"], r.type)])
    error_message = "additional_trusted_sources[*].type must be one of droplet, k8s, ip_addr, tag, app."
  }
}

variable "postgres_version" {
  description = "PostgreSQL major version for both Postgres clusters."
  type        = string
  default     = "16"

  validation {
    condition     = can(regex("^1[5-9]$", var.postgres_version))
    error_message = "postgres_version must be a supported major version (15-19)."
  }
}

variable "platform_postgres" {
  description = "Size and node count of the platform Postgres cluster (PathCreators' own database)."
  type = object({
    size       = string
    node_count = number
  })

  validation {
    condition     = var.platform_postgres.node_count >= 1 && var.platform_postgres.node_count <= 3
    error_message = "platform_postgres.node_count must be 1-3."
  }
}

variable "teams_postgres" {
  description = "Size and node count of the teams Postgres cluster (per-team databases created later by the orchestrator)."
  type = object({
    size       = string
    node_count = number
  })

  validation {
    condition     = var.teams_postgres.node_count >= 1 && var.teams_postgres.node_count <= 3
    error_message = "teams_postgres.node_count must be 1-3."
  }
}

variable "platform_database_name" {
  description = "Application database created on the platform cluster."
  type        = string
  default     = "pathcreators"
}

variable "platform_user_name" {
  description = "The app's least-privilege role on the platform cluster (database_url). Migrations run as the cluster admin and grant it table access."
  type        = string
  default     = "pathcreators_app"
}

variable "cache_engine" {
  description = "Engine of the Redis-compatible cache. DigitalOcean discontinued Managed Redis on 30 June 2025; valkey is the supported replacement and speaks the Redis protocol."
  type        = string
  default     = "valkey"

  validation {
    condition     = var.cache_engine == "valkey"
    error_message = "cache_engine must be \"valkey\" (DigitalOcean no longer offers new Managed Redis clusters)."
  }
}

variable "cache_version" {
  description = "Valkey major version (DigitalOcean offers 8 and 9)."
  type        = string
  default     = "8"
}

variable "cache" {
  description = "Size and node count of the cache cluster."
  type = object({
    size       = string
    node_count = number
  })

  validation {
    condition     = var.cache.node_count >= 1 && var.cache.node_count <= 3
    error_message = "cache.node_count must be 1-3."
  }
}

variable "cache_eviction_policy" {
  description = "Valkey eviction policy. volatile_lru evicts only keys with a TTL, so quota counters without TTLs are never silently dropped."
  type        = string
  default     = "volatile_lru"

  validation {
    condition     = contains(["noeviction", "allkeys_lru", "allkeys_random", "volatile_lru", "volatile_random", "volatile_ttl"], var.cache_eviction_policy)
    error_message = "cache_eviction_policy must be one of noeviction, allkeys_lru, allkeys_random, volatile_lru, volatile_random, volatile_ttl."
  }
}

variable "maintenance_day" {
  description = "Maintenance window day for all clusters (monday..sunday)."
  type        = string
  default     = "sunday"

  validation {
    condition     = contains(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"], var.maintenance_day)
    error_message = "maintenance_day must be monday..sunday."
  }
}

variable "maintenance_hours" {
  description = "Maintenance window start hour (UTC, HH:MM) per cluster, staggered so they do not overlap."
  type = object({
    platform = string
    teams    = string
    cache    = string
  })
  default = {
    platform = "04:00"
    teams    = "05:00"
    cache    = "06:00"
  }
}

variable "tags" {
  description = "DigitalOcean tags applied to every cluster."
  type        = list(string)
  default     = []
}
