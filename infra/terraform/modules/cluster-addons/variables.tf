variable "environment" {
  description = "Environment name (local-staging, staging, production). Used in labels only."
  type        = string
}

variable "issuer_mode" {
  description = <<-EOT
    How cert-manager issues certificates:
    "local-ca"    a self-signed root CA and a CA ClusterIssuer (k3d stand-in, no DNS needed);
    "letsencrypt" ACME DNS-01 through the DigitalOcean DNS API (staging and production).
  EOT
  type        = string
  default     = "local-ca"

  validation {
    condition     = contains(["local-ca", "letsencrypt"], var.issuer_mode)
    error_message = "issuer_mode must be \"local-ca\" or \"letsencrypt\"."
  }
}

variable "acme_email" {
  description = "Contact address registered with Let's Encrypt (letsencrypt mode)."
  type        = string
  default     = ""
}

variable "acme_server" {
  description = "ACME directory. Use the Let's Encrypt staging directory until the first certificate works."
  type        = string
  default     = "https://acme-v02.api.letsencrypt.org/directory"
}

variable "dns01_digitalocean_token" {
  description = "Scoped DigitalOcean token (domain read/write) for DNS-01 (letsencrypt mode). From .secrets/digitalocean_dns_token."
  type        = string
  default     = null
  sensitive   = true
  nullable    = true
}

variable "system_node_selector" {
  description = "Node selector that keeps the add-ons on the system pool."
  type        = map(string)
  default     = { "pathcreators.io/pool" = "system" }
}

variable "domain" {
  description = "The environment's DNS zone. The shared Gateway serves <domain> and *.<domain> (platform) and *.apps.<domain> (team apps)."
  type        = string
}

variable "gateway_replicas" {
  description = "Envoy proxy replicas behind the load balancer."
  type        = number
  default     = 1
}

variable "gateway_service_annotations" {
  description = "Annotations for the Envoy LoadBalancer Service (e.g. DigitalOcean load balancer name and hostname)."
  type        = map(string)
  default     = {}
}

variable "gateway_source_cidrs" {
  description = <<-EOT
    The only sources allowed to connect to the Envoy proxies (NetworkPolicy). On
    DigitalOcean: the VPC CIDR, where the load balancer connects from; this also closes
    the node ports DOKS leaves open to the internet, so nobody can bypass the LB and forge
    a PROXY protocol header. On k3d: the private ranges the k3d load balancer uses.
  EOT
  type        = list(string)

  validation {
    condition     = length(var.gateway_source_cidrs) > 0 && alltrue([for c in var.gateway_source_cidrs : can(cidrnetmask(c))])
    error_message = "gateway_source_cidrs must be a non-empty list of IPv4 CIDRs."
  }
}

variable "proxy_protocol" {
  description = <<-EOT
    Require the PROXY protocol from the load balancer so apps see the real client address.
    true on DigitalOcean (also sets the LB annotation); false on k3d, whose load balancer
    does not send it. Client-sent X-Forwarded-For is never trusted by Envoy.
  EOT
  type        = bool
  default     = false
}

variable "https_redirect_port" {
  description = "Port in the HTTP->HTTPS redirect. null keeps 443 (DigitalOcean); k3d sets its published HTTPS port."
  type        = number
  default     = null
  nullable    = true
}

variable "metrics_server_kubelet_insecure_tls" {
  description = "Pass --kubelet-insecure-tls to metrics-server. Needed on k3d, whose kubelet certs are self-signed."
  type        = bool
  default     = false
}

variable "envoy_gateway_chart_version" {
  description = "Envoy Gateway Helm chart (oci://docker.io/envoyproxy/gateway-helm). Includes the Gateway API CRDs. ADR-012."
  type        = string
  default     = "v1.9.4"
}

variable "cert_manager_chart_version" {
  description = "cert-manager Helm chart version."
  type        = string
  default     = "v1.21.3"
}

variable "metrics_server_chart_version" {
  description = "metrics-server Helm chart version."
  type        = string
  default     = "3.14.0"
}
