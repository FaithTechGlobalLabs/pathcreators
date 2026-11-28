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
{{- define "pathcreators.secretsVolume" -}}
- name: secrets
  projected:
    defaultMode: 0440
    sources:
      {{- range .Values.secrets.sources }}
      - secret:
          name: {{ .name }}
          optional: {{ .optional | default false }}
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
# uvicorn trusts X-Forwarded-For/Proto only from these ranges (the Envoy proxies).
- name: FORWARDED_ALLOW_IPS
  value: {{ join "," .Values.trustedProxyCIDRs | quote }}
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
