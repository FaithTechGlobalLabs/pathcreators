variable "environment" {
  description = "staging or production."
  type        = string

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "cluster_name" {
  description = "DOKS cluster name (10-infra output cluster_name). Used to name the load balancer."
  type        = string
}

variable "dns_zone" {
  description = "The environment's DO DNS zone (10-infra output dns_zone). The app is served on its apex."
  type        = string
}

variable "namespace" {
  description = "Platform namespace."
  type        = string
  default     = "pathcreators-system"
}

variable "platform_db" {
  description = "10-infra output platform_db."
  type = object({
    host           = string
    private_host   = string
    port           = number
    database       = string
    user           = string
    password       = string
    owner_user     = string
    owner_password = string
    sslmode        = string
  })
  sensitive = true
}

variable "cache_uri_private" {
  description = "10-infra output cache.uri_private (rediss://…)."
  type        = string
  sensitive   = true
}

variable "acme_email" {
  description = "Let's Encrypt contact address."
  type        = string
}

variable "acme_server" {
  description = "ACME directory URL. Start with Let's Encrypt staging, then switch to production."
  type        = string
  default     = "https://acme-v02.api.letsencrypt.org/directory"
}

variable "dns01_digitalocean_token" {
  description = "Scoped DO token (domain read/write) for cert-manager DNS-01. TF_VAR_dns01_digitalocean_token from .secrets/digitalocean_dns_token."
  type        = string
  sensitive   = true
}

variable "vpc_ip_range" {
  description = "VPC CIDR (10-infra output vpc_ip_range). The load balancer connects to the gateway pods from it, and nothing else may."
  type        = string
}

variable "gateway_replicas" {
  description = "Envoy proxy replicas."
  type        = number
  default     = 2
}

variable "load_balancer_wait" {
  description = "How long the first apply waits for DigitalOcean to create the gateway's load balancer before reading its IP."
  type        = string
  default     = "240s"
}

variable "record_ttl" {
  description = "TTL of the A records that point at the gateway load balancer."
  type        = number
  default     = 300
}

variable "prometheus_retention" {
  description = "How long Prometheus keeps samples."
  type        = string
  default     = "15d"
}

variable "prometheus_storage_size" {
  description = "Prometheus volume (DigitalOcean block storage)."
  type        = string
  default     = "10Gi"
}

variable "prometheus_retention_size" {
  description = "TSDB size cap, below the volume size."
  type        = string
  default     = "8GB"
}

variable "alert_email" {
  description = "On-call email receiver (go-live). See cluster-addons alert_email."
  type = object({
    to        = string
    from      = string
    smarthost = string
    username  = string
    password  = string
  })
  default   = null
  nullable  = true
  sensitive = true
}

variable "alert_slack" {
  description = "On-call Slack receiver (go-live). See cluster-addons alert_slack."
  type = object({
    channel     = string
    webhook_url = string
  })
  default   = null
  nullable  = true
  sensitive = true
}

