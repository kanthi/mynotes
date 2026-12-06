---
title: Theory
---

# Theory: Engines Differ in UX and Ecosystem, Not in Pull-vs-Push Physics

Every Kubernetes GitOps engine solves the same control-loop problem: observe desired state in an immutable source (Git, OCI registry, or Helm repository), compute the diff against live cluster state, and apply mutations until convergence. At the reconciliation physics layer, Argo CD, Flux, Carvel `kapp-controller`, and Config Sync perform identical operations against the Kubernetes API server. They differ in how they structure multi-tenancy, render manifests, expose state to operators, and compose with surrounding tooling.

## The Control-Loop Invariant

Strip away dashboards, CRDs, and CLI flags, and every pull-based GitOps controller executes a five-stage loop:

```text
  [1. Fetch]      Pull Git commit / OCI artifact / Helm chart
       |
       v
  [2. Render]     Expand Helm, Kustomize, Jsonnet, or plain YAML into concrete manifests
       |
       v
  [3. Diff]       Compare rendered desired state against live API objects (server-side or 3-way)
       |
       v
  [4. Apply]      Send Patch / Apply requests to kube-apiserver respecting ordering & dependencies
       |
       v
  [5. Observe]    Watch Informers for health/readiness and drift; requeue on change or interval
```

Whether an engine runs as a monolith or a set of decoupled controllers, the invariants governing correctness are identical:

- **Reconciliation is level-triggered, not edge-triggered**: Controllers converge based on current desired state, not a stream of webhook events. Missing a webhook only delays convergence until the next polling interval.
- **API server throughput is the shared bottleneck**: Every engine competes for `kube-apiserver` QPS/burst limits, etcd write latency, and Informer watch cache memory.
- **Render determinism determines drift noise**: Non-deterministic templates (such as `now` timestamps or random Helm secrets regenerated on each render) cause perpetual `OutOfSync` states regardless of which engine runs the loop.

> [!NOTE]
> "Pull vs. Push" is frequently mischaracterized as a security boundary alone. While pull-based agents avoid exporting cluster-admin kubeconfigs to external CI runners, their defining engineering property is **continuous drift correction**: a CI pipeline (`kubectl apply`) exits after running once, whereas an in-cluster controller watches forever.

## Architectural Axes of Differentiation

Where GitOps engines diverge meaningfully is in their architecture above the reconciliation loop:

| Axis | Monolithic / App-Centric Model (e.g., Argo CD) | Microservice / Toolkit Model (e.g., Flux) |
| :--- | :--- | :--- |
| **Core abstraction** | `Application` and `ApplicationSet` bind source, destination, and sync policy in one resource | Separate `GitRepository`/`OCIRepository` sources and `Kustomization`/`HelmRelease` appliers |
| **Control plane topology** | Typically hub-and-spoke: one central Argo CD instance pushes to many remote clusters | Typically per-cluster autonomous controllers, or hub-driven via Cluster API / `kubeConfig` refs |
| **Privilege boundary** | Central hub holds credentials (`Secret`s) for all managed spoke clusters | Each cluster pulls only its own source; compromise of one cluster does not expose others' credentials |
| **Operator UX** | Built-in web UI, resource tree, live diff viewer, SSO, and RBAC | Kubernetes-native CLI (`flux`) and Prometheus metrics; UIs are optional add-ons (Headlamp, Weave GitOps) |
| **Dependency ordering** | Sync waves (integer annotations) within a single `Application` | Explicit `dependsOn` graphs across `Kustomization` and `HelmRelease` objects |
| **Helm lifecycle** | Renders Helm charts to YAML via `helm template` and applies them directly (no Helm release `Secret`s) | Runs native Helm SDK (`HelmRelease`) with install/upgrade/rollback hooks and release history |

## How Rendering Semantics Shape Failure Modes

The choice between **template-and-apply** (Argo CD's default for Helm) and **native Helm SDK execution** (Flux's `HelmController`) changes how upgrades and failures behave in production:

1. **Helm hooks**: Native Helm execution translates `pre-install` and `post-upgrade` hooks directly, whereas template-and-apply engines must map Helm hook annotations onto their own hook lifecycle (`PreSync`, `PostSync`), where edge cases in hook deletion policies can differ.
2. **Release state and rollback**: Native Helm stores compressed release objects in cluster `Secret`s and supports Helm-native rollback on failure. Template-and-apply engines rely solely on Git history for rollback and avoid Helm release `Secret` bloat in etcd.
3. **Server-Side Apply (SSA) and field ownership**: Modern engines increasingly rely on Kubernetes Server-Side Apply (`fieldManager`) to resolve conflicts with controllers like HorizontalPodAutoscaler (`spec.replicas`) or mutating webhooks. Engines that still default to client-side 3-way strategic merge patch require explicit `ignoreDifferences` rules to prevent perpetual reconciliation fights.

## Multi-Cluster Blast Radius

The most consequential architectural choice is **hub-and-spoke** versus **fleet-local**:

- **Hub-and-spoke** centralizes visibility, SSO, and fleet-wide `ApplicationSet` generators in one management cluster. The trade-off is a high-value blast radius: the management cluster stores `kubeconfig` tokens or IAM roles for every production cluster, and a misconfigured `ApplicationSet` template can mutate all clusters simultaneously.
- **Fleet-local** installs the reconciler inside every workload cluster, pulling from Git or an OCI registry with read-only credentials scoped to that cluster's path. Blast radius is physically isolated per cluster, at the cost of needing external aggregation (metrics, dashboards, or a central catalog) for fleet-wide visibility.

Choosing an engine is therefore an organizational and operational decision: match the tool's UX, Helm semantics, and blast-radius topology to how your platform team operates, rather than expecting one engine to bypass the underlying physics of Kubernetes reconciliation.
