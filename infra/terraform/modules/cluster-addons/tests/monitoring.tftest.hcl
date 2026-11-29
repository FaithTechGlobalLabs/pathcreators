# Offline test with mocked providers: the monitoring add-on's values (E14.S3).
mock_provider "helm" {}
mock_provider "kubernetes" {}
mock_provider "random" {}

variables {
  environment          = "staging"
  domain               = "staging.pathcreators.faithtech.com"
  gateway_source_cidrs = ["10.110.0.0/20"]
}

run "charts_are_pinned_to_exact_versions" {
  command = plan

  assert {
    condition     = can(regex("^[0-9]+\\.[0-9]+\\.[0-9]+$", helm_release.kube_prometheus_stack[0].version))
    error_message = "kube-prometheus-stack must be pinned to an exact version"
  }
  assert {
    condition     = can(regex("^[0-9]+\\.[0-9]+\\.[0-9]+$", helm_release.blackbox_exporter[0].version))
    error_message = "the blackbox exporter must be pinned to an exact version"
  }
}

run "only_platform_namespaces_may_add_monitoring_objects" {
  command = plan

  assert {
    condition = alltrue([
      for k in ["ruleNamespaceSelector", "serviceMonitorNamespaceSelector", "podMonitorNamespaceSelector", "probeNamespaceSelector", "scrapeConfigNamespaceSelector"] :
      yamldecode(helm_release.kube_prometheus_stack[0].values[0]).prometheus.prometheusSpec[k] == { matchLabels = { "pathcreators.io/monitoring" = "platform" } }
    ])
    error_message = "Prometheus must only read monitoring objects from namespaces labelled pathcreators.io/monitoring=platform"
  }
  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).alertmanager.alertmanagerSpec.alertmanagerConfigNamespaceSelector == { matchLabels = { "pathcreators.io/monitoring" = "platform" } }
    error_message = "AlertmanagerConfigs only from platform namespaces"
  }
  assert {
    condition     = !contains(yamldecode(helm_release.kube_prometheus_stack[0].values[0]).grafana.sidecar.dashboards.searchNamespace, "ALL")
    error_message = "Grafana must not load dashboards from every namespace"
  }
  assert {
    condition     = kubernetes_namespace_v1.monitoring[0].metadata[0].labels["pathcreators.io/monitoring"] == "platform" && kubernetes_namespace_v1.envoy_gateway.metadata[0].labels["pathcreators.io/monitoring"] == "platform"
    error_message = "the add-ons' own namespaces carry the platform monitoring label"
  }
}

run "exporters_can_be_fenced_to_prometheus" {
  command = plan

  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0])["prometheus-node-exporter"].hostNetwork == false
    error_message = "node-exporter on the host network escapes NetworkPolicy"
  }
  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).prometheusOperator.admissionWebhooks.enabled == false
    error_message = "with the operator fenced to Prometheus, the API server cannot call its webhook"
  }
  assert {
    condition = alltrue([
      for k in ["kube-state-metrics", "prometheus-node-exporter"] :
      can(yamldecode(helm_release.kube_prometheus_stack[0].values[0])[k].resources.requests.memory)
    ])
    error_message = "exporters need resource requests"
  }
}

run "prometheus_skips_unreachable_control_plane_parts" {
  command = plan

  assert {
    condition = alltrue([
      for k in ["ruleSelectorNilUsesHelmValues", "serviceMonitorSelectorNilUsesHelmValues", "podMonitorSelectorNilUsesHelmValues", "probeSelectorNilUsesHelmValues"] :
      yamldecode(helm_release.kube_prometheus_stack[0].values[0]).prometheus.prometheusSpec[k] == false
    ])
    error_message = "Prometheus must select the platform chart's monitors, probes and rules whatever their labels"
  }
  assert {
    condition = alltrue([
      for k in ["kubeControllerManager", "kubeScheduler", "kubeEtcd", "kubeProxy"] :
      yamldecode(helm_release.kube_prometheus_stack[0].values[0])[k].enabled == false
    ])
    error_message = "DOKS and k3s expose no control-plane metrics; scraping them only raises false alerts"
  }
  assert {
    condition     = !contains(keys(yamldecode(helm_release.kube_prometheus_stack[0].values[0]).prometheus.prometheusSpec), "storageSpec")
    error_message = "no volume unless prometheus_storage_size is set"
  }
}

