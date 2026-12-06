---
title: Theory
---
# Theory: The Control Plane is Just Another Workload

Unlike imperative deployment tools that run as ephemeral CLI commands on a laptop or inside a CI runner and push changes over SSH or `kubectl`, Argo CD runs **inside Kubernetes** as a persistent set of Deployments, StatefulSets, Services, ConfigMaps, and Custom Resource Definitions (CRDs). Treating the GitOps control plane as a standard Kubernetes workload—subject to the same scheduling, RBAC, resource limits, and failure modes as the applications it deploys—clarifies how to install, size, secure, and recover it.

## Why In-Cluster Execution Changes Everything

When a CI pipeline runs `kubectl apply`, the runner needs network access to every target cluster's API server, long-lived admin credentials stored in CI secrets, and a way to detect drift after the job finishes. Moving the controller inside Kubernetes inverts that model:

- **State lives in `etcd` via CRDs**: An `Application`, `AppProject`, and `ApplicationSet` are Kubernetes API objects. `kubectl get applications -n argocd` queries the exact same API server that manages Pods and Services.
- **Configuration is declarative**: Repositories, cluster credentials, RBAC policies, and SSO settings live in Kubernetes `ConfigMap` and `Secret` objects inside the `argocd` namespace—not in a proprietary database.
- **Reconciliation is continuous**: Because `argocd-application-controller` runs as a `StatefulSet` (or sharded replicas) with active API watches, it detects drift within seconds rather than waiting for the next CI run.

## Control Plane Topologies: Single-Cluster vs. Hub-and-Spoke

Because Argo CD is just a workload, you must decide *where* that workload runs relative to the applications it manages.

```text
Single-Cluster (Self-Managed)          Hub-and-Spoke (Isolated Control Plane)
┌───────────────────────────┐          ┌──────────────────────┐
│ Cluster A                 │          │ Management Cluster   │
│  ├── argocd namespace     │          │  └── argocd ns       │
│  └── app namespaces       │          └──────────┬───────────┘
└───────────────────────────┘                     │ TLS + Bearer/OIDC
                                      ┌───────────┴───────────┐
                                      ▼                       ▼
                             ┌─────────────────┐     ┌─────────────────┐
                             │ Workload: Stage │     │ Workload: Prod  │
                             └─────────────────┘     └─────────────────┘
```

1. **Single-cluster (in-cluster)**: Argo CD runs in the `argocd` namespace and deploys to `https://kubernetes.default.svc` (the same cluster). This is ideal for labs, edge clusters, or small teams. The trade-off is blast radius: if a noisy tenant exhausts node memory or corrupts cluster-wide CRDs, the control plane goes down alongside the workloads.
2. **Hub-and-spoke (dedicated management cluster)**: A small, locked-down management cluster runs Argo CD and connects outward to staging and production clusters. Production clusters never host CI/CD tooling, and compromising a workload cluster does not immediately expose Git deploy keys or cluster-admin tokens for other environments.

> [!NOTE]
> Even in a hub-and-spoke architecture, Argo CD still needs network reachability from the management cluster to every spoke cluster's Kubernetes API endpoint (`6443`), or an agent-based pull architecture where spokes initiate outbound connections.

## The Bootstrapping Paradox

If Argo CD manages everything in the cluster from Git, what deploys Argo CD itself? You cannot use an `Application` CRD before the `applications.argoproj.io` CRD and `argocd-application-controller` exist.

Every production installation resolves this in two phases:
1. **Imperative bootstrap**: A human or bootstrap pipeline runs `kubectl apply` or `helm upgrade --install` once to bring up the `argocd` namespace, CRDs, and core controllers.
2. **Self-management handoff**: An `Application` named `argocd` (pointing to the same Kustomize overlay or Helm chart in Git) is applied so Argo CD adopts its own manifests and reconciles future upgrades via Git.

> [!CAUTION]
> Self-managing Argo CD carries a sharp failure mode: a bad commit to Argo CD's own `ConfigMap` or `ClusterRole` can break `argocd-application-controller` so it can no longer reconcile the fix from Git. Always pin Argo CD versions explicitly and keep a break-glass `kubectl` path available.

## Resource & Failure Boundaries of the Control Plane

Because the control plane shares cluster resources, it fails in predictable Kubernetes ways:

- **OOMKills in `argocd-repo-server`**: Rendering large Helm charts or Kustomize overlays with many remote bases spikes memory. If `repo-server` hits its cgroup memory limit, Kubernetes kills the container (`OOMKilled`), leaving applications stuck in `ComparisonError`.
- **API rate-limiting in `argocd-application-controller`**: Watching thousands of cluster resources across many namespaces without tuning `--kube-api-qps` and `--kube-api-burst` (or sharding the controller) delays reconciliation and causes stale diff caches.
- **Over-privileged `ServiceAccount`s**: By default, `install.yaml` grants `argocd-application-controller` cluster-admin-equivalent permissions (`*` on `*`). In multi-tenant clusters, namespace-scoped installs (`argocd-namespace-install.yaml`) or constrained `ClusterRole`s prevent a misconfigured `Application` from modifying `kube-system` or cluster-wide RBAC.
