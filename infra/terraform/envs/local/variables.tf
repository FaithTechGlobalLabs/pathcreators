variable "kubeconfig_path" {
  description = "Kubeconfig of the k3d cluster (scripts/local-staging.sh writes .run/k3d-<cluster>.kubeconfig)."
  type        = string
}

variable "base_domain" {
  description = "Local staging DNS zone (mirrors staging.pathcreators.faithtech.com). *.localtest.me resolves to 127.0.0.1 without any DNS change."
  type        = string
  default     = "staging.pathcreators.localtest.me"
}

variable "namespace" {
  description = "Namespace of the PathCreators platform (same name as on DigitalOcean)."
  type        = string
  default     = "pathcreators-system"
}

variable "https_port" {
  description = "Published HTTPS port of the k3d load balancer (PC_STAGING_HTTPS_PORT), used in the HTTP->HTTPS redirect."
  type        = number
  default     = 58481
}
