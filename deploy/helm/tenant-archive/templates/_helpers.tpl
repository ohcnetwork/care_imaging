{{- define "archive.name" -}}care-imaging-{{ .Values.tenant.id }}-archive{{- end -}}
{{- define "archive.labels" -}}
app.kubernetes.io/name: care-imaging-archive
app.kubernetes.io/instance: {{ .Release.Name | quote }}
care-imaging/tenant: {{ .Values.tenant.id | quote }}
{{- end -}}
{{- define "archive.validate" -}}
{{- if .Values.production }}{{ fail "Production is blocked until Kubernetes runtime/security/restore validation is completed" }}{{ end -}}
{{- $id := required "tenant.id is required" .Values.tenant.id -}}
{{- if not (regexMatch "^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$" $id) }}{{ fail "tenant.id must be an explicit DNS label of at most 40 characters" }}{{ end -}}
{{- $namespace := required "tenant.namespace is required" .Values.tenant.namespace -}}
{{- if ne $namespace .Release.Namespace }}{{ fail "tenant.namespace must equal the explicit release namespace" }}{{ end -}}
{{- $secret := required "configuration.existingSecret is required; this chart never generates credentials" .Values.configuration.existingSecret -}}
{{- $key := required "configuration.key is required" .Values.configuration.key -}}
{{- if ne (int .Values.replicas) 1 }}{{ fail "Only one archive replica is validated" }}{{ end -}}
{{- if ne .Values.image "jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa" }}{{ fail "Only the pinned validated Orthanc distribution is supported by this chart" }}{{ end -}}
{{- if not .Values.networkPolicy.trustedGateway.namespaceLabels }}{{ fail "trusted gateway namespaceLabels are required" }}{{ end -}}
{{- if not .Values.networkPolicy.trustedGateway.podLabels }}{{ fail "trusted gateway podLabels are required" }}{{ end -}}
{{- if ne (get .Values.networkPolicy.trustedGateway.podLabels "care-imaging/tenant") $id }}{{ fail "trusted gateway must carry this tenant's care-imaging/tenant label" }}{{ end -}}
{{- if or (not .Values.networkPolicy.dns.namespaceLabels) (not .Values.networkPolicy.dns.podLabels) }}{{ fail "DNS namespace and pod selectors are required" }}{{ end -}}
{{- range $kind := list "postgres" "s3" -}}
{{- $target := index $.Values.networkPolicy $kind -}}
{{- $cidr := required (printf "networkPolicy.%s.cidr is required" $kind) $target.cidr -}}
{{- if or (not (regexMatch "^([0-9]{1,3}\\.){3}[0-9]{1,3}/([1-9]|[12][0-9]|3[0-2])$" $cidr)) (eq $cidr "0.0.0.0/0") }}{{ fail "Only explicit bounded IPv4 destination CIDRs are supported; wildcard egress is forbidden" }}{{ end -}}
{{- if or (lt (int $target.port) 1) (gt (int $target.port) 65535) }}{{ fail "External endpoint ports must be explicit valid TCP ports" }}{{ end -}}
{{- end -}}
{{- end -}}
