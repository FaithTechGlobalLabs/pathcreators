locals {
  environment = "staging"
  tags        = ["pathcreators", "env:${local.environment}"]
}

module "network" {
  source = "../../../modules/do-network"

  name_prefix  = var.name_prefix
  environment  = local.environment
  region       = var.region
  project_name = var.project_name
  vpc_ip_range = var.vpc_ip_range
}

module "registry" {
  source = "../../../modules/do-registry"
  count  = var.registry_enabled ? 1 : 0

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
  registry_name  = one(module.registry[*].name)

  registry_integration = var.kubernetes_registry_integration
  cluster_subnet       = var.cluster_subnet
  service_subnet       = var.service_subnet
  system_pool          = var.system_pool
  teams_pool           = var.teams_pool

  system_pool_name = var.system_pool_name
  teams_pool_name  = var.teams_pool_name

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
  platform_trust_cluster     = var.platform_db_trust_cluster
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
  count  = var.dns_zone == null ? 0 : 1

  zone          = var.dns_zone
  extra_records = var.dns_extra_records
}

# Database clusters join the project through project_id; the cluster and the zone (when
# there is one) are attached here. (VPCs and registries are not project resources.)
resource "digitalocean_project_resources" "this" {
  project = module.network.project_id
  resources = concat(
    [module.kubernetes.cluster_urn],
    module.dns[*].zone_urn,
  )
}

# The registry and the zone became optional (count); keep any existing state's addresses.
moved {
  from = module.registry
  to   = module.registry[0]
}

moved {
  from = module.dns
  to   = module.dns[0]
}
