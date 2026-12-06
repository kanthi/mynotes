---
title: Argo CD Components
---

# Argo CD Components

Argo CD is architected as a set of decoupled Kubernetes microservices rather than a single monolithic binary. Separating API serving, Git manifest rendering, cluster state watching, and caching isolates blast radius and lets operators scale each bottleneck independently.

## Core Control-Plane Services

```text
  [ User / CI / Webhook ]
            |
            v
   +-----------------+       +------------------+
   |  argocd-server  | <---> | argocd-dex-server|
   +-----------------+       +------------------+
            |
            v  (gRPC / Redis)
   +-------------------------------+       +-------------------+
   | argocd-application-controller | <---> |   argocd-redis    |
   +-------------------------------+       +-------------------+
            |             |
            v             v
   [ Target Clusters ]  +--------------------+
                        | argocd-repo-server | <---> [ Git / OCI ]
                        +--------------------+
```

### `argocd-server` (API, UI, and Webhook Gateway)

`argocd-server` is a stateless Deployment exposing the gRPC/REST API, the Web UI, and the `/api/webhook` endpoint. It enforces Casbin-based RBAC policies (`argocd-rbac-cm`), validates OIDC/JWT tokens, and proxies live pod logs and `exec` sessions. It never renders manifests or runs sync loops itself; it writes desired `Application` state and sync operations to the Kubernetes API and queries Redis for cached resource trees.

### `argocd-application-controller` (Reconciliation Engine)

`argocd-application-controller` is a `StatefulSet` that runs the actual Kubernetes reconciliation loop. It maintains Informer caches for every registered cluster, computes diffs, evaluates resource health, and applies manifests during syncs.

In large fleets (100+ clusters or 2,000+ applications), the controller scales horizontally via **sharding**: setting `replicas: N` and `ARGOCD_CONTROLLER_SHARD` (or dynamic cluster distribution) partitions target clusters across controller pods so each pod only holds Informer caches for its assigned shard.

### `argocd-repo-server` (Isolated Manifest Renderer)

`argocd-repo-server` is a stateless Deployment responsible solely for cloning Git repositories, pulling OCI Helm charts, and executing `helm template`, `kustomize build`, Jsonnet, or Config Management Plugins (CMPs).

> [!IMPORTANT]
> `argocd-repo-server` has **zero Kubernetes API credentials**. Because rendering untrusted Helm charts or Kustomize plugins executes arbitrary templating binaries, isolating rendering away from cluster credentials prevents a malicious chart from accessing cluster secrets.

### `argocd-redis` (Ephemeral State Cache)

Redis stores rendered manifest bundles, Git commit-to-manifest mappings, and serialized live resource trees for fast UI queries. All authoritative state lives in Git and Kubernetes `etcd` (`Application` and `AppProject` CRs); Redis is strictly an ephemeral cache. In HA installations, `redis-ha` runs with Sentinel failover.

### Supporting Controllers

- **`argocd-applicationset-controller`**: Watches `ApplicationSet` CRs and generates/deletes child `Application` resources from Git directory trees, cluster secrets, or pull request generators.
- **`argocd-notifications-controller`**: Monitors `Application` status transitions (`on-sync-failed`, `on-health-degraded`) and dispatches alerts to Slack, PagerDuty, or HTTP webhooks.
- **`argocd-dex-server`**: Optional OIDC identity broker translating upstream enterprise directories (GitHub Org, GitLab, LDAP, SAML) into OIDC tokens for `argocd-server`.

## Inspecting Component Health and Sharding

Verify all core pods, check controller shard distribution, and inspect Repo Server rendering performance from the CLI:

```bash
# List all Argo CD control-plane workloads and their readiness
kubectl -n argocd get deployments,statefulsets

# Verify cluster-to-controller shard assignments
argocd admin cluster stats --namespace argocd

# Check Redis memory usage and key eviction stats
kubectl -n argocd exec deploy/argocd-redis -- redis-cli info memory | grep -E "used_memory_human|maxmemory_human"
```

## Component Failure Modes

| Component | Failure Mode | Operational Impact | Mitigation |
| :--- | :--- | :--- | :--- |
| **`argocd-repo-server`** | `/tmp` disk full from large monorepo clones | All apps using that repo fail with `rpc error: ... no space left` | Mount an `emptyDir` with explicit `sizeLimit` or ephemeral NVMe volume; enable shallow clones |
| **`argocd-redis`** | Memory exhaustion / eviction storm | UI slows down; Repo Server CPU spikes from constant cache misses | Increase Redis `maxmemory`, tune `timeout.reconciliation`, and deploy `redis-ha` |
| **`argocd-application-controller`** | Single-pod OOM on large cluster Informers | Continuous controller restarts and stalled syncs | Shard clusters across multiple `StatefulSet` replicas; filter unused CRDs via `resource.exclusions` |
| **`argocd-server`** | Webhook TLS or secret mismatch | Git pushes are ignored until the 3-minute polling timer fires | Verify `webhook.github.secret` in `argocd-secret` and check `argocd-server` logs for `400`/`403` |
