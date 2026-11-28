terraform {
  required_version = ">= 1.11"

  required_providers {
    digitalocean = {
      source  = "digitalocean/digitalocean"
      version = "~> 2.109"
    }
  }

  # State lives in a DigitalOcean Spaces bucket (S3-compatible). bucket, key and
  # endpoints are supplied at init time (partial configuration):
  #   terraform init -backend-config=../backend.hcl \
  #     -backend-config="key=production/10-infra/terraform.tfstate"
  # Spaces keys come from AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY.
  backend "s3" {
    region                      = "us-east-1" # ignored by Spaces, required by the backend
    use_lockfile                = true
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
    skip_s3_checksum            = true
  }
}

# Reads DIGITALOCEAN_TOKEN from the environment; no token variable, so it never
# lands in state or plan files.
provider "digitalocean" {}
