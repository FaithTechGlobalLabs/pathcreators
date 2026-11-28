variable "zone" {
  description = "DNS zone to host on DigitalOcean, e.g. staging.pathcreators.faithtech.com. The parent zone's admin must delegate it with NS records pointing at ns1-3.digitalocean.com."
  type        = string

  validation {
    condition     = can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$", var.zone))
    error_message = "zone must be a lowercase fully qualified domain name without a trailing dot."
  }
}

variable "extra_records" {
  description = "Optional static records for the zone (e.g. NS delegation of a child zone, TXT verification). Records that depend on the cluster (the gateway LB A/wildcard) are created by the 20-cluster root, not here."
  type = list(object({
    type     = string
    name     = string
    value    = string
    ttl      = optional(number, 1800)
    priority = optional(number)
  }))
  default = []

  validation {
    condition     = alltrue([for r in var.extra_records : contains(["A", "AAAA", "CAA", "CNAME", "MX", "NS", "TXT", "SRV"], r.type)])
    error_message = "extra_records[*].type must be one of A, AAAA, CAA, CNAME, MX, NS, TXT, SRV."
  }

  validation {
    condition     = alltrue([for r in var.extra_records : r.ttl >= 30])
    error_message = "DigitalOcean DNS requires a TTL of at least 30 seconds."
  }
}
