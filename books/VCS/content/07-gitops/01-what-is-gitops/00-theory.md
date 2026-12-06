---
title: Theory
---

# Theory: Desired State Lives in Git; the Cluster Converges

GitOps applies closed-loop control theory to infrastructure and application delivery. Instead of pushing imperative commands from a CI pipeline into a cluster and hoping the target matches what was intended, **desired state is declared as versioned files in Git**, and an in-cluster controller continuously observes the live system and drives it to match that declaration.

## The Reconciliation Loop

Every GitOps engine—whether Flux, Argo CD, or a custom Kubernetes operator—executes the same continuous three-phase control loop:

1. **Observe**: Read the declared desired state from a verified Git commit (or OCI artifact) and query the live cluster API for actual state.
2. **Diff**: Compute the structural difference between desired state and actual state.
3. **Act**: Apply only the minimal mutations required to bring actual state into alignment with desired state, then report health and sync status.

```text
  +-------------------+         fetch / verify          +-------------------+
  |   Git Repository  | <------------------------------ |  GitOps Controller |
  |  (Desired State)  |                                 |   (In-Cluster)    |
  +-------------------+                                 +-------------------+
                                                            |           ^
                                                   reconcile|           |observe
                                                            v           |
                                                        +-------------------+
                                                        |   Cluster API     |
                                                        |  (Actual State)   |
                                                        +-------------------+
```

Because the loop runs on a schedule and on webhook events, convergence is **self-healing**. If someone deletes a `Deployment` or modifies a `ConfigMap` manually with `kubectl`, the controller detects the drift on the next tick and restores the state recorded in Git.

## Declarative State vs. Imperative Commands

GitOps requires **declarative** descriptions of *what* should exist, not imperative scripts describing *how* to get there.

An imperative pipeline runs commands like:

```bash
kubectl scale deployment/api --replicas=5
kubectl set image deployment/api api=ghcr.io/org/api:v1.4.2
```

If the second command fails halfway through a rollout or someone scales replicas back down manually, the script has no memory of the intended end state. Re-running an imperative script can also fail when a resource already exists or has mutated.

A declarative manifest states the target end state:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: api
  namespace: prod
spec:
  replicas: 5
  template:
    spec:
      containers:
        - name: api
          image: ghcr.io/org/api@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b
```

Applying this manifest is **idempotent**: applying it once, ten times, or after a partial node failure converges to the exact same 5 replicas running the exact same image digest.

## Why Git Is the Control Plane

Using Git as the source of truth gives operations teams properties that ad-hoc deployment dashboards cannot easily replicate:

- **Cryptographic history**: Every change to production is a Git commit with an author, timestamp, parent commit, and optional GPG/SSH signature.
- **Atomic rollbacks**: Rolling back a bad release is `git revert <sha>`, which creates a new forward commit that restores the previous declarative state while preserving the incident audit trail.
- **Standardized review**: Production changes go through pull requests, `CODEOWNERS` approvals, policy checks (OPA/Kyverno, schema validation), and branch protection before any cluster ever sees them.

> [!IMPORTANT]
> GitOps separates **CI (building and testing artifacts)** from **CD (converging environments)**. CI builds container images, runs tests, and updates a manifest or image tag in Git; the in-cluster controller handles deployment and convergence.

## Convergence Guarantees and Boundaries

Reconciliation loops are powerful, but they are not magic. Understanding what the loop *does* and *does not* guarantee prevents production surprises:

- **Eventual consistency**: Convergence is asynchronous. Merging a PR to `main` does not mean pods are ready 100 milliseconds later; the controller must fetch the commit, render manifests (Kustomize/Helm), apply them, and wait for readiness probes.
- **Scope of management**: A GitOps controller only reconciles resources it owns or is configured to prune. Unmanaged resources created out-of-band remain invisible unless pruning or admission policies enforce ownership.
- **Secrets cannot live in plaintext Git**: Because Git history is permanent and widely readable, secrets must be stored externally (External Secrets Operator, Vault) or encrypted at rest before commit (SOPS, Sealed Secrets) and decrypted only inside the cluster.

## Common Failure Modes

| Failure Mode | Cause | Impact |
| :--- | :--- | :--- |
| Infinite reconcile / crash loop | Controller repeatedly applies invalid or conflicting field (e.g., HPA fighting static `spec.replicas`) | API server churn and degraded sync status; fix by omitting `spec.replicas` when HPA owns scaling |
| Split-brain state | Engineers run `kubectl apply` locally while GitOps controller has auto-sync disabled | Cluster diverges silently from Git until next manual sync overwrites hotfixes |
| Non-deterministic rendering | Helm chart or Kustomize plugin pulls `latest` tag or timestamps during render | Every reconcile tick produces a diff even when Git has not changed |
| Broken rollback | `git revert` reverts manifest, but database schema migration was not backward-compatible | Rollback pods crash on startup; separate backward-compatible schema migrations from app rollouts |
