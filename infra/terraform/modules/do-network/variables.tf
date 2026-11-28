variable "name_prefix" {
  description = "Prefix for resource names, e.g. \"pathcreators-staging\"."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,40}[a-z0-9]$", var.name_prefix))
    error_message = "name_prefix must be lowercase letters, digits and dashes (3-42 chars)."
  }
}

variable "environment" {
  description = "Environment name: staging or production."
  type        = string

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be \"staging\" or \"production\"."
  }
}

variable "region" {
  description = "DigitalOcean region slug for the VPC."
  type        = string
}

variable "project_name" {
  description = "Display name of the DigitalOcean project that groups this environment's resources."
  type        = string
}

variable "project_description" {
  description = "Description of the DigitalOcean project."
  type        = string
  default     = "PathCreators hackathon platform"
}

variable "vpc_ip_range" {
  description = "Optional RFC1918 CIDR (/16 to /24) for the VPC. Null lets DigitalOcean pick a free range. Ranges must not overlap other VPCs in the account."
  type        = string
  default     = null

  validation {
    condition     = var.vpc_ip_range == null || can(cidrnetmask(var.vpc_ip_range))
    error_message = "vpc_ip_range must be a valid IPv4 CIDR."
  }
}
