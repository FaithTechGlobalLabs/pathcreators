# Monitoring add-on (E14.S3): kube-prometheus-stack (Prometheus Operator, Prometheus,
# Alertmanager, Grafana, kube-state-metrics, node-exporter), the blackbox exporter for
# uptime checks, and a small local chart with the Envoy scrape config, the cluster
# dashboard and a NetworkPolicy. The same charts, versions and values on k3d and
# DigitalOcean; only sizes, retention and receivers differ. The platform chart adds its
# own ServiceMonitor, alert rules, probes and dashboards (infra/helm/pathcreators).

locals {
  monitoring_namespace = "monitoring"
  grafana_admin_secret = "pathcreators-grafana-admin"
  grafana_secret_keys  = { user = "admin-user", pass = "admin-password" }
  receivers_secret     = "alertmanager-receivers"
  receivers_mount      = "/etc/alertmanager/secrets/${local.receivers_secret}"

  # Only namespaces carrying this label may add ServiceMonitors, PodMonitors, Probes,
  # rules, scrape configs or Grafana dashboards. Platform namespaces get it from Terraform;
  # team namespaces (E07) must never carry it, so a team cannot inject alerts, scrape
  # targets or dashboards.
  platform_monitoring_selector = { matchLabels = local.monitoring_namespace_label }

  # Alertmanager receivers. Local staging: the ops stub's webhook. Go-live: email and/or
  # Slack (credentials as files from the receivers Secret, never in the config).
  oncall_receiver = merge(
    { name = "oncall" },
    var.alert_webhook_url == null ? {} : {
      webhook_configs = [{ url = var.alert_webhook_url, send_resolved = true }]
    },
    var.alert_slack == null ? {} : {
      slack_configs = [{
        api_url_file  = "${local.receivers_mount}/slack_webhook_url"
        channel       = var.alert_slack.channel
        send_resolved = true
        title         = "{{ .Status | toUpper }} {{ .CommonLabels.alertname }} ({{ .CommonLabels.severity }})"
        text          = "{{ range .Alerts }}{{ .Annotations.summary }}\n{{ end }}"
      }]
    },
    var.alert_email == null ? {} : {
      email_configs = [{
        to                 = var.alert_email.to
        from               = var.alert_email.from
        smarthost          = var.alert_email.smarthost
        auth_username      = var.alert_email.username
        auth_password_file = "${local.receivers_mount}/smtp_password"
        require_tls        = true
        send_resolved      = true
      }]
    },
  )

  alertmanager_config = {
    route = {
      receiver        = "oncall"
      group_by        = ["alertname", "namespace", "severity"]
      group_wait      = var.alert_group_wait
      group_interval  = var.alert_group_interval
      repeat_interval = "4h"
      routes = [
        # Watchdog always fires (it proves the pipeline works); InfoInhibitor only mutes.
        { receiver = "null", matchers = ["alertname = \"Watchdog\""] },
        { receiver = "null", matchers = ["alertname = \"InfoInhibitor\""] },
      ]
    }
    inhibit_rules = [{
      source_matchers = ["severity = \"critical\""]
      target_matchers = ["severity =~ \"warning|info\""]
      equal           = ["alertname", "namespace"]
    }]
    receivers = [{ name = "null" }, local.oncall_receiver]
  }

  prometheus_storage = var.prometheus_storage_size == null ? {} : {
    storageSpec = {
      volumeClaimTemplate = {
        spec = {
          accessModes = ["ReadWriteOnce"]
          resources   = { requests = { storage = var.prometheus_storage_size } }
        }
      }
    }
  }
}

resource "kubernetes_namespace_v1" "monitoring" {
  count = var.monitoring_enabled ? 1 : 0

  metadata {
    name   = local.monitoring_namespace
    labels = merge(local.labels, local.monitoring_namespace_label)
  }
}

# Grafana's admin login. Read it with:
#   kubectl -n monitoring get secret pathcreators-grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d
resource "random_password" "grafana_admin" {
  count = var.monitoring_enabled ? 1 : 0

  length  = 32
  special = false
}

resource "kubernetes_secret_v1" "grafana_admin" {
  count = var.monitoring_enabled ? 1 : 0

  metadata {
    name      = local.grafana_admin_secret
    namespace = kubernetes_namespace_v1.monitoring[0].metadata[0].name
    labels    = local.labels
  }
  data = {
    "admin-user"     = "admin"
    "admin-password" = random_password.grafana_admin[0].result
  }
}

