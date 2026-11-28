output "zone" {
  description = "Zone name."
  value       = digitalocean_domain.this.name
}

output "zone_urn" {
  description = "URN of the zone (for project assignment)."
  value       = digitalocean_domain.this.urn
}

output "nameservers" {
  description = "DigitalOcean authoritative name servers; the parent zone must delegate to these."
  value       = ["ns1.digitalocean.com", "ns2.digitalocean.com", "ns3.digitalocean.com"]
}

output "extra_record_fqdns" {
  description = "FQDNs of the extra records, keyed by type/name/value."
  value       = { for k, r in digitalocean_record.extra : k => r.fqdn }
}
