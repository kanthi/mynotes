---
title: DevOps Pain Points
---

# DevOps Pain Points

Traditional CI/CD pipelines were designed to build artifacts and push them to servers. When organizations scale from one cluster and a handful of services to dozens of teams, multiple environments, and strict compliance requirements, push-based imperative delivery breaks down in predictable ways.

## 1. Configuration Drift and Snowflake Environments

In a push-based workflow, CI applies changes only when a pipeline runs. Between deployments, operators inevitably SSH into nodes or run `kubectl edit` during an incident to bump memory limits, toggle a feature flag, or patch a ConfigMap.

Because nothing reconciles the cluster back to a single source of truth, those emergency edits accumulate silently:

- **Staging no longer matches production**, so a change tested in staging fails unpredictably in production.
- **The next CI run overwrites the hotfix** because the pipeline deploys from stale templates, re-triggering the original incident.
- **Disaster recovery breaks** because nobody can rebuild the cluster from repository files alone; critical state exists only in live cluster etcd.

## 2. CI Credential Sprawl

In a push-based CD pipeline, the CI runner (GitHub Actions, GitLab CI, Jenkins) must hold credentials powerful enough to create Deployments, Services, RBAC roles, and Secrets inside every target cluster:

```text
  [External CI Runner]  -- (cluster-admin kubeconfig / cloud IAM) -->  [Prod Cluster]
```

This architecture creates two severe security liabilities:

1. **Blast radius**: Compromising a single CI workflow, third-party build plugin, or runner exposes `cluster-admin` access to production across the network.
2. **Network exposure**: Production clusters must expose their Kubernetes API endpoints (or maintain bastion/VPN tunnels) to external SaaS CI runners, expanding the external attack surface.

## 3. Imperative Pipeline Fragility

Many deployment pipelines embed deployment logic inside bash scripts or CI YAML:

```bash
# Imperative deployment script: fragile on partial failure
kubectl apply -f namespace.yaml
kubectl apply -f configmap.yaml
helm upgrade --install payments ./chart --set image.tag="$GIT_SHA" --wait
kubectl rollout status deployment/payments --timeout=120s
```

If `helm upgrade` times out at 120 seconds while pods are still pulling an image, the CI job marks the deployment as **failed** even though Kubernetes continues rolling out the new pods in the background. Operators are left guessing whether production is running the old version, the new version, or a split state—and CI retry logic may re-run migrations or overwrite newer commits.

## 4. Weak Audit Trails and Slow Rollbacks

When production state is assembled dynamically from CI environment variables, `--set` flags, and manual `kubectl` commands, answering *"What changed in production at 03:14 UTC?"* requires correlating CI build logs, Helm release secrets, and Kubernetes audit logs.

Rolling back is equally error-prone: re-running an older CI job may fail because base images were deleted, external dependencies changed, or the old CI script no longer passes current runner checks.

## How GitOps Addresses Each Failure Mode

| Pain Point | Push-Based CI/CD | Pull-Based GitOps |
| :--- | :--- | :--- |
| Configuration drift | Undetected until overwritten by next deploy | Continuously detected and self-healed by in-cluster agent |
| Cluster credentials | External CI holds `cluster-admin` kubeconfig | Cluster pulls from Git (read-only deploy key); no inbound API access needed |
| Partial deploy state | CI job fails on timeout; actual cluster state unknown | Controller tracks live health independently of CI job lifetime |
| Audit & rollback | Scattered across CI logs and Helm history | Single `git log` of exact rendered state; rollback is `git revert` |
| Environment parity | Diverges via ad-hoc `--set` flags and manual edits | Environments share base manifests with explicit Git overlays |

> [!TIP]
> GitOps does not eliminate CI—you still use CI to compile code, run unit/integration tests, scan containers, and push immutable images. GitOps replaces the *last mile* where CI pushes directly into live clusters.
