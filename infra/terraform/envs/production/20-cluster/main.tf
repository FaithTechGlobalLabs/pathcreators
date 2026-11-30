# Stage 2 of production: add-ons, namespace, secrets and DNS records inside the DOKS cluster
# that 10-infra created. Apply 10-infra first (docs/engineering/infrastructure.md).

locals {
  environment = "production"
}

data "terraform_remote_state" "infra" {
  backend = "s3"
  config = {
    bucket                      = var.state_bucket
    key                         = "${local.environment}/10-infra/terraform.tfstate"
    region                      = "us-east-1"
    endpoints                   = { s3 = var.state_endpoint }
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
    skip_s3_checksum            = true
  }
}

module "platform" {
  source = "../../../modules/do-platform-cluster"

  environment              = local.environment
  cluster_name             = data.terraform_remote_state.infra.outputs.cluster_name
  dns_zone                 = data.terraform_remote_state.infra.outputs.dns_zone
  vpc_ip_range             = data.terraform_remote_state.infra.outputs.vpc_ip_range
  platform_db              = data.terraform_remote_state.infra.outputs.platform_db
  cache_uri_private        = data.terraform_remote_state.infra.outputs.cache.uri_private
  acme_email               = var.acme_email
  acme_server              = var.acme_server
  dns01_digitalocean_token = var.dns01_digitalocean_token

  # On-call alerts (go-live, docs/engineering/observability.md). Without either, alerts
  # are evaluated and visible in Alertmanager but notify nobody.
  alert_email = var.alert_email_to == null ? null : {
    to        = var.alert_email_to
    from      = var.alert_email_from
    smarthost = var.alert_smtp_smarthost
    username  = var.alert_smtp_username
    password  = var.alert_smtp_password
  }
  alert_slack = var.alert_slack_webhook_url == null ? null : {
    channel     = var.alert_slack_channel
    webhook_url = var.alert_slack_webhook_url
  }
}

# Production never runs with alerts that notify nobody: refuse to apply without a receiver.
resource "terraform_data" "alert_receiver_required" {
  lifecycle {
    precondition {
      condition     = var.alert_email_to != null || var.alert_slack_webhook_url != null
      error_message = "Production needs an alert receiver: set alert_email_to (+ SMTP settings) and/or TF_VAR_alert_slack_webhook_url. See docs/engineering/observability.md#go-live."
    }
  }
}

# cert-manager's DNS-01 token is stored in a cluster Secret: it must be a custom-scoped token
# (domain:read + domain:update), never the full-access Terraform token. Compared by hash, so
# neither value is printed or stored.
resource "terraform_data" "dns01_token_is_scoped" {
  lifecycle {
    precondition {
      condition     = sha256(var.dns01_digitalocean_token) != var.digitalocean_token_sha256
      error_message = "dns01_digitalocean_token is the Terraform provider token. Create a custom-scoped DigitalOcean token (domain:read + domain:update) in the control panel, save it as .secrets/digitalocean_dns_token, and set TF_VAR_dns01_digitalocean_token=$(cat .secrets/digitalocean_dns_token)."
    }
  }
}
