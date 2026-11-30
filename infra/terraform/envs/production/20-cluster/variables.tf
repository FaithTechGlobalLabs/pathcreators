variable "state_bucket" {
  description = "Spaces bucket holding the Terraform state (same as backend.hcl)."
  type        = string
  default     = "pathcreators-tfstate-production"
}

variable "state_endpoint" {
  description = "Spaces S3 endpoint (same as backend.hcl)."
  type        = string
  default     = "https://fra1.digitaloceanspaces.com"
}

variable "acme_email" {
  description = "Let's Encrypt contact address (an ops mailbox, not a person)."
  type        = string
}

variable "acme_server" {
  description = "ACME directory. Default: Let's Encrypt production."
  type        = string
  default     = "https://acme-v02.api.letsencrypt.org/directory"
}

variable "dns01_digitalocean_token" {
  description = "Custom-scoped DO token (domain:read + domain:update only) for cert-manager DNS-01: TF_VAR_dns01_digitalocean_token=$(cat .secrets/digitalocean_dns_token). Never the Terraform token: it lands in a cluster Secret."
  type        = string
  sensitive   = true
}

variable "digitalocean_token_sha256" {
  description = <<-EOT
    SHA-256 (hex) of the Terraform provider token, so production can refuse a DNS-01 token
    that is the same full-access token without Terraform ever holding it:
      export TF_VAR_digitalocean_token_sha256=$(printf %s "$DIGITALOCEAN_TOKEN" | shasum -a 256 | cut -d' ' -f1)
  EOT
  type        = string

  validation {
    condition     = can(regex("^[0-9a-f]{64}$", var.digitalocean_token_sha256))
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

