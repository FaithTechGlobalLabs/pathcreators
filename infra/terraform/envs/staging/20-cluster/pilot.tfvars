# Staging on DigitalOcean with a delegated zone and local state
# (docs/engineering/staging-on-digitalocean.md). No secrets here: cert-manager's DNS-01 token
# comes from TF_VAR_dns01_digitalocean_token, read from a custom-scoped token file:
#
#   export TF_VAR_dns01_digitalocean_token=$(cat .secrets/digitalocean_dns_token)  # domain:read+update
#   terraform apply -var-file=pilot.tfvars

# 10-infra's state is a local file outside the checkout, like this root's:
#   export TF_VAR_infra_state_path=$PC_TFSTATE_DIR/staging/10-infra/terraform.tfstate
infra_state_backend = "local"

# The DO DNS zone from 10-infra: apex and wildcard A records to the gateway load balancer,
# Let's Encrypt DNS-01 wildcard certificates (platform, *.apps and each event's
# *.<event>.apps). Without a zone: tls_mode = "letsencrypt-http01" serves <lb-ip>.sslip.io
# (gateway_lb_ip in a git-ignored gateway.auto.tfvars), and "self-signed" uses the local CA.
tls_mode = "letsencrypt-dns01"

# Let's Encrypt production (the variable's default). On a fresh cluster, apply once with
# acme_server = "https://acme-staging-v02.api.letsencrypt.org/directory" until a
# certificate has been issued.

# The in-cluster mock Anthropic upstream runs the backend image in its own namespace; it gets
# the read-only pull secret too. pathcreators-system always does; team namespaces never.
registry_pull_namespaces = ["pc-staging-mock"]
