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

variable "tls_mode" {
  description = <<-EOT
    How the platform gets its hostname and certificates:
    "letsencrypt-dns01"  the DO DNS zone dns_zone: apex and wildcard A records to the gateway
                         load balancer, Let's Encrypt DNS-01 wildcards (the plan, D-13);
    "letsencrypt-http01" no DO DNS zone: public_domain, or <lb-ip>.sslip.io once the load
                         balancer exists, with Let's Encrypt HTTP-01 for the apex and
                         service_subdomains (team apps get the local CA);
    "self-signed"        the same hostname with the local CA only (when Let's Encrypt is not
                         reachable or rate-limited; clients must trust the CA).
  EOT
  type        = string
  default     = "letsencrypt-dns01"

  validation {
    condition     = contains(["letsencrypt-dns01", "letsencrypt-http01", "self-signed"], var.tls_mode)
    error_message = "tls_mode must be letsencrypt-dns01, letsencrypt-http01 or self-signed."
  }
}

variable "dns_zone" {
  description = "The environment's DO DNS zone (10-infra output dns_zone). The app is served on its apex. Required for letsencrypt-dns01; ignored otherwise."
  type        = string
  default     = null
  nullable    = true

  validation {
    condition     = var.tls_mode != "letsencrypt-dns01" || var.dns_zone != null
    error_message = "letsencrypt-dns01 needs dns_zone (10-infra with a DNS zone). Without one, use tls_mode = \"letsencrypt-http01\"."
  }
}

variable "public_domain" {
  description = "Hostname to serve the platform on when there is no DO DNS zone, with A records for it and gateway.<it> managed elsewhere. null = <lb-ip>.sslip.io from gateway_lb_ip."
  type        = string
  default     = null
  nullable    = true
}

variable "gateway_lb_ip" {
  description = "Without dns_zone or public_domain: the gateway load balancer's IPv4 (output load_balancer_ip of the first apply). The platform is then served on <a-b-c-d>.sslip.io. null on the first apply."
  type        = string
  default     = null
  nullable    = true

  validation {
    condition     = var.gateway_lb_ip == null || can(cidrhost("${var.gateway_lb_ip}/32", 0))
    error_message = "gateway_lb_ip must be an IPv4 address."
  }
}

variable "service_subdomains" {
  description = "Subdomains of the platform's hostname that get a certificate without a wildcard (HTTP-01): the chart's routes.gatewaySubdomain."
  type        = list(string)
  default     = ["gateway"]
}

variable "pending_domain" {
  description = "Placeholder hostname for the first apply without a DNS zone, before the load balancer has an IP (certificates come from the local CA meanwhile)."
  type        = string
  default     = "pending.pathcreators.invalid"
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
  description = "Let's Encrypt contact address. Optional: Let's Encrypt no longer sends expiry mail."
  type        = string
  default     = ""
}

variable "acme_server" {
  description = "ACME directory URL. Start with Let's Encrypt staging, then switch to production."
  type        = string
  default     = "https://acme-v02.api.letsencrypt.org/directory"
}

variable "dns01_digitalocean_token" {
  description = "Scoped DO token (domain read/write) for cert-manager DNS-01. TF_VAR_dns01_digitalocean_token from .secrets/digitalocean_dns_token. Only for letsencrypt-dns01."
  type        = string
  default     = null
  nullable    = true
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

variable "load_balancer_type" {
  description = "DigitalOcean load balancer type of the gateway Service. REGIONAL (the classic LB) is the only one that sends the PROXY protocol the gateway requires and connects from the VPC range the gateway's NetworkPolicy admits; DOKS defaults new Services to REGIONAL_NETWORK. Changing it replaces the load balancer (new IP)."
  type        = string
  default     = "REGIONAL"

  validation {
    condition     = var.load_balancer_type == "REGIONAL"
    error_message = "Only REGIONAL works with the gateway's PROXY protocol and VPC-only NetworkPolicy."
  }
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


variable "registry_name" {
  description = "DOCR registry the platform images come from (10-infra output registry_name). Terraform writes a READ-ONLY pull secret for it into the platform namespace and registry_pull_namespaces only, never into team namespaces (the cluster's own DOKS registry integration is off). null = no pull secret."
  type        = string
  default     = null
  nullable    = true
}

variable "registry_pull_secret_name" {
  description = "Name of the pull secret (the chart's imagePullSecrets)."
  type        = string
  default     = "pathcreators-registry"
}

variable "registry_pull_namespaces" {
  description = "More platform-owned namespaces that need the pull secret (created here, e.g. the staging mock upstream's). Never a team namespace."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for n in var.registry_pull_namespaces : !startswith(n, "team-") && !contains(["default", "kube-system"], n)])
    error_message = "registry_pull_namespaces must be platform namespaces, not team-*, default or kube-system."
  }
}

variable "registry_pull_expiry_seconds" {
  description = "Lifetime of the read-only registry credential. Renew before it ends: terraform apply -replace='module.platform.digitalocean_container_registry_docker_credentials.pull[0]'."
  type        = number
  default     = 7776000 # 90 days
}
