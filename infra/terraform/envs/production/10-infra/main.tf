locals {
  environment = "production"
  tags        = ["pathcreators", "env:${local.environment}"]
}

module "network" {
  source = "../../../modules/do-network"

  name_prefix  = var.name_prefix
  environment  = local.environment
  region       = var.region
  project_name = "PathCreators Production"
  vpc_ip_range = var.vpc_ip_range
}

module "registry" {
  source = "../../../modules/do-registry"

  create            = var.registry_create
  name              = var.registry_name
  subscription_tier = var.registry_subscription_tier
  region            = var.region
}

module "kubernetes" {
  source = "../../../modules/do-kubernetes"

  name           = var.name_prefix
  region         = var.region
  vpc_uuid       = module.network.vpc_id
  version_prefix = var.kubernetes_version_prefix
  ha             = var.kubernetes_ha
  registry_name  = module.registry.name
  system_pool    = var.system_pool
  teams_pool     = var.teams_pool

  control_plane_allowed_cidrs = var.control_plane_allowed_cidrs
  tags                        = local.tags
}

module "databases" {
  source = "../../../modules/do-databases"

  name_prefix                = var.name_prefix
  region                     = var.region
  vpc_uuid                   = module.network.vpc_id
  project_id                 = module.network.project_id
  kubernetes_cluster_id      = module.kubernetes.cluster_id
  platform_trusted_tag       = module.kubernetes.system_pool_tag
  additional_trusted_sources = var.db_additional_trusted_sources
  postgres_version           = var.postgres_version
  platform_postgres          = var.platform_postgres
  teams_postgres             = var.teams_postgres
  cache_version              = var.cache_version
  cache                      = var.cache
  tags                       = local.tags
}

module "dns" {
  source = "../../../modules/do-dns"

  zone          = var.dns_zone
  extra_records = var.dns_extra_records
}

# Database clusters join the project through project_id; the cluster and the zone
# are attached here. (VPCs and registries are not project resources.)
resource "digitalocean_project_resources" "this" {
  project = module.network.project_id
  resources = [
    module.kubernetes.cluster_urn,
    module.dns.zone_urn,
  ]
}
