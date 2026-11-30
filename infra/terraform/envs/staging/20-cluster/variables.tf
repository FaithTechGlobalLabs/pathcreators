variable "state_bucket" {
  description = "Spaces bucket holding the Terraform state (same as backend.hcl)."
  type        = string
  default     = "pathcreators-tfstate"
}

variable "state_endpoint" {
  description = "Spaces S3 endpoint (same as backend.hcl)."
  type        = string
  default     = "https://fra1.digitaloceanspaces.com"
}

variable "infra_state_backend" {
  description = "Where 10-infra's state is: \"s3\" (the Spaces bucket, the plan) or \"local\" (10-infra/.state/, before the bucket exists)."
  type        = string
  default     = "s3"

  validation {
    condition     = contains(["s3", "local"], var.infra_state_backend)
    error_message = "infra_state_backend must be s3 or local."
  }
}

variable "infra_state_path" {
  description = "10-infra's local state file (infra_state_backend = \"local\"): an absolute path outside every checkout, TF_VAR_infra_state_path=$PC_TFSTATE_DIR/staging/10-infra/terraform.tfstate."
  type        = string
  default     = null

  validation {
    condition     = var.infra_state_backend != "local" || (var.infra_state_path != null && startswith(coalesce(var.infra_state_path, "x"), "/"))
    error_message = "infra_state_backend = \"local\" needs infra_state_path: the absolute path of 10-infra's state (TF_VAR_infra_state_path)."
  }
}

variable "tls_mode" {
  description = "letsencrypt-dns01 (DO DNS zone from 10-infra, the plan), letsencrypt-http01 (no zone: public_domain or <lb-ip>.sslip.io) or self-signed. See modules/do-platform-cluster."
  type        = string
  default     = "letsencrypt-dns01"
}

variable "public_domain" {
  description = "Without a DO DNS zone: a hostname whose A records (it and gateway.<it>) point at the gateway LB elsewhere. null = <lb-ip>.sslip.io."
  type        = string
  default     = null
}

variable "gateway_lb_ip" {
  description = "Without a DO DNS zone or public_domain: the gateway load balancer's IP, output load_balancer_ip of the first apply (keep it in the git-ignored gateway.auto.tfvars). null on the first apply."
  type        = string
  default     = null
}

variable "registry_pull_namespaces" {
  description = "Platform-owned namespaces besides pathcreators-system that get the read-only registry pull secret (created by Terraform). Never a team namespace."
  type        = list(string)
  default     = []
}

variable "acme_email" {
  description = "Let's Encrypt contact address (an ops mailbox, not a person). Optional."
  type        = string
  default     = ""
}

variable "acme_server" {
  description = "ACME directory. Default: Let's Encrypt production."
  type        = string
  default     = "https://acme-v02.api.letsencrypt.org/directory"
}

variable "dns01_digitalocean_token" {
  description = "Scoped DO token for DNS-01: TF_VAR_dns01_digitalocean_token=$(cat .secrets/digitalocean_dns_token). Only for letsencrypt-dns01."
  type        = string
  default     = null
  sensitive   = true
}

variable "digitalocean_token_sha256" {
  description = <<-EOT
    SHA-256 (hex) of the Terraform provider token, so a check can warn when cert-manager's DNS-01
    token is that same full-access token (it lands in a cluster Secret). Never the token itself:
      export TF_VAR_digitalocean_token_sha256=$(printf %s "$DIGITALOCEAN_TOKEN" | shasum -a 256 | cut -d' ' -f1)
  EOT
  type        = string
  default     = null

  validation {
    condition     = var.digitalocean_token_sha256 == null || can(regex("^[0-9a-f]{64}$", var.digitalocean_token_sha256))
    error_message = "digitalocean_token_sha256 must be the 64-character hex SHA-256 of DIGITALOCEAN_TOKEN."
  }
}

variable "alert_email_to" {
  description = "On-call mailbox for alerts (go-live). null = no email receiver."
  type        = string
  default     = null
}

variable "alert_email_from" {
  description = "Sender address of alert emails."
  type        = string
  default     = null
}

variable "alert_smtp_smarthost" {
  description = "SMTP host:port for alert emails (STARTTLS)."
  type        = string
  default     = null
}

variable "alert_smtp_username" {
  description = "SMTP username for alert emails."
  type        = string
  default     = null
}

variable "alert_smtp_password" {
  description = "SMTP password: TF_VAR_alert_smtp_password=$(cat .secrets/smtp_password)."
  type        = string
  default     = null
  sensitive   = true
}

variable "alert_slack_channel" {
  description = "Slack channel for alerts, e.g. #pathcreators-oncall."
  type        = string
  default     = null
}

variable "alert_slack_webhook_url" {
  description = "Slack incoming webhook: TF_VAR_alert_slack_webhook_url=$(cat .secrets/alertmanager_slack_webhook_url). null = no Slack receiver."
  type        = string
  default     = null
  sensitive   = true
}

