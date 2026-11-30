variable "name" {
  description = "Cluster name, e.g. \"pathcreators-staging\"."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,61}[a-z0-9]$", var.name))
    error_message = "name must be lowercase letters, digits and dashes."
  }
}

variable "region" {
  description = "DigitalOcean region slug."
  type        = string
}

variable "vpc_uuid" {
  description = "UUID of the VPC the cluster runs in."
  type        = string
}

variable "version_prefix" {
  description = "Kubernetes minor version prefix; the newest DOKS patch release matching it is used (e.g. \"1.36.\")."
  type        = string
  default     = "1.36."

  validation {
    condition     = can(regex("^1\\.[0-9]+\\.$", var.version_prefix))
    error_message = "version_prefix must look like \"1.36.\" (major.minor followed by a dot)."
  }
}

variable "ha" {
  description = "Enable the high-availability control plane. Cannot be disabled once enabled."
  type        = bool
  default     = false
}

variable "auto_upgrade" {
  description = "Automatically apply patch upgrades during the maintenance window."
  type        = bool
  default     = true
}

variable "surge_upgrade" {
  description = "Use surge upgrades (new nodes are created before old ones are drained)."
  type        = bool
  default     = true
}

variable "maintenance_day" {
  description = "Maintenance window day: monday..sunday or any."
  type        = string
  default     = "sunday"

  validation {
    condition     = contains(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "any"], var.maintenance_day)
    error_message = "maintenance_day must be monday..sunday or any."
  }
}

variable "maintenance_start_time" {
  description = "Maintenance window start time, UTC, HH:MM."
  type        = string
  default     = "03:00"

  validation {
    condition     = can(regex("^([01][0-9]|2[0-3]):[0-5][0-9]$", var.maintenance_start_time))
    error_message = "maintenance_start_time must be HH:MM (24h)."
  }
}

variable "registry_name" {
  description = "Name of the DOCR registry to integrate with the cluster (image pull secrets in every namespace). Null disables integration. Passing the registry module's output also orders cluster creation after the registry."
  type        = string
  default     = null
}

variable "registry_integration" {
  description = "DOKS registry integration (a DOCR pull secret in every namespace, team namespaces included). null = on when registry_name is set. Set false where untrusted team code runs, and create a read-only pull secret in the platform namespaces instead."
  type        = bool
  default     = null
  nullable    = true
}

variable "system_pool" {
  description = "Default (system) node pool: fixed size, runs the PathCreators platform and cluster add-ons."
  type = object({
    size       = string
    node_count = number
  })

  validation {
    condition     = var.system_pool.node_count >= 1
    error_message = "system_pool.node_count must be at least 1."
  }
}

variable "system_pool_name" {
  description = "Name of the system node pool. DOKS names the pool's droplets after it, so on a shared account give it the environment's prefix (e.g. \"pc-staging-system\")."
  type        = string
  default     = "system"
}

variable "teams_pool_name" {
  description = "Name of the teams node pool (its droplets are named after it)."
  type        = string
  default     = "teams"
}

variable "teams_pool" {
  description = "Autoscaled node pool for team workloads; tainted so only tolerating pods schedule there."
  type = object({
    size      = string
    min_nodes = number
    max_nodes = number
  })

  validation {
    condition     = var.teams_pool.min_nodes >= 1 && var.teams_pool.max_nodes >= var.teams_pool.min_nodes
    error_message = "teams_pool needs min_nodes >= 1 and max_nodes >= min_nodes (DOKS does not support scale-to-zero publicly)."
  }
}

variable "pool_label_key" {
  description = "Node label (and taint) key used to identify pools."
  type        = string
  default     = "pathcreators.io/pool"
}

variable "tags" {
  description = "DigitalOcean tags applied to the cluster and node pools."
  type        = list(string)
  default     = []
}

variable "control_plane_allowed_cidrs" {
  description = "CIDRs allowed to reach the Kubernetes API (control plane firewall). Empty disables the firewall. GitHub-hosted runners have no fixed IPs: use a self-hosted runner or larger runners with static IPs before enabling it."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for c in var.control_plane_allowed_cidrs : can(cidrnetmask(c))])
    error_message = "control_plane_allowed_cidrs must be IPv4 CIDRs."
  }
}

variable "cluster_subnet" {
  description = "Pod network (VPC-native). The chart trusts X-Forwarded-For only from this range, and only gateway pods may connect (NetworkPolicy). DigitalOcean now refuses 10.244.0.0/16 as reserved: environments set their own (staging: 10.140.0.0/16)."
  type        = string
  default     = "10.244.0.0/16"
}

variable "service_subnet" {
  description = "Service network (VPC-native)."
  type        = string
  default     = "10.245.0.0/16"
}
