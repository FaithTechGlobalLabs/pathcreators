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
  description = "Scoped DO token for DNS-01: TF_VAR_dns01_digitalocean_token=$(cat .secrets/digitalocean_dns_token)."
  type        = string
  sensitive   = true
}
