---
title: Theory
---

# Theory: Flux is a Set of Controllers that Watch Git

Flux (Flux v2) is not a monolithic deployment server or a web UI that executes `kubectl` commands. It is a composable set of specialized Kubernetes controllers—built on the GitOps Toolkit (`controller-runtime`)—that run inside your cluster, watch declarative Custom Resources, and continuously reconcile cluster state with Git repositories, OCI registries, and Helm repositories.

## The GitOps Toolkit Architecture

Instead of a single process doing everything, Flux splits responsibilities across focused controllers that communicate through Kubernetes Custom Resources and events:

| Controller | Responsibility | Primary CRDs Managed |
| :--- | :--- | :--- |
| **`source-controller`** | Fetches artifacts from Git, OCI registries, Helm repos, and S3 buckets; stores verified tarballs internally | `GitRepository`, `OCIRepository`, `HelmRepository`, `HelmChart`, `Bucket` |
| **`kustomize-controller`** | Renders Kustomize overlays, decrypts SOPS secrets, runs server-side apply, health checks, and pruning | `Kustomization` |
| **`helm-controller`** | Manages the full Helm release lifecycle (install, upgrade, test, rollback, uninstall) declaratively | `HelmRelease` |
| **`notification-controller`** | Receives inbound webhooks to trigger immediate syncs and dispatches outbound alerts on status changes | `Receiver`, `Provider`, `Alert` |
| **`image-reflector-controller`** | Scans container registries for new image tags matching semver/regex policies | `ImageRepository`, `ImagePolicy` |
| **`image-automation-controller`** | Updates image references in Git and commits/pushes changes back to the repository | `ImageUpdateAutomation` |

> [!NOTE]
> Because each controller is independent, you only need to run what you use. Minimal clusters often run only `source-controller` and `kustomize-controller` (plus `helm-controller` if using Helm), while image automation and notifications are optional.

## How the Reconciliation Loop Works

Flux separates **artifact acquisition** (Source) from **artifact application** (Applier). This separation ensures that network flakiness or Git outages do not corrupt partial applies.

```text
Git / OCI / Helm Repo
         │
         ▼  (1. Fetch, verify GPG/Cosign, package artifact)
  source-controller  ──►  Updates .status.artifact (revision + checksum)
         │
         ▼  (2. Watch Source status change or interval tick)
kustomize-controller / helm-controller
         │
         ▼  (3. Server-Side Apply + Health Check + Prune)
  Kubernetes API Server
         │
         ▼  (4. Emit Kubernetes Events)
notification-controller  ──►  Slack / GitHub Commit Status / PagerDuty
```

### Step-by-Step Execution

1. **Source Acquisition**: `source-controller` polls a `GitRepository` (or receives a webhook from `notification-controller`), checks out the target branch/tag/commit, verifies any configured GPG or Cosign signature, and serves the resulting artifact over an internal cluster HTTP endpoint with a SHA-256 digest.
2. **Change Detection**: `kustomize-controller` watches the `GitRepository` object. When `.status.artifact.revision` changes—or when its own `spec.interval` elapses—it downloads the verified artifact from `source-controller`.
3. **Server-Side Apply (SSA) & Drift Correction**: `kustomize-controller` builds the Kustomize overlay, performs a dry-run diff via Kubernetes Server-Side Apply (`fieldManager: kustomize-controller`), and applies only changed resources. If an engineer manually edited a Deployment field managed by Flux, SSA detects the field ownership conflict and restores the Git-declared value.
4. **Health Assessment & Pruning**: If `spec.wait: true` or `spec.healthChecks` are configured, Flux waits until Deployments, StatefulSets, or CRDs report healthy before marking the `Kustomization` as `Ready=True`. If `spec.prune: true`, resources removed from Git are deleted from the cluster using Flux's inventory tracking.

## Example: Minimal Source and Kustomization Pair

```yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: GitRepository
metadata:
  name: podinfo-env
  namespace: flux-system
spec:
  interval: 1m
  url: https://github.com/acme/fleet-infra
  ref:
    branch: main
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: podinfo
  namespace: flux-system
spec:
  interval: 10m
  sourceRef:
    kind: GitRepository
    name: podinfo-env
  path: ./apps/podinfo/overlays/prod
  prune: true
  wait: true
  timeout: 3m
```

You can inspect the live reconciliation state of both objects from the CLI:

```bash
# Check source fetch status and latest commit revision
flux get sources git -n flux-system

# Check kustomization apply status and health
flux get kustomizations -n flux-system

# Force an immediate pull and apply without waiting for the interval
flux reconcile kustomization podinfo --with-source
```

## Multi-Tenancy and Security Model

Flux enforces least-privilege multi-tenancy natively without requiring a central web server with `cluster-admin` over all tenants:

- **`spec.serviceAccountName`**: Every `Kustomization` and `HelmRelease` can specify a tenant-scoped `ServiceAccount`. The controller impersonates that `ServiceAccount` when talking to the Kubernetes API, ensuring a team's Git repo can only create resources inside its authorized namespace.
- **Cross-namespace references disabled by default**: In production, `--no-cross-namespace-refs=true` prevents a tenant namespace from referencing a `GitRepository` or `Secret` in `flux-system`.
- **OCI + Cosign verification**: Using `OCIRepository` with `spec.verify.provider: cosign` ensures Flux refuses to apply manifests unless their OCI artifact carries a valid cryptographic signature from your CI pipeline.

> [!WARNING]
> Never grant `cluster-admin` to a tenant `ServiceAccount` referenced by `spec.serviceAccountName`. If a tenant's `Kustomization` runs with `cluster-admin`, any developer with merge rights to that tenant's repository effectively gains full control over the entire cluster.

## Common Flux Failure Modes

### Dependency Deadlocks (`dependsOn`)

If `Kustomization` B has `dependsOn: [A]` and `A` fails health checks (for example, a CRD controller pod is `CrashLoopBackOff`), `B` will remain stalled indefinitely. Always set `spec.timeout` on `Kustomization` objects and alert on `Ready=False` conditions so blocked dependency chains surface immediately.

### Pruning Surprises (`prune: true`)

If a `Kustomization` has `prune: true` and someone accidentally moves or deletes a directory path in Git, Flux deletes the live cluster resources—including `Namespace` or `PersistentVolumeClaim` objects—on the next tick. Protect stateful resources with the annotation `kustomize.toolkit.fluxcd.io/prune: disabled` so they are never garbage-collected automatically.

### `HelmRelease` Drift vs. `Kustomization` Drift

`kustomize-controller` uses Server-Side Apply and corrects live resource drift on every interval. By default, `helm-controller` only upgrades when chart version, values, or source revision change; to enable continuous drift detection and correction on Helm-managed resources in Flux v2.2+, configure `spec.driftDetection.mode: enabled` on the `HelmRelease`.

## Related Chapters

- [Application and Environment Repositories in Flux](01-app-and-env-repos.md)
- [Push vs. Pull Deployment Models](../01-what-is-gitops/04-push-vs-pull.md)
- [Environment Repositories](../01-what-is-gitops/05-environment-repos.md)
