{{/* Labels on every object. managed-by is what the orchestrator prunes by. */}}
{{- define "team.labels" -}}
app.kubernetes.io/part-of: pathcreators
app.kubernetes.io/managed-by: {{ .Values.managedBy | quote }}
{{- end }}

{{- define "team.mode" -}}
{{- if not (has .Values.mode (list "team" "event" "cluster")) -}}
{{- fail (printf "mode must be team, event or cluster, not %q" .Values.mode) -}}
{{- end -}}
{{- .Values.mode -}}
{{- end }}

{{- define "team.ns" -}}
{{- required "team.namespace is required (mode=team)" .Values.team.namespace -}}
{{- end }}

{{/* CEL: (dict "var" "object" "labels" map) -> the object has every one of the labels.
     Must match _labels_match() in pathcreators/integrations/kubernetes/team_namespace.py. */}}
{{- define "team.labelsMatch" -}}
{{- $var := .var -}}
{{- $parts := list (printf "has(%s.metadata.labels)" $var) -}}
{{- range $k, $v := .labels -}}
{{- $parts = append $parts (printf "'%s' in %s.metadata.labels && %s.metadata.labels['%s'] == '%s'" $k $var $var $k $v) -}}
{{- end -}}
({{ join " && " $parts }})
{{- end }}
