# Stage 2 of staging: add-ons, namespace, secrets and DNS records inside the DOKS cluster
# that 10-infra created. Apply 10-infra first (docs/engineering/infrastructure.md).

locals {
  environment = "staging"
}

# 10-infra's outputs: from the Spaces bucket (the plan), or from 10-infra's local state
# while there is no bucket yet (infra_state_backend = "local", docs/engineering/staging-on-digitalocean.md).
locals {
  infra_state_config = {
    s3 = {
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
    local = {
      path = var.infra_state_path
    }
  }
}

data "terraform_remote_state" "infra" {
  backend = var.infra_state_backend
  config  = local.infra_state_config[var.infra_state_backend]
}

module "platform" {
  source = "../../../modules/do-platform-cluster"

  environment  = local.environment
  cluster_name = data.terraform_remote_state.infra.outputs.cluster_name
  tls_mode     = var.tls_mode
  # A null output is absent from remote state (10-infra without a zone).
  dns_zone      = try(data.terraform_remote_state.infra.outputs.dns_zone, null)
  public_domain = var.public_domain
  gateway_lb_ip = var.gateway_lb_ip

  # Read-only pull secret in the platform namespaces only (DOKS registry integration is off).
  registry_name            = try(data.terraform_remote_state.infra.outputs.registry_name, null)
  registry_pull_namespaces = var.registry_pull_namespaces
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

# Staging accepts the full-access account token for DNS-01 until the owner creates a scoped one,
# but says so on every plan and apply (production refuses it outright).
check "dns01_token_is_scoped" {
  assert {
    condition = (
      var.tls_mode != "letsencrypt-dns01" ||
      (var.digitalocean_token_sha256 != null &&
      sha256(coalesce(var.dns01_digitalocean_token, "")) != var.digitalocean_token_sha256)
    )
    error_message = "WARNING: cert-manager's DNS-01 token is the FULL-ACCESS DigitalOcean token (or TF_VAR_digitalocean_token_sha256 is unset, so it can't be checked). It is stored in a cluster Secret. Create a custom-scoped token (domain:read + domain:update) in the control panel, save it as .secrets/digitalocean_dns_token, set TF_VAR_dns01_digitalocean_token from it and re-apply (docs/engineering/staging-on-digitalocean.md)."
  }
}
