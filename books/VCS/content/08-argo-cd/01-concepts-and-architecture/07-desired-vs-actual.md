---
title: Desired vs Actual State
---
# Desired vs Actual State

Argo CD's core job is to compute the diff between **desired state** (the Kubernetes manifests rendered from Git) and **actual state** (the live objects stored in the target cluster's API server) and report whether the two match. Because Kubernetes mutates objects the moment it accepts them—adding server-side defaults, `status` subresources, `metadata.uid`, and `managedFields`—a naive byte-for-byte comparison against Git would mark every resource permanently `OutOfSync`. Understanding how Argo CD normalizes both sides of that comparison prevents hours of debugging phantom diffs and sync loops.

## Desired State: From Git Commit to Rendered Manifests

Desired state does not mean raw files in a Git repository; it means the **rendered Kubernetes YAML** produced by `argocd-repo-server` for a specific `targetRevision`.

1. **Fetch**: `argocd-repo-server` clones or fetches the Git repository (or pulls an OCI artifact) at `spec.source.targetRevision` (branch, tag, or commit SHA).
2. **Render**: Depending on the directory contents or explicit `spec.source` fields, `repo-server` runs plain YAML/JSON passthrough, `kustomize build`, `helm template`, or a Config Management Plugin (CMP).
3. **Normalize**: Argo CD parses the rendered stream into structured objects keyed by `(Group, Version, Kind, Namespace, Name)` and injects tracking metadata (by default an annotation or label such as `argocd.argoproj.io/tracking-id`) so the controller knows which `Application` owns each live resource.

```text
Git commit (HEAD)
  │
  ▼  argocd-repo-server
Rendered manifests (Helm / Kustomize / plain YAML)
  │
  ▼  normalize + tracking-id
Desired State (in-memory target objects)
```

> [!IMPORTANT]
> If `repo-server` fails during rendering—for example, a broken Helm template or missing Kustomize base—Argo CD cannot compute desired state. The `Application` enters a `ComparisonError` condition with `Unknown` sync status and refuses to prune or overwrite live resources.

## Actual State: What the Cluster Holds

Actual state comes from the Kubernetes API server's watch cache inside `argocd-application-controller`. Rather than polling `kubectl get` on a timer for every object, the controller opens Kubernetes informers (list-and-watch streams) for resources in the target cluster, keeping an in-memory cache synchronized via `resourceVersion` events.

Live objects contain fields that never appear in Git:
- `metadata.uid`, `metadata.resourceVersion`, `metadata.generation`, `metadata.creationTimestamp`
- `metadata.managedFields` (Server-Side Apply field ownership records)
- `status` (updated continuously by controllers such as `kube-controller-manager`)
- Server-injected defaults (for example, `imagePullPolicy: Always`, `terminationMessagePath: /dev/termination-log`, or `ClusterIP` on a `Service`)

Before running the diff, Argo CD strips ephemeral metadata and `status`, and applies Kubernetes structural schema defaults so only meaningful configuration drift remains.

## Two Orthogonal Axes: Sync Status vs. Health Status

Argo CD tracks **Sync Status** and **Health Status** independently. Treating them as synonyms is one of the most common operational mistakes.

| Axis | Possible Values | What It Measures |
| --- | --- | --- |
| **Sync Status** | `Synced`, `OutOfSync`, `Unknown` | Does Git's rendered manifest match the live cluster spec? |
| **Health Status** | `Healthy`, `Progressing`, `Degraded`, `Suspended`, `Missing`, `Unknown` | Is the live workload actually working according to Kubernetes resource state? |

Because these axes are independent, all four combinations occur in production:

- **`Synced` + `Healthy`**: Desired state matches live state, and all Deployments/Services/Jobs report ready.
- **`Synced` + `Degraded`**: Git was applied cleanly, so the specs match, but the application is failing at runtime (for example, `CrashLoopBackOff` due to a bad entrypoint or `ImagePullBackOff` from a missing tag). Running `argocd app sync` again will **not** fix a `Synced` + `Degraded` app.
- **`OutOfSync` + `Healthy`**: The workload is serving traffic, but live state diverges from Git (for example, an engineer ran `kubectl scale` during an incident, or a mutating webhook injected a sidecar).
- **`OutOfSync` + `Degraded`**: Live state differs from Git and the workload is failing—common mid-rollout when a broken manifest was partially applied.

## Client-Side Diffing vs. Server-Side Diffing

