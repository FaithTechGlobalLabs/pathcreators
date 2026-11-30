variable "region" {
  description = "DigitalOcean region for every regional resource."
  type        = string
  default     = "fra1"
}

variable "name_prefix" {
  description = "Prefix for resource names."
  type        = string
  default     = "pathcreators-staging"
}

variable "project_name" {
  description = "Display name of the DigitalOcean project that groups this environment's resources."
  type        = string
  default     = "PathCreators Staging"
}

variable "dns_zone" {
  description = "DNS zone for this environment (D-13). null = no DigitalOcean DNS zone: 20-cluster then serves the platform on <lb-ip>.sslip.io (or public_domain) with HTTP-01 certificates, until a domain is delegated (docs/engineering/staging-on-digitalocean.md)."
  type        = string
  default     = "staging.pathcreators.faithtech.com"
  nullable    = true
}

variable "dns_extra_records" {
  description = "Optional static records for the zone. Cluster-dependent records are created by 20-cluster."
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
  description = "VPC CIDR. Fixed so the chart can allow egress to the managed databases in it (values-<env>.yaml networkPolicy.egress.databaseCIDRs must match). Must not overlap the pod/service networks (cluster_subnet, service_subnet)."
  type        = string
  default     = "10.110.0.0/20"
}

variable "cluster_subnet" {
  description = "Pod network (VPC-native). DigitalOcean reserves 10.244.0.0/16 (and refuses it since 2026), so staging uses its own range. values-staging.yaml trustedProxyCIDRs must match. Must not overlap any VPC in the account."
  type        = string
  default     = "10.140.0.0/16"
}

variable "service_subnet" {
  description = "Service network (VPC-native). Must not overlap the VPC, the pod network or any VPC in the account."
  type        = string
  default     = "10.141.0.0/16"
}

variable "kubernetes_version_prefix" {
  description = "DOKS minor version prefix; the newest matching patch release is used."
  type        = string
  default     = "1.36."
}

variable "kubernetes_ha" {
  description = "High-availability control plane."
  type        = bool
  default     = false
}

variable "system_pool" {
  description = "Fixed-size system node pool."
  type = object({
    size       = string
    node_count = number
  })
  default = {
    size       = "s-2vcpu-4gb"
    node_count = 2
  }
}

variable "system_pool_name" {
  description = "Name of the system node pool (DOKS names its droplets after it)."
  type        = string
  default     = "system"
}

variable "teams_pool_name" {
  description = "Name of the teams node pool (DOKS names its droplets after it)."
  type        = string
  default     = "teams"
}

variable "teams_pool" {
  description = "Autoscaled, tainted node pool for team workloads."
  type = object({
    size      = string
    min_nodes = number
    max_nodes = number
  })
  default = {
    size      = "s-4vcpu-8gb"
    min_nodes = 1
    max_nodes = 3
  }
}

variable "registry_enabled" {
  description = "Use a DigitalOcean container registry at all. false = no registry module and no DOKS registry integration: the account's one registry belongs to someone else, so images are pushed to an in-cluster registry instead (docs/engineering/staging-on-digitalocean.md)."
  type        = bool
  default     = true
}

variable "kubernetes_registry_integration" {
  description = "DOKS registry integration. Off: it would copy a DOCR pull secret into every namespace, team namespaces included (untrusted team code could mount it). 20-cluster writes a read-only pull secret into the platform namespaces only."
  type        = bool
  default     = false
}

variable "registry_create" {
  description = "Create the container registry. Staging owns the account's single registry."
  type        = bool
  default     = true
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
  description = "Platform Postgres cluster size."
  type = object({
    size       = string
    node_count = number
  })
  default = {
    size       = "db-s-1vcpu-2gb"
    node_count = 1
  }
}

variable "teams_postgres" {
  description = "Teams Postgres cluster size."
  type = object({
    size       = string
    node_count = number
  })
  default = {
    size       = "db-s-1vcpu-2gb"
    node_count = 1
  }
}

variable "cache_version" {
  description = "Valkey major version."
  type        = string
  default     = "8"
}

variable "cache" {
  description = "Valkey cache cluster size."
  type = object({
    size       = string
    node_count = number
  })
  default = {
    size       = "db-s-1vcpu-1gb"
    node_count = 1
  }
}

variable "platform_db_trust_cluster" {
  description = "Also trust the whole cluster on the platform DB and cache, not only the system-pool tag. On a VPC-native cluster pods reach the VPC with pod IPs, so the tag rule alone blocks every platform pod. Off by default: it trusts team pods' addresses too, leaving the team namespaces' egress NetworkPolicy and the credentials as the boundary. Staging opts in (pilot.tfvars); production needs a better boundary (threat model §8)."
  type        = bool
  default     = false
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
