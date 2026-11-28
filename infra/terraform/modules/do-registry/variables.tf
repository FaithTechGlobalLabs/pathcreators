variable "create" {
  description = "Create the registry. DigitalOcean allows one registry per account on the Starter and Basic tiers, so only one environment creates it; the others set this to false and reuse it by name."
  type        = bool
  default     = true
}

variable "name" {
  description = "Registry name. Must be globally unique across all DigitalOcean customers: lowercase letters, digits and dashes, starting with a letter, max 63 chars."
  type        = string
  default     = "pathcreators"

  validation {
    condition     = can(regex("^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$", var.name))
    error_message = "name must start with a letter, contain only lowercase letters, digits and dashes, end with a letter or digit, and be at most 63 characters."
  }
}

variable "subscription_tier" {
  description = "Subscription tier slug: starter, basic or professional."
  type        = string
  default     = "basic"

  validation {
    condition     = contains(["starter", "basic", "professional"], var.subscription_tier)
    error_message = "subscription_tier must be starter, basic or professional."
  }
}

variable "region" {
  description = "Region where registry data is stored. Cannot be changed after creation. Null lets DigitalOcean choose."
  type        = string
  default     = null
}
