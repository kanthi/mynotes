---
title: 'Project: Hardened Supply-Chain Pipeline, Helm Library Chart & Detection-as-Code'
---

# Project: Hardened Supply-Chain Pipeline, Helm Library Chart & Detection-as-Code

Deploying signed containers into an insecure Pod spec—or running unmonitored workloads in production—leaves the software supply chain exposed at runtime. This project integrates three layers into a single GitOps workflow: a hardened CI pipeline producing SBOMs and Cosign-signed images verified by **Kyverno**, a shared **Helm Library Chart** enforcing baseline Kubernetes security contexts across all microservices, and **Detection-as-Code** managing **Falco** runtime rules and **Prometheus** alerts through Git pull requests.

## Supply-Chain Verification with Syft, Cosign, and Kyverno

Every container image built in CI generates an SPDX SBOM, undergoes vulnerability scanning, and receives a keyless Cosign signature and provenance attestation. On the cluster, a Kyverno `ClusterPolicy` blocks any Pod referencing an unsigned image or a mutable tag:

```yaml
apiVersion: kyverno.io/v1
kind: ClusterPolicy
metadata:
  name: verify-signed-workload-images
spec:
  validationFailureAction: Enforce
  background: false
  webhookTimeoutSeconds: 15
  rules:
    - name: check-cosign-oidc-signature
      match:
        any:
          - resources:
              kinds: ["Pod"]
              namespaces: ["apps-*", "payments-*"]
      exclude:
        any:
          - resources:
              namespaces: ["kube-system", "flux-system", "kyverno"]
      verifyImages:
        - imageReferences:
            - "ghcr.io/org/*"
          attestors:
            - entries:
                - keyless:
                    subject: "https://github.com/org/*"
                    issuer: "https://token.actions.githubusercontent.com"
                    rekor:
                      url: https://rekor.sigstore.dev
          mutateDigest: true
          verifyDigest: true
          required: true
```

> [!CAUTION]
> Always exclude `kube-system`, `kyverno`, and your GitOps controller namespace (`flux-system` or `argocd`) from `Enforce` image-verification policies. If Kyverno restarts and blocks its own or CNI pods during node boot, the cluster enters an unrecoverable scheduling deadlock.

## Standardized Helm Library Chart (`type: library`)

Instead of duplicating `Deployment`, `Service`, `NetworkPolicy`, `PodDisruptionBudget`, and `ServiceMonitor` YAML across 50 microservices, platform teams publish a versioned **Helm Library Chart** (`Chart.yaml` with `type: library`) to an OCI registry. Application charts declare it as a dependency and inherit hardened defaults automatically.

Library chart `Chart.yaml`:

```yaml
apiVersion: v2
name: platform-service-lib
description: Hardened Kubernetes workload primitives for platform services
type: library
version: 1.4.0
```

Reusable hardened `Deployment` partial in `templates/_deployment.tpl`:

```yaml
{{- define "platform-service-lib.deployment" -}}
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ include "platform-service-lib.fullname" . }}
  labels:
    {{- include "platform-service-lib.labels" . | nindent 4 }}
spec:
  replicas: {{ .Values.replicaCount | default 2 }}
  selector:
    matchLabels:
      {{- include "platform-service-lib.selectorLabels" . | nindent 6 }}
  template:
    metadata:
      labels:
        {{- include "platform-service-lib.selectorLabels" . | nindent 8 }}
    spec:
      automountServiceAccountToken: {{ .Values.serviceAccount.automount | default false }}
      securityContext:
        runAsNonRoot: true
        runAsUser: 65532
        runAsGroup: 65532
        fsGroup: 65532
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: app
          image: "{{ .Values.image.repository }}@{{ .Values.image.digest }}"
          imagePullPolicy: IfNotPresent
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          ports:
            - name: http
              containerPort: {{ .Values.service.targetPort | default 8080 }}
          resources:
            {{- toYaml .Values.resources | nindent 12 }}
          volumeMounts:
            - name: tmp
              mountPath: /tmp
      volumes:
        - name: tmp
          emptyDir:
            sizeLimit: 128Mi
{{- end -}}
```

Application teams only supply a minimal `Chart.yaml` and `values.yaml`, while `values.schema.json` in the library chart rejects missing resource limits or non-digest image references at `helm template` time.

## Detection-as-Code with Falco and CI Validation

Runtime security detections belong in Git alongside infrastructure manifests. Store custom Falco rules in `security/falco/rules.d/`, validate them in CI before merge, and sync them via Flux or Argo CD as a `ConfigMap` mounted by the Falco DaemonSet.

Example Falco rule detecting unexpected shell spawning or outbound package manager execution inside hardened app namespaces:

```yaml
- rule: Unexpected Shell or Package Manager in App Container
  desc: Detect shell or package manager execution inside immutable production containers
  condition: >
    spawned_process and
    container and
    k8s.ns.name startswith "apps-" and
    (proc.name in (sh, bash, dash, ash, zsh, curl, wget, apk, apt, pip))
  output: >
    Unauthorized binary executed in production container
    (user=%user.name command=%proc.cmdline pod=%k8s.pod.name ns=%k8s.ns.name image=%container.image.repository)
  priority: CRITICAL
  tags: [container, mitre_execution, production]
```

Validate both Helm charts and Falco rules in GitHub Actions before any GitOps controller syncs them:

```bash
# Validate Helm library chart rendering and schema constraints
helm lint ./charts/example-app
helm template example-app ./charts/example-app --strict > /dev/null

# Validate Falco rule syntax offline
docker run --rm -v "$PWD/security/falco:/etc/falco/rules.d:ro" \
  falcosecurity/falco-no-driver:0.40.0 \
  falco --validate /etc/falco/rules.d/custom-rules.yaml
```

> [!TIP]
> Pair `falco --validate` with `promtool test rules` in the same CI job so both runtime eBPF detections and Prometheus alerting rules have unit-tested assertions before reaching staging.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Kyverno webhook blocks cluster recovery | `verifyImages` policy targets `kube-system` or `FailurePolicy: Fail` during control-plane outage | Exclude system namespaces and roll out new policies in `Audit` mode before switching to `Enforce` |
| Library chart breaking change breaks 50 services | Non-backward-compatible template change published under a minor version | Enforce strict SemVer on `platform-service-lib`, pin major versions in app `Chart.yaml`, and automate PRs via Renovate |
| App crashes with `Read-only file system` | Framework attempts to write temp files or caches to `/` | Pre-mount `emptyDir` at `/tmp` in the library chart and configure app temp dirs via env vars |
| Falco alert storm floods on-call | Broad rule triggers on legitimate initContainers or debug sidecars | Scope conditions with `k8s.ns.name` and `proc.pname` exclusions, and test against recorded `scap` traces in CI |
