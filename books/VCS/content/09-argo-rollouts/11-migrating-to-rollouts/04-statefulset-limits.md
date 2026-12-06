---
title: StatefulSet Limitations
---

# StatefulSet Limitations

Argo `Rollout` manages **ReplicaSets**, not **StatefulSets**. You cannot convert a `StatefulSet` directly to a `Rollout` or point `spec.workloadRef` at a `StatefulSet`, because `ReplicaSet` pods lack stable ordinal identities, ordered pod creation/termination, and per-pod `PersistentVolumeClaim` (`volumeClaimTemplates`) retention.

## Why `Rollout` Cannot Replace a `StatefulSet`

Kubernetes `StatefulSet` guarantees three invariants that `ReplicaSet` (and therefore `Rollout`) does not implement:

1. **Stable network identity:** Pods are named `<statefulset>-0`, `<statefulset>-1`, `<statefulset>-2` with predictable DNS records under a headless `Service`. `ReplicaSet` generates random suffixes (`-7d9c4b8f9-x2k9p`).
2. **Per-ordinal persistent storage:** `volumeClaimTemplates` binds a dedicated `PersistentVolumeClaim` to each ordinal (`data-db-0`, `data-db-1`). A `Rollout` canary revision creates a second `ReplicaSet` that cannot safely mount or split RWO (`ReadWriteOnce`) block volumes owned by another pod.
3. **Ordered, monotonic lifecycle:** `StatefulSet` starts `0 -> 1 -> 2` and terminates `2 -> 1 -> 0` for quorum systems (Raft, ZooKeeper, etcd, Kafka, PostgreSQL streaming replicas).

> [!IMPORTANT]
> Attempting to set `spec.workloadRef.kind: StatefulSet` on a `Rollout` is unsupported. The Argo Rollouts controller only supports `apps/v1 Deployment` for `workloadRef`.

## Safe Patterns for Stateful Workloads

When you need progressive delivery around stateful systems, choose one of these production patterns instead of forcing a `Rollout` onto a `StatefulSet`:

### 1. Partitioned `StatefulSet` Rolling Updates (Native Kubernetes)

Kubernetes `StatefulSet` already includes a built-in canary mechanism via `spec.updateStrategy.rollingUpdate.partition`:

```yaml
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: search-shard
  namespace: production
spec:
  replicas: 4
  updateStrategy:
    type: RollingUpdate
    rollingUpdate:
      partition: 3
```

With `replicas: 4` and `partition: 3`:

- Only Pod `search-shard-3` (ordinal `>= 3`) receives the new Pod template.
- Ordinals `0`, `1`, and `2` remain on the stable revision.
- After verifying metrics on `search-shard-3`, lower `partition` to `2`, `1`, and finally `0` (automated via Argo CD Sync Waves or a controller/pipeline).

### 2. Separate Stateless Compute from Stateful Storage

If the application only uses `StatefulSet` for local scratch cache or legacy hostnames while actual state lives in an external database or object store:

- Refactor the workload to use `emptyDir` or external state (PostgreSQL, Redis, S3), then migrate it to a `Deployment` and adopt it with `Rollout`.

### 3. Blue-Green Cluster Replication for Databases

For databases or message brokers, progressive delivery happens at the **data replication layer**, not the Pod `ReplicaSet` layer:

- Provision a new `StatefulSet` cluster (green), replicate data asynchronously or via logical replication, validate read queries, then cut over the application `Service` or connection string.

## Failure Modes if Misapplied

- **RWO volume `Multi-Attach` deadlock:** Wrapping a Pod template that mounts a single `ReadWriteOnce` PVC inside a `Rollout` causes canary/blue-green Pods to stick in `ContainerCreating` with `Multi-Attach error for volume` because the new `ReplicaSet` Pod cannot mount a volume still attached to the stable `ReplicaSet` Pod on another node.
- **Split-brain quorum:** Running two `ReplicaSet`s (canary + stable) for a Raft/consensus node creates independent peer identities without ordinal stability, corrupting cluster membership or losing quorum during scale-down.
