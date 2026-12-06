---
title: Theory
---

# Theory: Reconciliation is Compare Desired to Actual, Forever

Every automated deployment system is built around a single fundamental choice: **edge-triggered push** or **level-triggered reconciliation**. Understanding why Kubernetes and Argo CD chose level-triggered reconciliation explains almost every design decision in modern GitOps.

## Edge-Triggered Push vs. Level-Triggered Control

In an **edge-triggered** system (a traditional CI/CD pipeline), an action runs only when an event fires—such as a merge to `main`. The pipeline executes `kubectl apply -f manifests/` once and exits with status `0`. Once the pipeline finishes, nothing watches the cluster. If a human runs `kubectl edit deployment api`, a node crashes, or a transient API server `503` drops one resource mid-apply, the cluster diverges from Git indefinitely until the next pipeline run.

In a **level-triggered** control loop, a controller continuously observes the **actual state** of the system, compares it against the **desired state**, and computes the minimal set of operations required to converge them:

```text
         +-----------------------------------------+
         |                                         |
         v                                         |
  [ Desired State ] ---> ( Diff ) <--- [ Actual State ]
   (Git / OCI)              |           (K8s API Cache)
                            v
                     [ Action / Apply ]
                     (if Diff != empty)
```

Because the loop runs forever—triggered both by state-change watch events and by a periodic resync timer—it does not care *how* the cluster drifted or *which* intermediate events were missed. Convergence is a property of the current state, not the history of events.

## Idempotency and Deterministic Rendering

A reconciliation loop that runs every few minutes must be **idempotent**: applying the same desired state to an already-converged cluster must produce zero mutations and zero side effects.

Idempotency breaks when manifest generation is non-deterministic:

- **Unpinned timestamps or random values**: Helm templates using `now` or `randAlphaNum` without `lookup` produce a different manifest on every render, forcing Argo CD to report `OutOfSync` permanently.
- **Mutable image tags**: Deploying `app:latest` means Git's desired state stays identical while the actual pod image changes whenever a registry push occurs. Pinning images by immutable digest (`app@sha256:...`) keeps desired state deterministic.
- **Client-side vs. Server-side ownership**: In Kubernetes, admission webhooks, Horizontal Pod Autoscalers (HPAs), and default-value injectors mutate live objects after creation. A naive `diff` treats those cluster-owned fields as drift. Modern reconciliation uses **Server-Side Apply (SSA)** field managers (`managedFields`) and explicit `ignoreDifferences` rules so the controller only owns the fields declared in Git.

> [!NOTE]
> Reconciliation is not a one-time deployment step; it is a continuous convergence invariant. If a cluster cannot be recreated from its declarative source without manual `kubectl` commands, reconciliation is incomplete.

## Control Loop Failure Modes

Continuous reconciliation eliminates silent drift, but it introduces specific control-plane failure modes that must be engineered around:

1. **Sync Storms and Workqueue Saturation**: When thousands of `Application` resources share a single controller and a global resync fires, Kubernetes API server watch caches and Git Repo Server rendering queues can saturate. Production deployments shard controllers across clusters and tune `--status-processors` and `--operation-processors`.
2. **Ping-Pong Reconciliation Loops**: If two controllers claim ownership of the same field—for example, Argo CD sets `spec.replicas: 3` while an HPA scales the Deployment to `7`—each controller's reconciliation undoes the other's work. The fix is removing `spec.replicas` from Git or configuring `ignoreDifferences` with `RespectIgnoreDifferences=true`.
3. **Poison-Pill Manifests**: A syntax error or invalid CRD version committed to Git halts convergence for that application while keeping the previous healthy workload running in the cluster (fail-safe degradation), provided automated pruning does not misinterpret a failed render as an empty manifest list.

## Further Reading

- [Reconciliation and Immutable Infrastructure](02-reconciliation-and-immutable.md) examines how immutable container digests and Git commits form a deterministic state machine.
- [The Argo CD Reconciliation Loop](03-reconciliation-loop.md) maps this abstract control loop onto Argo CD's concrete components.