Historically, Argo CD used a three-way diff modeled on `kubectl apply`: it compared desired manifests against the `kubectl.kubernetes.io/last-applied-configuration` annotation on the live object, then compared that against live fields. This approach breaks down when:
- Resources are too large for the 262,144-byte annotation limit (common with large CRDs).
- Other controllers or mutating webhooks modify fields on the server.
- Defaulting rules live inside CRD validation schemas or admission webhooks that a client-side library cannot predict.

Modern Argo CD supports **Server-Side Diff** (`ServerSideDiff=true` globally in `argocd-cmd-params-cm` or via the `argocd.argoproj.io/compare-options: ServerSideDiff=true` annotation on an `Application`). With Server-Side Diff enabled, the controller sends the desired manifest to the Kubernetes API server with `?dryRun=All` using Server-Side Apply (`fieldManager=argocd-controller`). The API server runs every mutating webhook, schema validation, and defaulting pass in memory without writing to `etcd`, and returns the exact object that *would* exist if applied. Comparing that dry-run result against the live object eliminates almost all webhook-induced and defaulting-induced false diffs.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: payments-api
  namespace: argocd
  annotations:
    argocd.argoproj.io/compare-options: ServerSideDiff=true
```

> [!TIP]
> Pair `ServerSideDiff=true` with the `ServerSideApply=true` sync option on CRDs and webhook-heavy workloads so both diffing and syncing use the same Kubernetes field-management semantics.

## Handling Legitimate Drift with `ignoreDifferences`

Some fields are intentionally owned by another controller after creation. A classic example is a `HorizontalPodAutoscaler` (HPA) adjusting `spec.replicas` on a `Deployment`. If Git specifies `replicas: 2` and the HPA scales the Deployment to `6`, Argo CD marks the `Application` `OutOfSync` (and if `selfHeal: true` is enabled, fights the HPA by scaling back to `2`).

The cleanest fix is to omit `spec.replicas` from Git entirely when an HPA owns scaling. When you cannot omit the field, configure `spec.ignoreDifferences` on the `Application` (or globally via `resource.customizations.ignoreDifferences` in `argocd-cm`):

```yaml
spec:
  ignoreDifferences:
    - group: apps
      kind: Deployment
      jsonPointers:
        - /spec/replicas
    - group: admissionregistration.k8s.io
      kind: MutatingWebhookConfiguration
      jqPathExpressions:
        - '.webhooks[]?.clientConfig.caBundle'
  syncPolicy:
    syncOptions:
      - RespectIgnoreDifferences=true
```

> [!WARNING]
> Without `RespectIgnoreDifferences=true` in `syncOptions`, `ignoreDifferences` only hides the diff in the UI and CLI—the sync operation itself still sends the ignored fields from Git to the API server and overwrites the live values.

You can also delegate ownership to another field manager under Server-Side Apply using `managedFieldsManagers`:

```yaml
spec:
  ignoreDifferences:
    - group: apps
      kind: Deployment
      managedFieldsManagers:
        - kube-controller-manager
        - cluster-autoscaler
```

## Inspecting Diffs from the CLI

Before syncing a sensitive change, inspect the exact diff Argo CD computes:

```bash
# Show the unified diff between rendered Git manifests and live cluster state
argocd app diff payments-api

# Show server-side diff locally against a local manifest directory before pushing
argocd app diff payments-api --local ./k8s/overlays/prod --server-side-generate
```

`argocd app diff` exits with code `0` when `Synced`, `1` when `OutOfSync`, and `2` on errors, making it directly usable in CI pull-request checks.

## Failure Modes

- **Diff flapping ("sync ping-pong")**: Two controllers claim the same field—for instance, Argo CD enforces `spec.replicas` while an HPA mutates it, or a Kyverno `mutate` policy rewrites a label on admission while Argo CD reverts it. Fix by enabling `ServerSideDiff=true` and `ServerSideApply=true`, or removing the contested field from Git.
- **Phantom diffs on CRDs**: Custom resources often normalize empty maps/lists (`{}` vs `null`) or inject defaults via conversion webhooks. Enable `ServerSideDiff=true` rather than writing brittle `jsonPointers` for every field.
- **Hidden `Unknown` sync status**: When `repo-server` is OOM-killed or throttled, applications show `Unknown` sync status instead of `OutOfSync`. Check `argocd-repo-server` logs and `Application` `.status.conditions` rather than assuming the cluster matches Git.
