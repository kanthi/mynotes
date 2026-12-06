---
title: Theory
---
# Theory: Sync Policy is When the Loop May Write

Argo CD's reconciliation loop has two distinct capabilities: **observing** drift and **mutating** the cluster. Observation runs continuously regardless of settings—every `Application` always fetches Git, renders manifests, compares against live state, and reports `Synced` or `OutOfSync`. **Sync policy** controls the write gate: *when* and *how* the controller is permitted to call `kubectl apply` or `kubectl delete` against the target cluster.

## Observation vs. Mutation

Separating read-only diffing from write authority lets teams adopt GitOps incrementally:

- **Manual sync (default)**: Argo CD detects `OutOfSync` state and surfaces the exact diff in the UI, CLI, and metrics, but takes zero write action until a human or CI pipeline triggers `argocd app sync`.
- **Automated sync (`spec.syncPolicy.automated`)**: The controller automatically triggers a sync whenever desired state diverges from live state—whether from a new Git commit or from out-of-band cluster drift.

```text
Git commit or live drift
  │
  ▼
Controller computes diff ──► SyncStatus: OutOfSync
  │
  ├── syncPolicy.automated == nil ──► Wait for manual `argocd app sync`
  │
  └── syncPolicy.automated != nil ──► Check SyncWindows & safety guards ──► Apply / Prune
```

## The Three Levers: `automated`, `prune`, and `selfHeal`

Inside `spec.syncPolicy.automated`, two boolean flags govern *what* automated sync may do:

| Setting | Default | Behavior When `true` |
| --- | --- | --- |
| `automated: {}` | Disabled | Applies new and modified resources from Git automatically; does **not** delete removed resources or revert manual cluster edits. |
| `prune: true` | `false` | Deletes live resources that carry the `Application`'s tracking ID when they are removed from Git. |
| `selfHeal: true` | `false` | Reverts out-of-band cluster changes (e.g., `kubectl edit` or `kubectl scale`) back to Git's desired state without waiting for a new commit. |

Notice the interaction between them:
- Enabling `automated: {}` without `prune: true` creates **resource orphans**: deleting a `ConfigMap` or `Service` from Git leaves it running in the cluster forever.
- Enabling `automated: {}` without `selfHeal: true` means Argo CD applies new Git commits automatically, but if an engineer patches a `Deployment` directly with `kubectl`, Argo CD marks it `OutOfSync` and waits rather than reverting it.
- Setting `prune: true` or `selfHeal: true` has **no effect** unless `automated` is enabled (though manual `argocd app sync --prune` can still prune on demand).

## Safety Guardrails Against Catastrophic Deletion

Automated pruning is powerful enough to delete an entire namespace's workloads if a broken Kustomize build or empty Git branch produces zero manifests. Argo CD enforces two critical safeguards:

1. **`allowEmpty: false` (default)**: If a source renders zero resources and `prune: true` is active, Argo CD aborts the automated sync rather than deleting every tracked resource in the destination namespace. Only set `allowEmpty: true` intentionally when decommissioning an application.
2. **`PrunePropagationPolicy` and `PruneLast`**: By default, Argo CD uses `foreground` deletion propagation and prunes resources during the sync phase. Setting `PruneLast=true` in `syncOptions` defers deletions until *after* all new and updated resources are healthy, reducing downtime during resource renames.

> [!CAUTION]
> Never combine `automated.prune: true` with `allowEmpty: true` on production applications. A transient rendering bug or empty commit on the tracked branch would wipe out live workloads immediately.

## Sync Windows: Time-Gated Write Authority

Even with `automated` enabled, production teams often restrict *when* writes may occur (for example, blocking deploys during peak traffic or outside change windows). `AppProject` resources support `syncWindows`:

```yaml
spec:
  syncWindows:
    - kind: deny
      schedule: "0 17 * * 5"   # Fridays at 17:00 UTC
      duration: 63h           # Through Monday 08:00 UTC
      applications:
        - "*-prod"
      manualSync: true        # Allow emergency manual syncs during the freeze
```

- **`allow` windows**: Deny all syncs outside the scheduled window.
- **`deny` windows**: Block syncs during the scheduled window.
- **`manualSync: true`**: Permits an authorized operator to run `argocd app sync` manually during a `deny` window (or outside an `allow` window) for incident mitigation.

## Failure Modes

- **Infinite sync-failure loops on broken commits**: With `selfHeal: true` and `retry` configured, a syntactically valid manifest that fails admission (e.g., blocked by a Pod Security Standard or Kyverno `validate` policy) retries repeatedly until backoff limits are hit. Configure bounded `spec.syncPolicy.retry` with `backoff` rather than unlimited retries.
- **Accidental deletion via `CreateNamespace=true` + `Prune`**: Argo CD does not prune the destination `Namespace` itself unless the `Namespace` manifest is explicitly tracked in Git, but deleting a tracked `PersistentVolumeClaim` or `StatefulSet` from Git with `prune: true` triggers immediate data-plane deletion unless protected by `argocd.argoproj.io/sync-options: Prune=false`.
- **Silent drift when `selfHeal` is off**: Teams often enable `automated: {}` assuming Git is always enforced, then discover weeks later that a hotfix applied via `kubectl` is still running because `selfHeal: true` was never set.
