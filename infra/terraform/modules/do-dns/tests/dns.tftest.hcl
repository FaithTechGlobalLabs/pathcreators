mock_provider "digitalocean" {}

variables {
  zone = "staging.pathcreators.faithtech.com"
}

run "zone_only_by_default" {
  command = apply

  assert {
    condition     = digitalocean_domain.this.name == "staging.pathcreators.faithtech.com"
    error_message = "Zone must be created with the given name."
  }

  assert {
    condition     = digitalocean_domain.this.ip_address == null
    error_message = "The zone must not get an A record here; 20-cluster creates records."
  }

  assert {
    condition     = length(digitalocean_record.extra) == 0
    error_message = "No records by default."
  }

  assert {
    condition     = output.zone == "staging.pathcreators.faithtech.com"
    error_message = "zone output is wrong."
  }

  assert {
    condition     = output.nameservers == ["ns1.digitalocean.com", "ns2.digitalocean.com", "ns3.digitalocean.com"]
    error_message = "nameservers output is wrong."
  }
}

run "extra_records" {
  command = apply

  variables {
    extra_records = [
      { type = "TXT", name = "@", value = "verification=example" },
      { type = "NS", name = "sub", value = "ns1.digitalocean.com.", ttl = 3600 },
    ]
  }

  assert {
    condition     = length(digitalocean_record.extra) == 2
    error_message = "Both extra records must be created."
  }

  assert {
    condition     = digitalocean_record.extra["TXT/@/verification=example"].ttl == 1800 && digitalocean_record.extra["NS/sub/ns1.digitalocean.com."].ttl == 3600
    error_message = "TTL must default to 1800 and honour overrides."
  }
}

run "rejects_low_ttl" {
  command = plan

  variables {
    extra_records = [{ type = "A", name = "x", value = "203.0.113.1", ttl = 5 }]
  }

  expect_failures = [var.extra_records]
}

run "rejects_trailing_dot_zone" {
  command = plan

  variables {
    zone = "staging.pathcreators.faithtech.com."
  }

  expect_failures = [var.zone]
}
