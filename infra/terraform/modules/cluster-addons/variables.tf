variable "environment" {
  description = "Environment name (local-staging, staging, production). Used in labels only."
  type        = string
}

variable "issuer_mode" {
  description = <<-EOT
    How cert-manager issues certificates:
    "local-ca"           a self-signed root CA and a CA ClusterIssuer (k3d stand-in, no DNS needed);
    "letsencrypt"        ACME DNS-01 through the DigitalOcean DNS API (staging and production);
    "letsencrypt-http01" ACME HTTP-01 through the Gateway's port-80 listener, for a DigitalOcean
                         environment without a DO DNS zone (<lb-ip>.sslip.io, or a domain whose
                         records live elsewhere). HTTP-01 cannot issue wildcards, so the platform
                         certificate lists certificate_hostnames and the *.apps certificate (team
                         apps) comes from the local CA, which this mode also installs.
  EOT
  type        = string
  default     = "local-ca"

  validation {
    condition     = contains(["local-ca", "letsencrypt", "letsencrypt-http01"], var.issuer_mode)
    error_message = "issuer_mode must be \"local-ca\", \"letsencrypt\" or \"letsencrypt-http01\"."
  }
}

variable "certificate_hostnames" {
  description = "Names on the platform certificate. Empty = <domain> and *.<domain> (a wildcard: DNS-01 or the local CA). Required in letsencrypt-http01 mode, e.g. [<domain>, gateway.<domain>]."
  type        = list(string)
  default     = []
}

variable "gateway_certificate_issuer" {
  description = "ClusterIssuer of the platform certificate. null = the mode's issuer (cluster_issuer output). Set to the local CA while a letsencrypt-http01 environment has no hostname yet."
  type        = string
  default     = null
  nullable    = true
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

# --- Monitoring (E14.S3, monitoring.tf) ---------------------------------------------------

variable "monitoring_enabled" {
  description = "Install the monitoring add-on (kube-prometheus-stack, blackbox exporter, PathCreators observability chart)."
  type        = bool
  default     = true
}

variable "kube_prometheus_stack_chart_version" {
  description = "kube-prometheus-stack Helm chart (prometheus-community). Brings the Prometheus Operator CRDs."
  type        = string
  default     = "93.3.0"
}

variable "blackbox_exporter_chart_version" {
  description = "prometheus-blackbox-exporter Helm chart (prometheus-community), for uptime checks."
  type        = string
  default     = "11.21.3"
}

variable "scrape_interval" {
  description = "Prometheus scrape and rule evaluation interval."
  type        = string
  default     = "30s"
}

variable "prometheus_retention" {
  description = "How long Prometheus keeps samples."
  type        = string
  default     = "15d"
}

variable "prometheus_retention_size" {
  description = "Upper bound on the TSDB size (e.g. 8GB); \"\" for none. Keep it below prometheus_storage_size."
  type        = string
  default     = ""
}

variable "prometheus_storage_size" {
  description = "Persistent volume for Prometheus (e.g. 10Gi on DigitalOcean block storage). null = emptyDir: data is lost when the pod moves (local staging)."
  type        = string
  default     = null
  nullable    = true
}

variable "prometheus_memory_request" {
  description = "Prometheus memory request."
  type        = string
  default     = "512Mi"
}

variable "prometheus_memory_limit" {
  description = "Prometheus memory limit."
  type        = string
  default     = "2Gi"
}

variable "blackbox_insecure_tls" {
  description = "Skip certificate verification in uptime probes. Only for the local CA on k3d; on DigitalOcean the probes also check the Let's Encrypt certificates."
  type        = bool
  default     = false
}

variable "alert_group_wait" {
  description = "Alertmanager group_wait: how long to wait to batch the first notification of a group."
  type        = string
  default     = "30s"
}

variable "alert_group_interval" {
  description = "Alertmanager group_interval: how long to wait before notifying about new alerts in a group."
  type        = string
  default     = "5m"
}

variable "alert_webhook_url" {
  description = "Alertmanager webhook receiver URL. Local staging: the ops stub. null = none."
  type        = string
  default     = null
  nullable    = true
}

variable "alert_slack" {
  description = "Slack receiver for on-call alerts (go-live). webhook_url from .secrets/alertmanager_slack_webhook_url."
  type = object({
    channel     = string
    webhook_url = string
  })
  default   = null
  nullable  = true
  sensitive = true
}

variable "alert_email" {
  description = "Email receiver for on-call alerts (go-live). password from .secrets/smtp_password."
  type = object({
    to        = string
    from      = string
    smarthost = string # host:port, STARTTLS required
    username  = string
    password  = string
  })
  default   = null
  nullable  = true
  sensitive = true
}

variable "ops_stub_enabled" {
  description = "Local staging only: run the ops stub (records Alertmanager webhooks and Sentry envelopes)."
  type        = bool
  default     = false
}

variable "ops_stub_image" {
  description = "Python image for the ops stub (the backend's base image)."
  type        = string
  default     = "python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
}

variable "monitoring_platform_namespaces" {
  description = "Namespaces whose Grafana dashboards are loaded. Each must carry pathcreators.io/monitoring=platform (output monitoring_namespace_label), which also gates ServiceMonitors, PodMonitors, Probes, rules and scrape configs. Never a team namespace."
  type        = list(string)
  default     = ["monitoring", "envoy-gateway-system", "pathcreators-system"]
}
