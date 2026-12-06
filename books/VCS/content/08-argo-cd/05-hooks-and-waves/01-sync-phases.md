---
title: Sync Phases
---

# Sync Phases

Argo CD executes a sync operation across five distinct lifecycle phases: `PreSync`, `Sync`, `PostSync`, `SyncFail`, and `PostDelete`. Each phase serves a specific operational role and is controlled through the `argocd.argoproj.io/hook` annotation.

## The Five Sync Phases

| Phase | Annotation Value | When It Runs | Typical Use Case |
| :--- | :--- | :--- | :--- |
| **PreSync** | `PreSync` | Before any regular manifests are applied | Database schema migrations, pre-flight quota/dependency checks, backup snapshots |
| **Sync** | `Sync` (or no hook annotation) | During the main application sync | Regular manifests (no annotation) or Jobs that must run alongside a specific wave |
| **PostSync** | `PostSync` | After all `Sync` waves are `Synced` and `Healthy` | Smoke tests, integration tests, CDN cache invalidation, Slack/webhook notifications |
| **SyncFail** | `SyncFail` | Only when `PreSync`, `Sync`, or `PostSync` fails | Failure alerts, incident ticket creation, cleanup of temporary state |
| **PostDelete** | `PostDelete` | After all `Application` resources are deleted | External resource teardown (S3 buckets, DNS records, external DB schemas) |

> [!NOTE]
> A single resource can belong to multiple phases by separating values with commas, such as `argocd.argoproj.io/hook: PostSync,SyncFail`, which is useful for a notification Job that reports either success or failure.

## Hook Resource Types

While Kubernetes `Job` and `Pod` are the most common hook kinds, **any Kubernetes resource** can be annotated as a hook—including `Workflow` (Argo Workflows), `ConfigMap`, `Secret`, or custom CRDs.

For Argo CD to know when a hook has finished, the resource type must have a health check that transitions through `Progressing` to `Healthy` or `Degraded`.

- **`batch/v1` `Job`:** Recommended for almost all hooks. Supports `backoffLimit`, `activeDeadlineSeconds`, restart policies, and clean exit status evaluation.
- **`v1` `Pod`:** Supported, but lacks automatic retry semantics (`backoffLimit`) and controller-managed Pod replacement. Prefer `Job`.
- **`argoproj.io/v1alpha1` `Workflow`:** Built-in health check allows multi-step DAGs as a single Argo CD hook.

## Example: `PreSync` Database Migration and `PostSync` Smoke Test

A production microservice typically pairs a `PreSync` migration `Job` with a `PostSync` verification `Job`:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  generateName: payments-db-migrate-
  annotations:
    argocd.argoproj.io/hook: PreSync
    argocd.argoproj.io/hook-delete-policy: BeforeHookCreation
spec:
  backoffLimit: 2
  activeDeadlineSeconds: 300
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: migrate
          image: ghcr.io/acme/payments-api:v2.4.1
          command: ["./payments-api", "migrate", "up"]
          envFrom:
            - secretRef:
                name: payments-db-credentials
```

Once `payments-db-migrate-*` exits `0` (`Healthy`), Argo CD applies the `Deployment` and `Service` in the `Sync` phase, waits for the `Deployment` rollout to become `Healthy`, and then runs the `PostSync` smoke test:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  generateName: payments-smoke-test-
  annotations:
    argocd.argoproj.io/hook: PostSync
    argocd.argoproj.io/hook-delete-policy: HookSucceeded
spec:
  backoffLimit: 1
  activeDeadlineSeconds: 120
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: smoke
          image: curlimages/curl:8.10.1
          command:
            - sh
            - -c
            - curl -fsS http://payments-api.prod.svc.cluster.local/healthz
```

## Hook Deletion Policies

Because hooks are not pruned by Git, Argo CD uses `argocd.argoproj.io/hook-delete-policy` to decide when to delete hook resources from the cluster:

| Policy | Behavior | Best For |
| :--- | :--- | :--- |
| `HookSucceeded` | Deletes the hook immediately after it becomes `Healthy` | Smoke tests, notifications, ephemeral checks where logs are shipped externally |
| `HookFailed` | Deletes the hook if it becomes `Degraded` | Avoiding clutter on transient failures (rarely desired; usually you want failed pods kept for debugging) |
| `BeforeHookCreation` | Deletes the previous hook resource right before creating the new one on the next sync | Database migrations and Jobs where you want to inspect logs of the last run until the next deploy |
| *(omitted)* | Defaults to `BeforeHookCreation` in modern Argo CD (or requires `generateName`) | Explicitness is strongly preferred—always set `hook-delete-policy` |

> [!TIP]
> `BeforeHookCreation` is the best default for production `PreSync` and `PostSync` Jobs: it preserves the most recent `Job` and `Pod` in the cluster so engineers can run `kubectl logs` after a deployment, and automatically cleans it up when the next sync starts.

## `Sync` Hooks vs. Regular Resources

You can annotate a `Job` with `argocd.argoproj.io/hook: Sync` and `argocd.argoproj.io/sync-wave: "1"` to run it *between* regular manifests—for example, seeding initial data after a `StatefulSet` in Wave `0` becomes `Healthy`, but before the API `Deployment` in Wave `2` starts.

The critical difference between a `Sync` hook and an unannotated `Job` in Wave `1` is **diff tracking**:

- An **unannotated `Job`** in Wave `1` stays part of the `Application`'s live manifest tree, affects `Synced`/`OutOfSync` if its template changes, and is pruned if removed from Git.
- A **`Sync` hook `Job`** is ephemeral, excluded from `Synced`/`OutOfSync`, and cleaned up according to `hook-delete-policy`.

## `PostDelete` Hooks

When an `Application` is deleted with cascade (`argocd app delete <app> --cascade`), Argo CD deletes all managed resources and then runs any `PostDelete` hooks.

> [!WARNING]
> `PostDelete` hooks cannot run inside the same namespace that the `Application` itself created and deleted if that namespace is already terminating. Place `PostDelete` hooks in a persistent namespace (such as `argocd` or `platform-ops`) or ensure the target namespace is not managed by the same `Application`.

## Additional Resources

- [Theory: A Sync is a Phased Transaction with Optional Jobs](00-theory.md)
- [Names and Sync Waves](02-generate-name-and-waves.md)
- [Helm Hooks vs Argo Hooks](../07-helm/04-helm-hooks-vs-argo-hooks.md)
