# Offline test with mocked providers: how each issuer mode configures cert-manager and the
# Gateway's certificates (the HTTP-01 mode is for DigitalOcean without a DO DNS zone).
mock_provider "helm" {}
mock_provider "kubernetes" {}
mock_provider "random" {}

variables {
  environment          = "staging"
  gateway_source_cidrs = ["10.110.0.0/20"]
}

run "http01_lists_hostnames_and_puts_team_apps_on_the_local_ca" {
  command = plan

  variables {
    issuer_mode           = "letsencrypt-http01"
    domain                = "203-0-113-10.sslip.io"
    certificate_hostnames = ["203-0-113-10.sslip.io", "gateway.203-0-113-10.sslip.io"]
  }

  assert {
    condition     = yamldecode(helm_release.cert_manager.values[0]).config.gatewayAPI.enabled == true
    error_message = "HTTP-01 through the Gateway needs cert-manager's Gateway API support"
  }
  assert {
    condition     = length(yamldecode(helm_release.cert_manager.values[0]).extraArgs) == 0
    error_message = "the DNS-01 resolver flags are for DNS-01 only"
  }
  assert {
    condition     = length(kubernetes_secret_v1.dns01) == 0
    error_message = "HTTP-01 needs no DigitalOcean DNS token"
  }
  assert {
    condition     = yamldecode(helm_release.cluster_issuers.values[0]).mode == "letsencrypt-http01"
    error_message = "the issuers chart must render the HTTP-01 ClusterIssuer"
  }
  assert {
    condition = (
      yamldecode(helm_release.platform_gateway.values[0]).clusterIssuer == "letsencrypt" &&
      yamldecode(helm_release.platform_gateway.values[0]).appsClusterIssuer == "pathcreators-local-ca" &&
      yamldecode(helm_release.platform_gateway.values[0]).certificateNames == ["203-0-113-10.sslip.io", "gateway.203-0-113-10.sslip.io"]
    )
    error_message = "platform names from Let's Encrypt, the *.apps wildcard from the local CA"
  }
  assert {
    condition     = output.cluster_issuer == "letsencrypt" && output.apps_cluster_issuer == "pathcreators-local-ca"
    error_message = "issuer outputs are wrong"
  }
}

run "http01_without_hostnames_fails" {
  command = plan

  variables {
    issuer_mode = "letsencrypt-http01"
    domain      = "203-0-113-10.sslip.io"
  }

  expect_failures = [helm_release.platform_gateway]
}

run "gateway_issuer_can_be_overridden_until_the_hostname_exists" {
  command = plan

  variables {
    issuer_mode                = "letsencrypt-http01"
    domain                     = "pending.pathcreators.invalid"
    certificate_hostnames      = ["pending.pathcreators.invalid"]
    gateway_certificate_issuer = "pathcreators-local-ca"
  }

  assert {
    condition     = yamldecode(helm_release.platform_gateway.values[0]).clusterIssuer == "pathcreators-local-ca"
    error_message = "the override must reach the platform certificate"
  }
}

run "dns01_and_local_ca_are_unchanged" {
  command = plan

  variables {
    domain = "staging.pathcreators.localtest.me"
  }

  assert {
    condition = (
      !can(yamldecode(helm_release.cert_manager.values[0]).config) &&
      yamldecode(helm_release.platform_gateway.values[0]).clusterIssuer == "pathcreators-local-ca" &&
      yamldecode(helm_release.platform_gateway.values[0]).appsClusterIssuer == "pathcreators-local-ca" &&
      length(yamldecode(helm_release.platform_gateway.values[0]).certificateNames) == 0
    )
    error_message = "local-ca mode must keep the wildcard certificates and no Gateway API config"
  }
}
