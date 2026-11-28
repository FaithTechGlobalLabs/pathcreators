output "project_id" {
  description = "ID of the DigitalOcean project."
  value       = digitalocean_project.this.id
}

output "vpc_id" {
  description = "UUID of the VPC."
  value       = digitalocean_vpc.this.id
}

output "vpc_urn" {
  description = "URN of the VPC."
  value       = digitalocean_vpc.this.urn
}

output "vpc_ip_range" {
  description = "CIDR of the VPC."
  value       = digitalocean_vpc.this.ip_range
}