run "grafana_admin_comes_from_the_named_secret" {
  command = plan

  assert {
    condition     = kubernetes_secret_v1.grafana_admin[0].metadata[0].name == "pathcreators-grafana-admin"
    error_message = "the Grafana admin Secret name is part of the go-live docs"
  }
  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).grafana.admin.existingSecret == "pathcreators-grafana-admin"
    error_message = "Grafana must read its admin login from the Secret"
  }
  assert {
    condition     = contains(yamldecode(helm_release.kube_prometheus_stack[0].values[0]).grafana.sidecar.dashboards.searchNamespace, "pathcreators-system")
    error_message = "Grafana must load the platform chart's dashboards from pathcreators-system"
  }
}

run "without_receivers_alerts_notify_nobody_and_watchdog_is_muted" {
  command = plan

  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).alertmanager.config.receivers[1] == { name = "oncall" }
    error_message = "the oncall receiver has no integrations until go-live"
  }
  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).alertmanager.config.route.routes[0].receiver == "null"
    error_message = "Watchdog must not page anyone"
  }
  assert {
    condition     = helm_release.observability[0].values[0] != "" && yamldecode(helm_release.observability[0].values[0]).opsStub.enabled == false
    error_message = "the ops stub is local staging only"
  }
}

run "local_staging_routes_to_the_webhook_stand_in" {
  command = plan

  variables {
    alert_webhook_url = "http://ops-stub.monitoring.svc:8080/alertmanager"
    ops_stub_enabled  = true
  }

  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).alertmanager.config.receivers[1].webhook_configs[0].url == "http://ops-stub.monitoring.svc:8080/alertmanager"
    error_message = "alerts must reach the local webhook receiver"
  }
  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).alertmanager.config.receivers[1].webhook_configs[0].send_resolved
    error_message = "resolved notifications too"
  }
}

run "go_live_receivers_read_credentials_from_files_not_the_config" {
  command = plan

  variables {
    prometheus_storage_size = "10Gi"
    alert_slack             = { channel = "#oncall", webhook_url = "https://hooks.slack.example/T000/B000/not-a-secret" }
    alert_email = {
      to        = "oncall@example.test"
      from      = "alerts@example.test"
      smarthost = "smtp.example.test:587"
      username  = "alerts"
      password  = "dummy"
    }
  }

  assert {
    condition     = !strcontains(helm_release.kube_prometheus_stack[0].values[0], "not-a-secret") && !strcontains(helm_release.kube_prometheus_stack[0].values[0], "dummy")
    error_message = "receiver credentials must never be in the Helm values"
  }
  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).alertmanager.config.receivers[1].slack_configs[0].api_url_file == "/etc/alertmanager/secrets/alertmanager-receivers/slack_webhook_url"
    error_message = "Slack reads its webhook URL from the mounted Secret"
  }
  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).alertmanager.config.receivers[1].email_configs[0].auth_password_file == "/etc/alertmanager/secrets/alertmanager-receivers/smtp_password"
    error_message = "email reads its SMTP password from the mounted Secret"
  }
  assert {
    condition     = kubernetes_secret_v1.alert_receivers[0].data["slack_webhook_url"] == var.alert_slack.webhook_url
    error_message = "the receivers Secret holds the Slack URL"
  }
  assert {
    condition     = yamldecode(helm_release.kube_prometheus_stack[0].values[0]).prometheus.prometheusSpec.storageSpec.volumeClaimTemplate.spec.resources.requests.storage == "10Gi"
    error_message = "DigitalOcean keeps Prometheus data on a volume"
  }
}

run "monitoring_can_be_switched_off" {
  command = plan

  variables {
    monitoring_enabled = false
  }

  assert {
    condition     = length(helm_release.kube_prometheus_stack) == 0 && length(helm_release.blackbox_exporter) == 0 && length(helm_release.observability) == 0
    error_message = "monitoring_enabled = false installs nothing"
  }
}
