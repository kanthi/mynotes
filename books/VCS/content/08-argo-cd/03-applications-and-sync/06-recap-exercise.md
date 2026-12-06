---
title: Recap Exercise
---

# Recap Exercise

This lab exercises `syncPolicy` automation, `selfHeal`, `Prune=false` protection, `ServerSideApply=true`, `managedNamespaceMetadata`, `retry` backoff, and `argocd app rollback` end-to-end against a real Kubernetes cluster.

## Prerequisites and Lab Setup

Ensure your local cluster (k3s or kind) has Argo CD installed in the `argocd` namespace and `argocd` CLI logged in. Fork or create a Git repository you can push to, and create an `apps/sync-lab` directory containing two manifests.

Create `apps/sync-lab/configmap.yaml`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: lab-config
data:
  LOG_LEVEL: "info"
```

Create `apps/sync-lab/protected-config.yaml` with `Prune=false`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: lab-protected
  annotations:
    argocd.argoproj.io/sync-options: Prune=false
data:
  RETENTION: "permanent"
```

Create `apps/sync-lab/deployment.yaml`:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: lab-web
spec:
  replicas: 1
  selector:
    matchLabels:
      app: lab-web
  template:
    metadata:
      labels:
        app: lab-web
    spec:
      containers:
        - name: nginx
          image: nginx:1.27-alpine
          ports:
            - containerPort: 80
```

Commit and push these three files to `main`.

## Step 1: Deploy the Application with Production Sync Options

Apply the `Application` manifest (replace `repoURL` with your repository):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: sync-lab
  namespace: argocd
  labels:
    env: lab
    owner: platform
spec:
  project: default
  source:
    repoURL: https://github.com/<your-org>/<your-repo>.git
    targetRevision: main
    path: apps/sync-lab
  destination:
    server: https://kubernetes.default.svc
    namespace: sync-lab
  revisionHistoryLimit: 5
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
      allowEmpty: false
    syncOptions:
      - CreateNamespace=true
      - ServerSideApply=true
      - ApplyOutOfSyncOnly=true
      - PruneLast=true
    managedNamespaceMetadata:
      labels:
        pod-security.kubernetes.io/warn: restricted
        env: lab
    retry:
      limit: 3
      backoff:
        duration: 5s
        factor: 2
        maxDuration: 1m
      refresh: true
```

Apply it and wait for healthy convergence:

```bash
kubectl apply -f sync-lab-app.yaml
argocd app wait sync-lab --sync --health --timeout 120
```

Verify the namespace labels and Server-Side Apply field manager:

```bash
kubectl get namespace sync-lab --show-labels
kubectl -n sync-lab get deployment lab-web -o jsonpath='{.metadata.managedFields[*].manager}'
```

Expected output includes `env=lab`, `pod-security.kubernetes.io/warn=restricted`, and `argocd-controller` in `managedFields`.

## Step 2: Test Self-Healing Against Out-of-Band Drift

Scale the deployment manually using `kubectl`:

```bash
kubectl -n sync-lab scale deployment lab-web --replicas=3
```

Watch Argo CD detect the drift and revert it back to `1` replica:

```bash
kubectl -n sync-lab get deployment lab-web -w
```

Within a few seconds, `READY` returns to `1/1`. Inspect `argocd app get sync-lab` to confirm `Sync Status: Synced`.

## Step 3: Test Pruning vs. `Prune=false`

Delete both `apps/sync-lab/configmap.yaml` and `apps/sync-lab/protected-config.yaml` from Git, commit, and push to `main`. Force an immediate refresh instead of waiting for the 3-minute polling interval:

```bash
argocd app get sync-lab --refresh
```

Verify what happened in the cluster:

```bash
kubectl -n sync-lab get configmap
```

Expected behavior:
- `lab-config` is **deleted** because `automated.prune: true` is enabled.
- `lab-protected` **remains** in the cluster because `argocd.argoproj.io/sync-options: Prune=false` blocked pruning.

## Step 4: Inspect History and Perform a Rollback

Check the revision history:

```bash
argocd app history sync-lab
```

Roll back to the first revision ID (for example, `0` or `1` depending on your output):

```bash
argocd app rollback sync-lab 0
```

Verify two things after the rollback:

1. `lab-config` is restored in the `sync-lab` namespace.
2. Automated sync is now disabled so Argo CD does not immediately self-heal back to `HEAD`:

```bash
kubectl -n argocd get application sync-lab -o jsonpath='{.spec.syncPolicy.automated}'
```

The output is empty. In a real incident, you would `git revert` the bad commit and re-enable `automated` sync.

## Step 5: Clean Up

Delete the `Application` (cascading deletion removes `lab-web` and remaining managed resources; delete the `sync-lab` namespace if you want a clean slate):

```bash
argocd app delete sync-lab --yes
kubectl delete namespace sync-lab
```
