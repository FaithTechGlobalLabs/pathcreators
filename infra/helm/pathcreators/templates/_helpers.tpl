{{/* Common labels. */}}
{{- define "pathcreators.labels" -}}
app.kubernetes.io/part-of: pathcreators
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/version: {{ .Values.image.tag | default .Chart.AppVersion | quote }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
pathcreators.io/environment: {{ .Values.environmentLabel | quote }}
{{- end }}

{{/* Selector labels for one component: include "pathcreators.selector" (list $ "api"). */}}
{{- define "pathcreators.selector" -}}
{{- $root := index . 0 -}}
app.kubernetes.io/name: pathcreators
app.kubernetes.io/instance: {{ $root.Release.Name }}
app.kubernetes.io/component: {{ index . 1 }}
{{- end }}

{{- define "pathcreators.fullname" -}}
{{- $root := index . 0 -}}
{{- printf "%s-%s" $root.Release.Name (index . 1) | trunc 63 | trimSuffix "-" -}}
{{- end }}

{{/* Image reference: include "pathcreators.image" (list $ "backend"). */}}
{{- define "pathcreators.image" -}}
{{- $root := index . 0 -}}
{{- $name := index . 1 -}}
{{- $repo := index $root.Values.image $name -}}
{{- $tag := required "image.tag is required (the git SHA); scripts/helm-deploy.sh sets it" $root.Values.image.tag -}}
{{- $digest := index $root.Values.image.digests $name -}}
{{- $registry := trimSuffix "/" $root.Values.image.registry -}}
{{- if $digest -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" $digest) -}}
{{- fail (printf "image.digests.%s must look like sha256:<64 hex>" $name) -}}
{{- end -}}
{{- printf "%s/%s@%s" $registry $repo $digest -}}
{{- else -}}
{{- printf "%s/%s:%s" $registry $repo $tag -}}
{{- end -}}
{{- end }}

{{/* The secrets volume: include "pathcreators.secretsVolume" (list $ <component>), with
<component> api, gateway, worker or migrate. A source whose `podKeys` is a list gives
long-running pods only those keys and the migration Job every key, so the schema owner's
database_migrations_url never reaches api, gateway or worker. A source whose `podKeys` is a
map gives each component only its own `required` keys (the pod won't start without them)
and `optional` keys (mounted when present), and nothing to a component it doesn't name
(F-01). An optional third element adds sources for that pod only (the worker's
teams-database credentials): (list $ "worker" $extraSources). A fourth element, true, adds
the pod's ServiceAccount token, CA and namespace at kubernetes.io/serviceaccount/ (the
worker): the usual token mount would land inside this read-only volume (/var/run is /run)
and fail, so the token is projected here instead, at the path client libraries read. */}}
{{- define "pathcreators.secretsVolume" -}}
{{- $root := index . 0 -}}
{{- $component := index . 1 -}}
{{- if not (has $component (list "api" "gateway" "worker" "migrate")) -}}
{{- fail (printf "pathcreators.secretsVolume: unknown component %v" $component) -}}
{{- end -}}
{{- $allKeys := eq $component "migrate" -}}
{{- $extra := list -}}
{{- $token := false -}}
{{- if gt (len .) 2 }}{{ $extra = index . 2 | default list }}{{ end -}}
{{- if gt (len .) 3 }}{{ $token = index . 3 }}{{ end -}}
- name: secrets
  projected:
    defaultMode: 0440
    sources:
      {{- range $root.Values.secrets.sources }}
      {{- if kindIs "map" .podKeys }}
      {{- $keys := index .podKeys $component | default dict }}
      {{- $required := $keys.required | default list }}
      {{- $optional := $keys.optional | default list }}
      {{- range $required }}
      {{- if has . $optional }}
      {{- fail (printf "secrets.sources: %s is both required and optional for %s" . $component) }}
      {{- end }}
      {{- end }}
      {{- if $required }}
      - secret:
          name: {{ .name }}
          optional: {{ .optional | default false }}
          items:
            {{- range $required }}
            - { key: {{ . }}, path: {{ . }} }
            {{- end }}
      {{- end }}
      {{- if $optional }}
      - secret:
          name: {{ .name }}
          optional: true
          items:
            {{- range $optional }}
            - { key: {{ . }}, path: {{ . }} }
            {{- end }}
      {{- end }}
      {{- else }}
      - secret:
          name: {{ .name }}
          optional: {{ .optional | default false }}
          {{- if and (not $allKeys) .podKeys }}
          items:
            {{- range .podKeys }}
            - { key: {{ . }}, path: {{ . }} }
            {{- end }}
          {{- end }}
      {{- end }}
      {{- end }}
      {{- range $extra }}
      - secret:
          name: {{ .name }}
          optional: {{ .optional | default false }}
          {{- with .items }}
          items:
            {{- range . }}
            - { key: {{ .key | quote }}, path: {{ .path | default .key | quote }} }
            {{- end }}
          {{- end }}
      {{- end }}
      {{- if $token }}
      - serviceAccountToken:
          path: kubernetes.io/serviceaccount/token
          expirationSeconds: 3607
      - configMap:
          name: kube-root-ca.crt
          items:
            - { key: ca.crt, path: kubernetes.io/serviceaccount/ca.crt }
      - downwardAPI:
          items:
            - path: kubernetes.io/serviceaccount/namespace
              fieldRef: { apiVersion: v1, fieldPath: metadata.namespace }
      {{- end }}
- name: tmp
  emptyDir:
    sizeLimit: 64Mi
{{- end }}

{{- define "pathcreators.secretsMount" -}}
- name: secrets
  mountPath: {{ .Values.secrets.mountPath }}
  readOnly: true
- name: tmp
  mountPath: /tmp
{{- end }}

{{/* Environment shared by every backend container. */}}
{{- define "pathcreators.backendEnv" -}}
- name: PATHCREATORS_ENVIRONMENT
  value: {{ .Values.environment | quote }}
- name: PATHCREATORS_LOG_LEVEL
  value: {{ .Values.logLevel | quote }}
- name: PATHCREATORS_SECRETS_DIR
  value: {{ .Values.secrets.mountPath | quote }}
# X-Forwarded-For/Proto are trusted only from these ranges (the Envoy proxies, on the pod
# network). The API reads PATHCREATORS_TRUSTED_PROXY_CIDRS; the AI gateway runs uvicorn with
# --forwarded-allow-ips "$FORWARDED_ALLOW_IPS" (docker/entrypoint.sh), so its client address,
# which the token-misuse flags hash per network (E12.S3), is the real client's, never Envoy's.
# Keep both.
- name: PATHCREATORS_TRUSTED_PROXY_CIDRS
  value: {{ join "," .Values.trustedProxyCIDRs | quote }}
- name: FORWARDED_ALLOW_IPS
  value: {{ join "," .Values.trustedProxyCIDRs | quote }}
{{- with (include "pathcreators.publicBaseUrl" .) }}
# Where people open the web app; sign-in links point here (https outside local dev).
- name: PATHCREATORS_AUTH_PUBLIC_BASE_URL
  value: {{ . | quote }}
{{- end }}
{{- if and .Values.routes.gatewaySubdomain (not .Values.environmentConfigMap) }}
# The AI gateway's address, which `creator setup` writes into Claude Code (the gateway
# HTTPRoute's host). With environmentConfigMap, that ConfigMap provides it.
- name: PATHCREATORS_GATEWAY_PUBLIC_URL
  value: {{ printf "https://%s.%s" .Values.routes.gatewaySubdomain .Values.domain | quote }}
{{- end }}
# Outgoing email (sign-in links). Without a host the API keeps its Mailpit default, which
# staging and production refuse at start-up: unset means "not live yet", never "silently
# dropping mail". The password is the secret file smtp_password; with one set, staging and
# production also refuse plain SMTP (starttls or ssl).
{{- if and .Values.email.smtp.starttls .Values.email.smtp.ssl }}
{{- fail "email.smtp: set starttls or ssl, not both" }}
{{- end }}
{{- with .Values.email.smtp.host }}
{{- if and (has $.Values.environmentLabel (list "staging" "production")) (regexMatch "(?i)(\\.invalid|\\.test|\\.example|\\.localhost|^localhost)\\.?$" .) }}
{{- fail (printf "email.smtp.host %q is a placeholder: set the email provider's SMTP host for %s" . $.Values.environmentLabel) }}
{{- end }}
- name: PATHCREATORS_SMTP_HOST
  value: {{ . | quote }}
{{- end }}
- name: PATHCREATORS_SMTP_PORT
  value: {{ .Values.email.smtp.port | quote }}
{{- with .Values.email.smtp.username }}
- name: PATHCREATORS_SMTP_USERNAME
  value: {{ . | quote }}
{{- end }}
- name: PATHCREATORS_SMTP_STARTTLS
  value: {{ .Values.email.smtp.starttls | quote }}
- name: PATHCREATORS_SMTP_SSL
  value: {{ .Values.email.smtp.ssl | quote }}
- name: PATHCREATORS_EMAIL_FROM_ADDRESS
  value: {{ required "email.fromAddress is required" .Values.email.fromAddress | quote }}
- name: PATHCREATORS_EMAIL_FROM_NAME
  value: {{ .Values.email.fromName | quote }}
{{- if .Values.worker.enabled }}
# The worker owns outbox dispatch (pathcreators/jobs/README.md): the API only queues it, and
# neither retries in process nor drains at start-up.
- name: PATHCREATORS_JOBS_OUTBOX_VIA_WORKER
  value: "true"
- name: PATHCREATORS_OUTBOX_IN_PROCESS_RETRY
  value: "false"
- name: PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP
  value: "false"
{{- end }}
{{- end }}

{{/* Environment for the worker only: the orchestrator runs there and nowhere else. */}}
{{- define "pathcreators.workerEnv" -}}
{{- if ge (int .Values.worker.shutdownGraceSeconds) (int .Values.worker.terminationGracePeriodSeconds) }}
{{- fail "worker.shutdownGraceSeconds must be shorter than worker.terminationGracePeriodSeconds, or the kubelet kills jobs before they are cancelled cleanly" }}
{{- end }}
# /healthz on the pod IP (the kubelet probes it; NetworkPolicy admits nobody else).
- name: PATHCREATORS_JOBS_HEALTH_HOST
  value: "0.0.0.0"
- name: PATHCREATORS_JOBS_SHUTDOWN_GRACE_SECONDS
  value: {{ .Values.worker.shutdownGraceSeconds | quote }}
{{- with .Values.worker.jobsPoolSize }}
- name: PATHCREATORS_JOBS_POOL_SIZE
  value: {{ . | quote }}
{{- end }}
{{- with .Values.worker.jobsConcurrency }}
- name: PATHCREATORS_JOBS_CONCURRENCY
  value: {{ . | quote }}
{{- end }}
- name: PATHCREATORS_ORCHESTRATOR_ENABLED
  value: {{ .Values.worker.orchestrator.enabled | quote }}
{{- with .Values.worker.orchestrator.teamsDatabaseCaFile }}
- name: PATHCREATORS_TEAMS_DATABASE_CA_FILE
  value: {{ . | quote }}
{{- end }}
{{- with .Values.worker.orchestrator.teamsDatabaseHost }}
- name: PATHCREATORS_TEAMS_DATABASE_HOST
  value: {{ . | quote }}
{{- end }}
{{- with .Values.worker.orchestrator.teamsDatabasePort }}
- name: PATHCREATORS_TEAMS_DATABASE_PORT
  value: {{ . | quote }}
{{- end }}
{{- range $key, $value := .Values.worker.orchestrator.extraEnv }}
- name: {{ $key }}
  value: {{ $value | quote }}
{{- end }}
{{- end }}

{{/* The AI gateway's draining and connection settings (E14.S2). */}}
{{- define "pathcreators.gatewayEnv" -}}
{{- $g := .Values.gateway }}
- name: PATHCREATORS_GATEWAY_DRAIN_PROPAGATION_SECONDS
  value: {{ $g.drain.propagationSeconds | quote }}
- name: PATHCREATORS_GATEWAY_DRAIN_SECONDS
  value: {{ $g.drain.seconds | quote }}
- name: PATHCREATORS_GATEWAY_DRAIN_CUTOFF_SECONDS
  value: {{ $g.drain.cutoffSeconds | quote }}
- name: PATHCREATORS_GATEWAY_KEEP_ALIVE_SECONDS
  value: {{ $g.keepAliveSeconds | quote }}
{{- with $g.accessCacheSeconds }}
- name: PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS
  value: {{ . | quote }}
{{- end }}
{{- with $g.databasePoolSize }}
- name: PATHCREATORS_DATABASE_POOL_SIZE
  value: {{ . | quote }}
{{- end }}
{{- if not (kindIs "invalid" $g.databaseMaxOverflow) }}
- name: PATHCREATORS_DATABASE_MAX_OVERFLOW
  value: {{ $g.databaseMaxOverflow | quote }}
{{- end }}
- name: PATHCREATORS_GATEWAY_UPSTREAM_MAX_CONNECTIONS
  value: {{ $g.upstream.maxConnections | quote }}
- name: PATHCREATORS_GATEWAY_UPSTREAM_MAX_KEEPALIVE_CONNECTIONS
  value: {{ $g.upstream.maxKeepaliveConnections | quote }}
- name: PATHCREATORS_GATEWAY_UPSTREAM_KEEPALIVE_EXPIRY_SECONDS
  value: {{ $g.upstream.keepaliveExpirySeconds | quote }}
{{- range $key, $value := $g.extraEnv }}
- name: {{ $key }}
  value: {{ $value | quote }}
{{- end }}
{{- end }}

{{/* Metrics and error reporting (E14.S3). The DSN is the secret file sentry_dsn; without it
Sentry stays off. */}}
{{- define "pathcreators.observabilityEnv" -}}
{{- with .Values.observability.metricsPort }}
- name: PATHCREATORS_METRICS_PORT
  value: {{ . | quote }}
{{- end }}
- name: PATHCREATORS_SENTRY_RELEASE
  value: {{ .Values.image.tag | default .Chart.AppVersion | quote }}
- name: PATHCREATORS_SENTRY_TRACES_SAMPLE_RATE
  value: {{ .Values.observability.sentry.tracesSampleRate | quote }}
{{- if .Values.observability.debugEndpoints }}
{{- if eq .Values.environmentLabel "production" }}
{{- fail "observability.debugEndpoints must stay off in production" }}
{{- end }}
- name: PATHCREATORS_OBSERVABILITY_DEBUG_ENDPOINTS
  value: "true"
{{- end }}
{{- end }}

{{/* Optional event defaults (E04.S2): only the ones set. */}}
{{- define "pathcreators.eventsEnv" -}}
{{- with .Values.events.defaultTimezone }}
- name: PATHCREATORS_EVENTS_DEFAULT_TIMEZONE
  value: {{ . | quote }}
{{- end }}
{{- range $key, $env := dict "aiTokensPerHour" "AI_TOKENS_PER_HOUR" "aiRequestsPerHour" "AI_REQUESTS_PER_HOUR" "aiConcurrentBuilders" "AI_CONCURRENT_BUILDERS" "designRequestsPerHour" "DESIGN_REQUESTS_PER_HOUR" "peakFactor" "PEAK_FACTOR" }}
{{- $value := index $.Values.events.capacity $key }}
{{- if not (kindIs "invalid" $value) }}
- name: PATHCREATORS_CAPACITY_{{ $env }}
  value: {{ $value | toString | quote }}
{{- end }}
{{- end }}
{{- end }}

{{/* Environment variables Terraform knows and the chart cannot (envFrom). */}}
{{- define "pathcreators.backendEnvFrom" -}}
{{- with .Values.environmentConfigMap -}}
envFrom:
  - configMapRef:
      name: {{ . }}
{{- end }}
{{- end }}

{{/* The public base URL: publicBaseUrl, else https://<domain>, else nothing when an
environmentConfigMap (Terraform) provides PATHCREATORS_AUTH_PUBLIC_BASE_URL. */}}
{{- define "pathcreators.publicBaseUrl" -}}
{{- $url := .Values.publicBaseUrl -}}
{{- if and (not $url) (not .Values.environmentConfigMap) -}}
{{- $url = printf "https://%s" (required "domain is required" .Values.domain) -}}
{{- end -}}
{{- if and $url (not (hasPrefix "https://" $url)) -}}
{{- fail "publicBaseUrl must be an https:// URL" -}}
{{- end -}}
{{- $url -}}
{{- end }}

{{/* Pod settings shared by every pod. The ServiceAccount token stays unmounted unless the
caller says otherwise: (list $ true) for the worker, the only pod that talks to the cluster. */}}
{{- define "pathcreators.podSpecCommon" -}}
{{- $root := . -}}
{{- $automount := false -}}
{{- if kindIs "slice" . }}{{ $root = index . 0 }}{{ $automount = index . 1 }}{{ end -}}
{{- with $root -}}
automountServiceAccountToken: {{ $automount }}
# No Docker-link env vars: a Service named pathcreators-api would otherwise inject
# PATHCREATORS_API_PORT=tcp://… and collide with the app's PATHCREATORS_* settings.
enableServiceLinks: false
securityContext: {{- toYaml .Values.podSecurityContext | nindent 2 }}
{{- with .Values.imagePullSecrets }}
imagePullSecrets: {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .Values.nodeSelector }}
nodeSelector: {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .Values.tolerations }}
tolerations: {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}
{{- end }}

{{/* Rule and dashboard files are written for the default release (namespace
pathcreators-system, release pathcreators) so promtool can test them as they are. This
rewrites those names for the actual release:
include "pathcreators.monitoringNames" (list $ <file content>). */}}
{{- define "pathcreators.monitoringNames" -}}
{{- $root := index . 0 -}}
{{- $ns := $root.Release.Namespace -}}
{{- $rel := $root.Release.Name -}}
{{- index . 1
  | replace "probe/pathcreators-system/pathcreators-uptime" (printf "probe/%s/%s-uptime" $ns $rel)
  | replace "httproute/pathcreators-system/" (printf "httproute/%s/" $ns)
  | replace "namespace=\"pathcreators-system\"" (printf "namespace=\"%s\"" $ns)
  | replace "deployment=\"pathcreators-" (printf "deployment=\"%s-" $rel)
  | replace "job=\"pathcreators-api\"" (printf "job=\"%s-api\"" $rel)
-}}
{{- end }}
