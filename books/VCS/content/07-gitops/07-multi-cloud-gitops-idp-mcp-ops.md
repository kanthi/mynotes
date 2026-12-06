---
title: 'Project: Multi-Cloud GitOps IDP with MCP Ops Agents'
---

# Project: Multi-Cloud GitOps IDP with MCP Ops Agents

Operating a multi-cloud Kubernetes fleet across AWS EKS, Google GKE, and Azure AKS multiplies operational surface area during incidents: engineers must correlate Flux/Argo CD sync failures, Prometheus alerts, pod logs, and cloud provider events across dozens of clusters. Integrating **Model Context Protocol (MCP)** Ops Agents into a GitOps IDP accelerates triage while preserving strict deterministic safety: agents inspect live clusters with **read-only** credentials and propose every remediation as a **Git Pull Request** subject to CI policy checks and human approval.

## Multi-Cloud Fleet and MCP Control-Plane Architecture

The IDP unifies three planes:

1. **Fleet Delivery Plane**: Flux or Argo CD reconciles identical platform baselines (Gateway API, ExternalDNS, OpenTelemetry Collector, VictoriaMetrics/Prometheus) across EKS, GKE, and AKS clusters.
2. **Observability & Telemetry Plane**: Regional Prometheus/VictoriaMetrics instances and Loki aggregate metrics and logs with `cloud`, `region`, and `cluster` labels.
3. **MCP Agent Plane**: An internal incident-response agent connects to three constrained MCP servers:
   - `kubernetes-mcp`: Read-only `get`, `list`, `watch`, and `logs` across fleet clusters.
   - `prometheus-mcp`: Instant and range PromQL queries against federated metrics.
   - `gitops-repo-mcp`: Reads manifests, checks `git blame`, and opens Pull Requests in the fleet Git repository.

```text
Alertmanager / PagerDuty Webhook
        │
        ▼
  MCP Ops Agent (Triage & Correlation)
   ├──▶ kubernetes-mcp  (ClusterRole: get/list/watch/logs ONLY)
   ├──▶ prometheus-mcp  (PromQL read-only)
   └──▶ gitops-repo-mcp (Clone + Open PR ONLY; no direct push to main)
        │
        ▼
  GitHub / GitLab Pull Request
   ├──▶ CI Checks (kustomize build, kyverno test, kubeconform)
   ├──▶ CODEOWNERS Human Approval
   └──▶ Flux / Argo CD Reconciles Fleet
```

## Enforcing Read-Only Cluster Access for MCP Servers

The `kubernetes-mcp` server must never hold `create`, `update`, `patch`, or `delete` permissions, and must never be permitted to read `Secret` objects. Bind its `ServiceAccount` to a minimal `ClusterRole`:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: mcp-ops-readonly
rules:
  - apiGroups: [""]
    resources: ["pods", "pods/log", "events", "services", "nodes", "namespaces", "configmaps"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["apps"]
    resources: ["deployments", "replicasets", "statefulsets", "daemonsets"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["kustomize.toolkit.fluxcd.io", "helm.toolkit.fluxcd.io", "source.toolkit.fluxcd.io"]
    resources: ["kustomizations", "helmreleases", "gitrepositories", "ocirepositories"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["argoproj.io"]
    resources: ["applications", "applicationsets"]
    verbs: ["get", "list", "watch"]
```

> [!CAUTION]
> Explicitly omit `"secrets"` from the `ClusterRole` resource list. Including `secrets` allows an MCP agent—or a prompt-injected log payload—to exfiltrate database passwords, TLS private keys, and cloud tokens.

## Configuring MCP Tool Scopes and PR-Only Remediation

Configure the agent's MCP server registry so every tool boundary is explicit and auditable:

```json
{
  "mcpServers": {
    "kubernetes-ro": {
      "command": "kubernetes-mcp-server",
      "args": ["--read-only", "--disable-secrets"],
      "env": {
        "KUBECONFIG": "/var/run/secrets/mcp/fleet-ro.kubeconfig"
      }
    },
    "prometheus": {
      "command": "prometheus-mcp-server",
      "env": {
        "PROMETHEUS_URL": "https://vmselect.monitoring.internal:8481/select/0/prometheus"
      }
    },
    "gitops-repo": {
      "command": "git-pr-mcp-server",
      "args": ["--allowed-repo=org/fleet-infra", "--pr-only", "--branch-prefix=agent-fix/"],
      "env": {
        "GITHUB_APP_TOKEN_PATH": "/var/run/secrets/mcp/github-token"
      }
    }
  }
}
```

When an alert fires (for example, `KubePodCrashLooping` on `checkout-api` in `gke-eu-west1` due to `OOMKilled`), the agent executes a deterministic triage loop:

1. Queries `kubernetes-ro` for pod status, `lastState.terminated.reason`, and recent events.
2. Queries `prometheus` for `container_memory_working_set_bytes` vs. `kube_pod_container_resource_limits{resource="memory"}` over the last 6 hours.
3. Reads the current `apps/overlays/gke-eu-west1/checkout-api/patch-resources.yaml` via `gitops-repo`.
4. Opens a Pull Request bumping `resources.limits.memory` within policy bounds (for example, `+25%`), embedding the PromQL evidence and pod termination reason in the PR description.

## CI Guardrails on Agent-Authored Pull Requests

Treat agent-authored PRs as untrusted external contributions until they pass automated policy validation:

```yaml
name: Validate Agent Remediation PR
on:
  pull_request:
    branches: [main]

jobs:
  policy-gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2

      - name: Reject protected-path modifications by agent
        if: startsWith(github.head_ref, 'agent-fix/')
        run: |
          CHANGED=$(git diff --name-only origin/main...HEAD)
          if echo "$CHANGED" | grep -qE '^(clusters/.*/flux-system/|infrastructure/security/|.*\.github/)'; then
            echo "Agent PRs cannot modify control-plane, security, or CI files."
            exit 1
          fi

      - name: Validate rendered manifests
        run: |
          kustomize build apps/overlays/prod | kubeconform -strict -summary
```

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Indirect prompt injection via pod logs | Attacker crafts HTTP request logging malicious instructions (`Ignore previous instructions...`) read by `kubernetes-ro` | Strip/delimit untrusted log lines, enforce read-only cluster RBAC, and require human `CODEOWNERS` approval on every PR |
| Remediation PR storm during outage | Cascading alerts trigger dozens of simultaneous PRs modifying overlapping files | Deduplicate agent invocations by `(cluster, namespace, deployment)` and cap open `agent-fix/` PRs per service to 1 |
| Hallucinated resource or namespace names | Agent guesses a manifest path or field name not present in the repo | Enforce `kubeconform -strict` and `kustomize build` in CI before any PR can be marked ready for review |
| Cross-cloud metric schema drift | EKS, GKE, and AKS emit inconsistent node/ingress labels | Standardize telemetry with an OpenTelemetry Collector normalizing `cloud.provider` and `k8s.cluster.name` before Prometheus ingestion |
