output "name" {
  description = "Registry name."
  value       = local.registry.name
}

output "endpoint" {
  description = "Registry endpoint, e.g. registry.digitalocean.com/pathcreators."
  value       = local.registry.endpoint
}

output "server_url" {
  description = "Registry server hostname, e.g. registry.digitalocean.com."
  value       = local.registry.server_url
}

output "created" {
  description = "Whether this module instance created (and therefore owns) the registry."
  value       = var.create
}
