resource "digitalocean_domain" "this" {
  name = var.zone
}

resource "digitalocean_record" "extra" {
  for_each = { for r in var.extra_records : "${r.type}/${r.name}/${r.value}" => r }

  domain   = digitalocean_domain.this.name
  type     = each.value.type
  name     = each.value.name
  value    = each.value.value
  ttl      = each.value.ttl
  priority = each.value.priority
}