# Receiver credentials, mounted into Alertmanager as files (slack_webhook_url, smtp_password).
resource "kubernetes_secret_v1" "alert_receivers" {
  count = var.monitoring_enabled ? 1 : 0

  metadata {
    name      = local.receivers_secret
    namespace = kubernetes_namespace_v1.monitoring[0].metadata[0].name
    labels    = local.labels
  }
  data = merge(
    var.alert_slack == null ? {} : { slack_webhook_url = var.alert_slack.webhook_url },
    var.alert_email == null ? {} : { smtp_password = var.alert_email.password },
  )
}

resource "helm_release" "kube_prometheus_stack" {
  count = var.monitoring_enabled ? 1 : 0

  name       = "monitoring"
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "kube-prometheus-stack"
  version    = var.kube_prometheus_stack_chart_version
  namespace  = kubernetes_namespace_v1.monitoring[0].metadata[0].name
  timeout    = 900

  values = [yamlencode({
    fullnameOverride = "kps"
    crds             = { enabled = true }

    # Managed control planes (DOKS) and k3s expose no scheduler, controller-manager, etcd
    # or kube-proxy metrics; scraping them would only raise false alerts.
    kubeControllerManager = { enabled = false }
    kubeScheduler         = { enabled = false }
    kubeEtcd              = { enabled = false }
    kubeProxy             = { enabled = false }
    windowsMonitoring     = { enabled = false }
    defaultRules = {
      create = true
      rules = {
        etcd                   = false
        kubeControllerManager  = false
        kubeSchedulerAlerting  = false
        kubeSchedulerRecording = false
        kubeProxy              = false
        windows                = false
      }
    }

    prometheusOperator = {
      nodeSelector = var.system_node_selector
      # No admission webhook: the API server would have to reach the operator, which only
      # Prometheus may (NetworkPolicy). Rules are checked with promtool in CI instead.
      admissionWebhooks = { enabled = false }
      tls               = { enabled = false }
      resources = {
        requests = { cpu = "20m", memory = "64Mi" }
        limits   = { memory = "256Mi" }
      }
      prometheusConfigReloader = {
        resources = {
          requests = { cpu = "5m", memory = "16Mi" }
          limits   = { memory = "64Mi" }
        }
      }
    }

    prometheus = {
      prometheusSpec = merge({
        replicas           = 1
        retention          = var.prometheus_retention
        retentionSize      = var.prometheus_retention_size
        scrapeInterval     = var.scrape_interval
        evaluationInterval = var.scrape_interval
        nodeSelector       = var.system_node_selector
        resources = {
          requests = { cpu = "100m", memory = var.prometheus_memory_request }
          limits   = { memory = var.prometheus_memory_limit }
        }
        # Pick up ServiceMonitors, PodMonitors, Probes, rules and scrape configs whatever
        # their labels (the platform chart ships its own), but only from platform namespaces.
        ruleSelectorNilUsesHelmValues           = false
        serviceMonitorSelectorNilUsesHelmValues = false
        podMonitorSelectorNilUsesHelmValues     = false
        probeSelectorNilUsesHelmValues          = false
        scrapeConfigSelectorNilUsesHelmValues   = false
        ruleNamespaceSelector                   = local.platform_monitoring_selector
        serviceMonitorNamespaceSelector         = local.platform_monitoring_selector
        podMonitorNamespaceSelector             = local.platform_monitoring_selector
        probeNamespaceSelector                  = local.platform_monitoring_selector
        scrapeConfigNamespaceSelector           = local.platform_monitoring_selector
        externalLabels                          = { environment = var.environment }
      }, local.prometheus_storage)
    }

    alertmanager = {
      config = local.alertmanager_config
      alertmanagerSpec = {
        replicas     = 1
        retention    = "120h"
        nodeSelector = var.system_node_selector
        secrets      = [local.receivers_secret]
        # AlertmanagerConfig objects only from platform namespaces too.
        alertmanagerConfigNamespaceSelector = local.platform_monitoring_selector
        resources = {
          requests = { cpu = "10m", memory = "32Mi" }
          limits   = { memory = "128Mi" }
        }
      }
    }

    grafana = {
      fullnameOverride = "grafana"
      admin = {
        existingSecret = local.grafana_admin_secret
        userKey        = local.grafana_secret_keys.user
        passwordKey    = local.grafana_secret_keys.pass
      }
      nodeSelector              = var.system_node_selector
      defaultDashboardsTimezone = "utc"
      persistence               = { enabled = false } # dashboards are code; nothing to keep
      resources = {
        requests = { cpu = "20m", memory = "128Mi" }
        limits   = { memory = "384Mi" }
      }
      sidecar = {
        dashboards = {
          enabled    = true
          label      = "grafana_dashboard"
          labelValue = "1"
          # Only platform namespaces (the sidecar takes a list, not a label selector).
          searchNamespace  = var.monitoring_platform_namespaces
          folderAnnotation = "grafana_folder"
          provider         = { foldersFromFilesStructure = true }
        }
        resources = {
          requests = { cpu = "5m", memory = "48Mi" }
          limits   = { memory = "128Mi" }
        }
      }
      "grafana.ini" = {
        analytics        = { check_for_updates = false, reporting_enabled = false }
        users            = { allow_sign_up = false }
        "auth.anonymous" = { enabled = false }
      }
    }

    "kube-state-metrics" = {
      nodeSelector = var.system_node_selector
      resources = {
        requests = { cpu = "10m", memory = "48Mi" }
        limits   = { memory = "192Mi" }
      }
      # Node pool and team-route labels for the cluster dashboard.
      metricLabelsAllowlist = [
        "nodes=[pathcreators.io/pool]",
        "namespaces=[pathcreators.io/team-routes]",
      ]
    }

    # One per node, including the tainted teams pool.
    "prometheus-node-exporter" = {
      tolerations = [{ operator = "Exists" }]
      # A pod IP instead of the node's: on the host network the NetworkPolicy cannot apply,
      # and :9100 would answer every pod on the node, team pods included. (node_network_*
      # then describes the pod's interface; nothing here uses it.)
      hostNetwork = false
      resources = {
        requests = { cpu = "10m", memory = "24Mi" }
        limits   = { memory = "64Mi" }
      }
    }
  })]

  depends_on = [kubernetes_secret_v1.grafana_admin, kubernetes_secret_v1.alert_receivers]
}

