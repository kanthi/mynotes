---
title: Reconciliation and Immutable Infrastructure
---

# Reconciliation and Immutable Infrastructure

Declarative reconciliation only guarantees repeatability when the artifacts being reconciled are **immutable**. If a Kubernetes manifest declares a mutable container tag or relies on in-place host mutations, two clusters synced from the exact same Git commit can run completely different software.

## Mutable Configuration vs. Immutable Artifacts

In mutable infrastructure, servers or long-lived containers are updated in place (`apt upgrade`, SSH scripts, or `docker exec`). Over time, each environment accumulates undocumented state—cached packages, leftover environment variables, and partial upgrades—making rollbacks unreliable.

Immutable infrastructure treats every deployment unit as a read-only artifact built once and replaced wholesale:

1. **Immutable Container Digests**: Instead of referencing `ghcr.io/acme/api:v1.4` or `:latest`, production GitOps manifests pin the cryptographic SHA-256 digest:

```yaml
spec:
  template:
    spec:
      containers:
        - name: api
          image: ghcr.io/acme/api@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08
```

Because the image digest is content-addressed, the container filesystem cannot silently change between staging and production.

2. **Immutable Git Commits as State Transitions**: Every environment change—bumping a replica count, rotating a ConfigMap, or promoting an image digest—is a new Git commit. Rolling back a bad release is `git revert <sha>`, which creates a new forward commit that Argo CD reconciles identically across all target clusters.

```bash
# Audit-friendly rollback via Git rather than imperative kubectl/helm rollback
git revert --no-edit 8a4c91f
git push origin main
```

> [!WARNING]
> Never use `argocd app rollback` when `automated` self-heal sync is enabled. Argo CD's `selfHeal` immediately detects that the rolled-back cluster state differs from Git `HEAD` and re-applies the broken commit. Always roll back by reverting in Git.

## Handling Stateful Exceptions Declaratively

While stateless Pods are disposable, Kubernetes clusters still manage stateful resources: `PersistentVolumeClaim` objects, Custom Resource Definitions (CRDs), and database schema migrations. Replacing these blindly would cause data loss.

Argo CD handles stateful boundaries through explicit sync semantics rather than abandoning declarative state:

- **Sync Phases and Hooks**: Database migrations run as `PreSync` `Job` resources with `argocd.argoproj.io/hook-delete-policy: BeforeHookCreation`, ensuring schemas migrate before new application pods start.
- **Deletion Protection**: Critical stateful resources (`PersistentVolumeClaim`, `StatefulSet`, `Namespace`) carry `argocd.argoproj.io/sync-options: Delete=false` or `Prune=false` so deleting an `Application` or removing a file from Git does not immediately destroy persistent storage.
- **Server-Side Apply (`ServerSideApply=true`)**: Large CRDs (such as Prometheus Operator or Istio CRDs) exceed Kubernetes' 262,144-byte `kubectl.kubernetes.io/last-applied-configuration` annotation limit. Enabling `ServerSideApply=true` delegates field-level ownership tracking to the Kubernetes API server without client-side annotation bloat.

## Failure Modes in Immutable Reconciliation

- **Node Image Cache Collisions with Mutable Tags**: When a manifest uses `:v1.2` with `imagePullPolicy: IfNotPresent`, nodes that pulled `:v1.2` yesterday run different code from new autoscaled nodes that pull a re-pushed `:v1.2` today. Pinning `@sha256:...` eliminates this split-brain entirely.
- **Orphaned Resources When Pruning Is Disabled**: Without `prune: true`, deleting a Service or NetworkPolicy from Git leaves the live object running in the cluster indefinitely, creating silent security or routing drift. Enable `prune: true` by default and protect only explicit stateful resources with `Prune=false`.
- **Out-of-Band `helm upgrade` Collisions**: Running `helm upgrade` manually against a namespace managed by Argo CD creates conflicting Helm release Secrets and causes Argo CD to continuously revert the manual change.
