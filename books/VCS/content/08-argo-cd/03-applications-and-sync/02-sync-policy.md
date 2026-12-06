---
title: Sync Policies, Pruning, and Self-Healing
---

# Sync Policies, Pruning, and Self-Healing

An Argo CD `Application` compares rendered manifests from Git against live objects in a Kubernetes cluster. By default, Argo CD only reports drift (`OutOfSync`); it does not mutate the cluster until an operator or automation triggers a sync. The `spec.syncPolicy` field controls whether reconciliation happens automatically, whether deleted manifests are removed from the cluster, and whether out-of-band cluster edits are reverted.

## Manual vs. Automated Sync

When `spec.syncPolicy.automated` is omitted, the application runs in **manual sync** mode. The `argocd-application-controller` still polls Git and watches cluster resources, updating `status.sync.status` to `Synced` or `OutOfSync`, but it never applies changes on its own.

Adding an empty `automated: {}` block enables automatic application of new Git commits:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: payments-api
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/example/platform-manifests.git
    targetRevision: main
    path: apps/payments-api/overlays/prod
  destination:
    server: https://kubernetes.default.svc
    namespace: payments
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
      allowEmpty: false
```

You can also toggle automated sync from the CLI without editing the manifest directly (though declarative GitOps setups should commit the YAML change):

```bash
argocd app set payments-api --sync-policy automated --auto-prune --self-heal
```

> [!NOTE]
> `automated: {}` only reacts to **Git revision changes** or **initial creation**. If someone runs `kubectl edit` on a live Deployment while `selfHeal` is `false`, Argo CD marks the app `OutOfSync` and leaves the live edit untouched until a new Git commit arrives or a manual sync is triggered.

## The `prune` and `selfHeal` Interaction Matrix

Understanding `automated.prune` and `automated.selfHeal` together prevents surprises during incidents:

| `prune` | `selfHeal` | New resource in Git | Resource deleted from Git | Manual `kubectl` edit in cluster |
| :--- | :--- | :--- | :--- | :--- |
| `false` | `false` | Applied automatically | Kept in cluster (`OutOfSync`) | Kept in cluster (`OutOfSync`) |
| `true` | `false` | Applied automatically | Deleted from cluster | Kept in cluster (`OutOfSync`) |
| `false` | `true` | Applied automatically | Kept in cluster (`OutOfSync`) | Reverted to Git state |
| `true` | `true` | Applied automatically | Deleted from cluster | Reverted to Git state |

### Why `allowEmpty: false` Exists

Setting `automated.allowEmpty: true` permits Argo CD to sync when the rendered manifest list is empty (0 resources). Combined with `prune: true`, a broken Helm template, an empty Kustomize overlay, or an accidentally wiped directory in Git would delete **every** managed resource in the target namespace. Keep `allowEmpty: false` (the default) in production so Argo CD aborts with a `ComparisonError` instead of wiping a workload.

## How Self-Healing Works Under the Hood

When `selfHeal: true` is active, the application controller watches Kubernetes informers for changes to managed resources. When a drift event is detected:

1. The controller checks whether the last automated sync for the exact same `(revision, resource-state)` already failed or ran recently, applying a built-in cooldown (default 5 seconds, configurable via `--self-heal-timeout-seconds` on `argocd-application-controller`).
2. If not throttled, the controller queues a sync operation targeting the current `targetRevision`.
3. Only the drifted resources are reconciled if `ApplyOutOfSyncOnly=true` is set; otherwise all manifests are applied.

Inspect the last sync trigger and result with:

```bash
kubectl -n argocd get application payments-api -o jsonpath='{.status.operationState}' | jq .
```

> [!WARNING]
> If you need to apply an emergency `kubectl` hotfix (such as scaling replicas or changing a log level) while `selfHeal: true` is enabled, Argo CD will revert your change within seconds. Either commit the hotfix to Git, or temporarily disable automated sync (`argocd app set payments-api --sync-policy none`) and document the override.

## Controlling When Automated Syncs Run: Sync Windows

In regulated or high-traffic environments, `automated` sync can be gated by **Sync Windows** defined on the parent `AppProject`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: production
  namespace: argocd
spec:
  syncWindows:
    - kind: allow
      schedule: "0 9 * * 1-5"
      duration: 8h
      applications:
        - "*-prod"
      timeZone: "UTC"
    - kind: deny
      schedule: "0 17 * * 5"
      duration: 60h
      applications:
        - "*"
      manualSync: true
```

- `kind: allow` permits automated syncs only during the specified cron window; outside the window, automated syncs are blocked.
- `kind: deny` blocks syncs during the window (for example, weekend freezes). Setting `manualSync: true` on a deny window still allows an operator to run `argocd app sync` manually during an incident.

## Common Failure Modes

- **Self-heal oscillation with controllers or webhooks:** If an HPA modifies `spec.replicas` or a mutating webhook injects fields that Git does not specify, `selfHeal: true` creates an infinite apply loop. Resolve this with `ignoreDifferences` (covered in [Theory: Diff Algorithms Decide What “Out of Sync” Means](../04-clusters-and-diff/00-theory.md)) and `RespectIgnoreDifferences=true`.
- **Disabled self-heal masking config drift:** Leaving `selfHeal: false` in production lets ad-hoc `kubectl` changes accumulate silently until the next Git commit unexpectedly overwrites them weeks later.
- **Unrestricted automated prune during repo refactors:** Moving manifests between `Application`s while `prune: true` is enabled deletes live workloads before the new `Application` adopts them. See [Pruning](03-pruning.md) for safe migration patterns.
