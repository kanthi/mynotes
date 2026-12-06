---
title: Theory
---

# Theory: An Experiment is a Bounded Extra Version

A standard `Rollout` manages a linear transition between two ReplicaSets: `stable` (the current production revision) and `canary` (the candidate revision). That two-slot model breaks down when you need to run three versions concurrently, isolate a fresh baseline from long-lived `stable` pods, or validate a candidate without ever promoting it to 100%. An `Experiment` (`argoproj.io/v1alpha1`) solves this by creating an ephemeral, time-bounded set of ReplicaSets outside the `stable`/`canary` promotion path.

## Why Two Slots Are Not Enough

In a normal canary rollout, `stable` pods have typically been running for hours or days: their JIT compilers are warm, connection pools are populated, and in-memory caches are hot. Comparing a newly booted `canary` pod against a days-old `stable` pod introduces **age bias**—the canary looks slower or consumes more CPU simply because it is cold.

An `Experiment` eliminates age bias by launching a fresh `baseline` ReplicaSet alongside a fresh `candidate` ReplicaSet at the exact same instant, routing identical traffic or shadow requests to both, and tearing both down when the measurement window closes.

Beyond fresh-baseline comparisons, `Experiment` handles three other patterns that `Rollout` alone cannot:

- **Multi-variant testing (A/B/C)**: Running two or more candidate configurations (e.g., different JVM flags or model weights) side by side.
- **Non-promoting validation**: Testing a feature branch or load-test target in a staging or production cluster with guaranteed automatic cleanup.
- **Step-scoped canary experiments**: Running a temporary side-by-side comparison during a `Rollout` step (`steps[].experiment`) before deciding whether to continue the main canary.

## Ownership and Lifecycle State Machine

An `Experiment` acts as a parent controller for two kinds of child resources:

1. **ReplicaSets**: One `ReplicaSet` per entry in `spec.templates[]`. The Experiment controller injects a unique `rollouts-pod-template-hash` label into each template's pods and sets `ownerReferences` pointing to the `Experiment`.
2. **AnalysisRuns**: One `AnalysisRun` per entry in `spec.analyses[]`, started once the Experiment's ReplicaSets become available.

```text
Pending ──(all templates available)──► Running ──(duration / required analyses)──► Successful / Failed / Error / Inconclusive
                                           │
                                           └──(progressDeadlineSeconds exceeded)──► Error
```

Key lifecycle transitions:

- **`Pending`**: The Experiment has been created, and its child ReplicaSets are scaling up. Analyses do not start until all template ReplicaSets reach their desired `availableReplicas`.
- **`Running`**: All template pods are ready. The `duration` timer (if set) begins counting, and all configured `analyses[]` are launched.
- **Terminal states (`Successful`, `Failed`, `Error`, `Inconclusive`)**:
  - If any `AnalysisRun` enters `Failed`, `Error`, or `Inconclusive`, the `Experiment` immediately transitions to that terminal state and aborts remaining runs.
  - If `spec.duration` expires without an analysis failure, the `Experiment` stops non-required analyses and waits only for analyses marked `requiredForCompletion: true` (if any) before completing as `Successful`.
  - If `spec.duration` is omitted, the `Experiment` stays `Running` until all `analyses[]` finish (or indefinitely if no analyses are defined).

## Scale-Down and Cleanup Mechanics

When an `Experiment` reaches a terminal state, it does not delete its ReplicaSets immediately; instead, it scales them down to `0` after `spec.scaleDownDelaySeconds` (default `30` seconds). Scaling to `0` rather than deleting preserves `ReplicaSet` status and events for debugging, while the 30-second delay gives service meshes and `kube-proxy` time to drain endpoints and lets observability agents flush final metrics.

> [!NOTE]
> Deleting the `Experiment` object itself triggers Kubernetes garbage collection, which deletes all owned `ReplicaSet`s and `AnalysisRun`s regardless of `scaleDownDelaySeconds`.

## Failure Modes at the Control-Loop Level

- **Selector leakage into production Services**: If an `Experiment` template shares labels (such as `app: checkout`) with the main `Rollout` Service, `kube-proxy` immediately sends production traffic to the experiment pods before any traffic router rules are applied. Always isolate experiment pods with a distinct label or selector, or route via `rollouts-pod-template-hash`.
- **Unbounded Experiment hangs**: Omitting both `spec.duration` and `spec.analyses` creates an `Experiment` that stays `Running` forever until manually deleted or patched with `spec.terminate: true`.
- **Stuck `Pending` state**: If a template references a non-existent image (`ImagePullBackOff`) or exceeds namespace `ResourceQuota`, the `Experiment` never enters `Running`. Always set `spec.progressDeadlineSeconds` (default `600`) so failed startups surface as `Error` instead of hanging indefinitely.

Next, see [Running Versions Side by Side](01-side-by-side.md) for concrete standalone and Rollout-embedded `Experiment` manifests.
