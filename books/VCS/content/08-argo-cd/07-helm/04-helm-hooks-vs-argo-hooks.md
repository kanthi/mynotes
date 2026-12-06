---
title: Helm Hooks vs Argo CD Hooks
---

# Helm Hooks vs Argo CD Hooks

Because Argo CD runs `helm template` rather than `helm install`, Tiller-style Helm hook lifecycles do not execute natively. Instead, Argo CD translates `helm.sh/hook` annotations into `argocd.argoproj.io/hook` sync phases at render time. Knowing where the translation is exact—and where it diverges—prevents stuck syncs and orphaned Jobs.

## Annotation Translation Table

Argo CD automatically maps standard Helm hook annotations to Argo CD sync phases (covered in [Sync Phases](../05-hooks-and-waves/01-sync-phases.md)):

| Helm Hook (`helm.sh/hook`) | Argo CD Hook (`argocd.argoproj.io/hook`) | Behavior |
| :--- | :--- | :--- |
| `pre-install`, `pre-upgrade` | `PreSync` | Runs before main manifests are applied |
| `post-install`, `post-upgrade` | `PostSync` | Runs after all main manifests are applied and healthy |
| `pre-delete`, `post-delete` | `PostDelete` | Runs after Application deletion (see caveats below) |
| `test`, `test-success` | `Skip` (ignored by default) | Not executed automatically during Argo CD sync |
| `pre-rollback`, `post-rollback` | *Unsupported* | Ignored; Argo CD rolls back via Git, not Helm |

Argo CD also translates `helm.sh/hook-weight` (for example `"5"` or `"-1"`) directly into `argocd.argoproj.io/sync-wave`, controlling execution order within the phase.

### Delete Policy Translation

Helm's `helm.sh/hook-delete-policy` controls when hook Jobs or Pods are cleaned up:

| Helm Delete Policy | Argo CD `hook-delete-policy` | Meaning |
| :--- | :--- | :--- |
| `hook-succeeded` | `HookSucceeded` | Delete the hook resource after it succeeds |
| `hook-failed` | `HookFailed` | Delete the hook resource after it fails |
| `before-hook-creation` | `BeforeHookCreation` | Delete any previous hook resource with the same name before creating the new one |

> [!WARNING]
> If a Helm hook specifies **no** `helm.sh/hook-delete-policy`, Helm's default is `before-hook-creation`, whereas Argo CD retains the resource unless `BeforeHookCreation` or `HookSucceeded` is set. If a Job uses a static `metadata.name` without `BeforeHookCreation`, the second sync fails because Kubernetes Jobs have immutable `spec.template` fields.

## Practical Comparison: Same Migration Job Both Ways

### Upstream Chart Using Helm Annotations

In a shared Helm chart intended to work with both `helm upgrade` and Argo CD, keep standard Helm annotations and include `before-hook-creation`:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: "{{ include "app.fullname" . }}-db-migrate"
  annotations:
    "helm.sh/hook": pre-install,pre-upgrade
    "helm.sh/hook-weight": "-5"
    "helm.sh/hook-delete-policy": before-hook-creation,hook-succeeded
spec:
  backoffLimit: 2
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: migrate
          image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"
          command: ["./migrate", "up"]
```

### Native Argo CD Hook Annotations

If your manifests are Argo CD-only (plain YAML, Kustomize, or an internal chart), use native `argocd.argoproj.io/*` annotations directly and leverage `generateName` so every run gets a unique Job name without needing `BeforeHookCreation`:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  generateName: db-migrate-
  annotations:
    argocd.argoproj.io/hook: PreSync
    argocd.argoproj.io/sync-wave: "-5"
    argocd.argoproj.io/hook-delete-policy: HookSucceeded
spec:
  backoffLimit: 2
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: migrate
          image: ghcr.io/acme/app:v2.4.1
          command: ["./migrate", "up"]
```

## Key Behavioral Differences

1. **Every sync triggers `pre-install,pre-upgrade`:** Because Argo CD has no concept of "first install vs upgrade", both `pre-install` and `pre-upgrade` map to `PreSync` and run on every sync operation (though not during background `OutOfSync` checks). Make migration Jobs idempotent.
2. **`helm test` does not run on sync:** Helm `test` hooks are skipped during normal Argo CD syncs. If you need post-deploy smoke tests in Argo CD, use a `PostSync` Job or an `argocd.argoproj.io/hook: PostSync` annotation.
3. **Explicit Argo CD annotations win:** If a resource carries both `helm.sh/hook` and `argocd.argoproj.io/hook`, Argo CD honors `argocd.argoproj.io/hook` and ignores the Helm annotation. Use this in Kustomize post-renderers or chart overrides to disable or re-phase an upstream chart hook without forking the chart.
4. **CRD hooks in `PreSync`:** Upstream charts that install CRDs via a `pre-install` Job instead of `crds/` can fail if later resources in the same `Sync` phase fail Kubernetes OpenAPI validation before the `PreSync` Job finishes. Enable `SkipDryRunOnMissingResource=true` in `syncOptions` when a `PreSync` hook creates CRDs dynamically.

## Failure Modes

- **Job stuck in `Syncing` forever:** A `PreSync` or `PostSync` Job with `restartPolicy: OnFailure` and a crashing container never reaches `Complete` or `Failed` if `backoffLimit` is high, blocking the Argo CD sync operation until timeout. Set explicit `backoffLimit` and `activeDeadlineSeconds` on all hook Jobs.
- **Orphaned RBAC for hooks:** If a `pre-install` Job references a `ServiceAccount` or `ConfigMap` that is *not* annotated as `pre-install` (meaning it belongs to the main `Sync` phase), the `PreSync` Job fails to start because its `ServiceAccount` does not exist yet. Annotate supporting `ServiceAccount`, `Role`, and `RoleBinding` manifests with the same `PreSync` hook (and a lower weight) or create them in an earlier sync wave.