resource "helm_release" "blackbox_exporter" {
  count = var.monitoring_enabled ? 1 : 0

  name       = "blackbox-exporter"
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "prometheus-blackbox-exporter"
  version    = var.blackbox_exporter_chart_version
  namespace  = kubernetes_namespace_v1.monitoring[0].metadata[0].name
  timeout    = 300

  values = [yamlencode({
    fullnameOverride = "blackbox-exporter"
    nodeSelector     = var.system_node_selector
    resources = {
      requests = { cpu = "10m", memory = "16Mi" }
      limits   = { memory = "64Mi" }
    }
    config = {
      modules = {
        http_2xx = {
          prober  = "http"
          timeout = "5s"
          http = {
            preferred_ip_protocol = "ip4"
            valid_status_codes    = [200]
            tls_config            = { insecure_skip_verify = var.blackbox_insecure_tls }
          }
        }
        # The API health endpoint answers 200 with "degraded" when the database is down.
        http_healthy = {
          prober  = "http"
          timeout = "5s"
          http = {
            preferred_ip_protocol           = "ip4"
            valid_status_codes              = [200]
            fail_if_body_not_matches_regexp = ["\"status\":\\s*\"healthy\""]
            tls_config                      = { insecure_skip_verify = var.blackbox_insecure_tls }
          }
        }
      }
    }
  })]

  depends_on = [helm_release.kube_prometheus_stack]
}

resource "helm_release" "observability" {
  count = var.monitoring_enabled ? 1 : 0

  name      = "pathcreators-observability"
  chart     = "${path.module}/charts/observability"
  namespace = kubernetes_namespace_v1.monitoring[0].metadata[0].name

  values = [yamlencode({
    # Terraform does not notice edits to a local chart's files; this value does.
    chartChecksum  = local.observability_chart_checksum
    nodeSelector   = var.system_node_selector
    scrapeInterval = var.scrape_interval
    envoy = {
      namespace           = kubernetes_namespace_v1.envoy_gateway.metadata[0].name
      controllerNamespace = kubernetes_namespace_v1.envoy_gateway.metadata[0].name
    }
    opsStub = {
      enabled = var.ops_stub_enabled
      image   = var.ops_stub_image
    }
  })]

  depends_on = [helm_release.kube_prometheus_stack, helm_release.platform_gateway]
}
