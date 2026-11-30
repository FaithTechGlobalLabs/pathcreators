# First real staging on DigitalOcean (docs/engineering/staging-on-digitalocean.md). No secrets here: the API token comes from
# DIGITALOCEAN_TOKEN.
#
#   terraform plan -var-file=pilot.tfvars -out=.plans/10-infra.tfplan
#
# Every name carries the pc-staging prefix (the registry's global name is
# pathcreators-staging); the cluster, node pools and databases are also tagged pathcreators
# and env:staging (main.tf). Nothing existing is reused, imported or changed.

name_prefix  = "pc-staging"
project_name = "pc-staging"

# The staging zone, delegated to DigitalOcean DNS by its owner (NS ns1-3.digitalocean.com in
# the parent zone at Cloudflare; docs/engineering/staging-on-digitalocean.md). The do-dns
# module creates the domain here; 20-cluster adds the apex and wildcard records and uses it
# for Let's Encrypt DNS-01. Without a domain: dns_zone = null (sslip.io fallback).
dns_zone = "staging.pathcreators.estephanbe.com"

# The account has no container registry (read-only check: doctl registry get -> 404), so
# staging creates the account's one registry. Names are global across DigitalOcean.
# Basic, not Starter: Starter allows 1 repository and 500 MiB, and there are two images
# (pathcreators-backend, pathcreators-web) plus their build caches. If the account ever
# gets a registry of someone else's, set registry_enabled = false instead (see the doc).
registry_enabled           = true
registry_create            = true
registry_name              = "pathcreators-staging"
registry_subscription_tier = "basic"

# DOKS names the pools' droplets after the pools.
system_pool_name = "pc-staging-system"
teams_pool_name  = "pc-staging-teams"

# The plan's staging sizes, except the teams Postgres: a pilot's handful of team databases
# fits the smallest node (1 GiB, 22 connections).
system_pool = {
  size       = "s-2vcpu-4gb"
  node_count = 2
}
teams_pool = {
  size      = "s-4vcpu-8gb"
  min_nodes = 1
  max_nodes = 3
}
platform_postgres = {
  size       = "db-s-1vcpu-2gb"
  node_count = 1
}
teams_postgres = {
  size       = "db-s-1vcpu-1gb"
  node_count = 1
}
cache = {
  size       = "db-s-1vcpu-1gb"
  node_count = 1
}
kubernetes_ha = false

# VPC-native pods reach the databases with pod IPs, which the system-pool tag rule never
# matches, so staging's platform DB and cache also trust the cluster. Team pods are kept out
# by their egress NetworkPolicy (private and public DB addresses denied; proven by
# scripts/staging_do_smoke.py isolation) and by never holding the credentials.
platform_db_trust_cluster = true
