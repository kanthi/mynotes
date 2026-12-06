---
title: From Git to the Cluster
---

# From Git to the Cluster

Tracing a single commit from `git push` to a healthy `Pod` in a target cluster shows how Argo CD's components, caching, sync phases, and health checks coordinate end to end.

## End-to-End Delivery Flow

Assume a CI pipeline merges a commit to `main` updating `payments-api` to a new immutable image digest (`ghcr.io/acme/payments-api@sha256:4b2f...`).

### 1. Commit Detection (Webhook or Poll)

GitHub/GitLab sends a `POST` webhook to `https://argocd.example.com/api/webhook`. `argocd-server` validates the HMAC signature against `webhook.github.secret` in `argocd-secret`, identifies every `Application` tracking that repository and branch, and invalidates their entries in `argocd-redis`. If the webhook is blocked by a firewall, the Application Controller's 180-second polling timer catches the commit on the next tick.

### 2. Manifest Generation and Caching

The Application Controller sends a `GenerateManifest` gRPC call to `argocd-repo-server`. The Repo Server fetches `main`, resolves it to commit `c91e8a2`, runs `kustomize build` or `helm template`, and returns the resulting Kubernetes YAML list. The rendered output is cached in Redis under key `(repoURL, c91e8a2, path, valuesHash)` so subsequent ticks do not re-run Helm or Kustomize.

### 3. Diff Computation

The Application Controller compares the rendered manifests against its in-memory Informer cache for `prod-eu-01`. It detects that `Deployment/payments-api` has a different `spec.template.spec.containers[0].image` digest and marks the `Application` as `OutOfSync`.

### 4. Phased Sync Execution (`PreSync`, `Sync`, `PostSync`)

When automated sync triggers (or an operator runs `argocd app sync`), Argo CD orders resource application in two dimensions: **phases** (`PreSync` -> `Sync` -> `PostSync`) and **waves** (`argocd.argoproj.io/sync-wave`, ascending integers defaulting to `0`).

```yaml
# Example: Database migration Job runs before Deployment rollout
apiVersion: batch/v1
kind: Job
metadata:
  name: payments-db-migrate
  annotations:
    argocd.argoproj.io/hook: PreSync
    argocd.argoproj.io/hook-delete-policy: BeforeHookCreation
```

```yaml
# Example: Deployment waits for ConfigMap in wave -1
apiVersion: apps/v1
kind: Deployment
metadata:
  name: payments-api
  annotations:
    argocd.argoproj.io/sync-wave: "1"
```

Argo CD waits for every resource in wave `N` to report both `Synced` and `Healthy` before applying wave `N+1`.

### 5. Health Convergence

After applying `Deployment/payments-api`, the Kubernetes `kube-controller-manager` creates a new `ReplicaSet`, schedules pods, and pulls the `@sha256:4b2f...` image. Argo CD's Informer receives the `Deployment` status updates: while `updatedReplicas < replicas`, the `Application` reports `Progressing`. Once all pods pass readiness probes and old pods terminate, `status.health.status` transitions to `Healthy` and `status.sync.status` is `Synced`.

## Tracing and Debugging a Live Rollout

Use the `argocd` CLI to watch every step of a commit rolling out:

```bash
# 1. Trigger a dry-run sync to verify manifest rendering and RBAC
argocd app sync payments-api --dry-run

# 2. Execute sync and stream resource-by-resource status
argocd app sync payments-api --prune

# 3. Block CI/CD or verification scripts until both Synced and Healthy
argocd app wait payments-api --sync --health --timeout 300

# 4. Inspect recent sync history and commit SHAs
argocd app history payments-api
```

> [!TIP]
> In CI verification pipelines, use `argocd app wait <app> --sync --health --timeout 300` rather than polling `kubectl rollout status` directly. It accounts for all sync waves, hooks, and custom resource health checks in one command.

## Failure Modes Along the Path

- **CRD Race Condition**: Applying a `CustomResourceDefinition` and an instance of that CR in the same wave fails because the Kubernetes API server has not yet registered the CRD schema. Place CRDs in `sync-wave: "-1"` (or enable `SkipDryRunOnMissingResource=true` as a `syncOption`).
- **Sync-Wave Deadlock**: If a resource in `sync-wave: "0"` (such as a `Job` or `Deployment` with a broken image) never reaches `Healthy`, wave `"1"` never starts and the sync eventually times out. Inspect `argocd app get <app>` to identify which wave resource is stuck in `Progressing` or `Degraded`.
- **Silent Webhook Drops**: If commits take up to 3 minutes to appear in Argo CD, check `argocd-server` logs for `Received push event` and verify the Git provider's webhook delivery status (`200 OK` vs `401`/`403` or TLS handshake errors).
