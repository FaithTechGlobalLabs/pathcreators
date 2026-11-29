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

{{/* The secrets volume: every source Secret projected into one directory, one file per key. */}}
{{/* The secrets volume. include "pathcreators.secretsVolume" (list $ true) for the
migration Job, which gets every key; long-running pods (false) get only a source's
`podKeys` when it lists them, so the schema owner's database_migrations_url never reaches
api, gateway or worker. */}}
{{- define "pathcreators.secretsVolume" -}}
{{- $root := index . 0 -}}
{{- $allKeys := index . 1 -}}
- name: secrets
  projected:
    defaultMode: 0440
    sources:
      {{- range $root.Values.secrets.sources }}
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
# X-Forwarded-For/Proto are trusted only from these ranges (the Envoy proxies). The app
# reads PATHCREATORS_TRUSTED_PROXY_CIDRS; FORWARDED_ALLOW_IPS is uvicorn's name, still used
# by the gateway placeholder (docker/entrypoint.sh). Keep both for one release.
- name: PATHCREATORS_TRUSTED_PROXY_CIDRS
  value: {{ join "," .Values.trustedProxyCIDRs | quote }}
- name: FORWARDED_ALLOW_IPS
  value: {{ join "," .Values.trustedProxyCIDRs | quote }}
{{- with (include "pathcreators.publicBaseUrl" .) }}
# Where people open the web app; sign-in links point here (https outside local dev).
- name: PATHCREATORS_AUTH_PUBLIC_BASE_URL
  value: {{ . | quote }}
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

{{- define "pathcreators.podSpecCommon" -}}
automountServiceAccountToken: false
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
