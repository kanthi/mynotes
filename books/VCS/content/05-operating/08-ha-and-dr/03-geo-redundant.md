---
title: Geo-Redundant Deployments
---

# Geo-Redundant Deployments

Single-region high availability protects against individual node or availability-zone failures, but a regional cloud outage, fiber cut, or DNS control-plane failure takes an entire region offline. Geo-redundant deployments replicate state across distant geographic regions to meet strict Recovery Time Objectives (RTO) and Recovery Point Objectives (RPO). Because Git reference updates are non-commutative—two concurrent pushes to `main` in different regions cannot both succeed without consensus—the architecture must explicitly decide where writes are serialized.

## Replication Topologies Compared

| Topology | Write Path | RPO | RTO | Operational Complexity |
| :--- | :--- | :--- | :--- | :--- |
| **Active-Passive Warm Standby** | Primary region only | Seconds to minutes (async WAL + Git sync) | 5–30 minutes (DNS + DB promote) | Low–Medium |
| **Active Read-Replica (Geo)** | Primary region only; secondaries proxy writes | Seconds (async WAL + Git fetch) | 2–15 minutes | Medium |
| **Multi-Node Consensus (Raft)** | Quorum across 3+ nodes/zones (e.g., Gitaly Cluster / Praefect) | Zero (sync quorum) | < 30 seconds (automatic leader election) | High (sensitive to WAN RTT > 10 ms) |

> [!IMPORTANT]
> **Avoid uncoordinated Active-Active Git writes.** Allowing independent `git-receive-pack` writes to the same repository in two regions without synchronous distributed locking or Raft consensus guarantees **split-brain refs**: both regions accept different commits on `main`, and reconciling them later requires manual force-pushes or history rewrites.

## Active-Passive Warm Standby Architecture

For most organizations, an **Active-Passive Warm Standby** in a second region (e.g., `us-east-1` primary, `us-west-2` standby) delivers the best balance of simplicity and reliability:

1. **Database**: PostgreSQL streaming replication (or cloud managed cross-region read replica) continuously ships WAL records to the standby.
2. **Git Repositories**: Post-receive hooks or a replication daemon enqueue modified repositories to sync incrementally over SSH/gRPC (`git fetch` / `gitaly` replication) to the standby storage nodes.
3. **Object Storage**: S3 Cross-Region Replication (CRR) mirrors LFS objects, CI artifacts, and container registry blobs asynchronously.
4. **Compute**: Application, SSH, and CI runner pools in the standby region run at minimal capacity (or scale-to-zero via IaC) with identical configuration and synced secrets.

### Health-Checked Routing and Write Fencing

```haproxy
# HAProxy example: route traffic to Primary, fail over to Standby only when Primary fails health checks
frontend git_https
    bind *:443 ssl crt /etc/ssl/certs/git.pem
    default_backend forge_regions

backend forge_regions
    option httpchk GET /-/health
    http-check expect status 200
    server primary-us-east 10.10.1.50:443 ssl verify required ca-file /etc/ssl/ca.pem check inter 5s fall 3 rise 2
    server standby-us-west 10.20.1.50:443 ssl verify required ca-file /etc/ssl/ca.pem check inter 5s backup
```

## Quorum-Replicated Git Storage (Raft / Two-Phase Commit)

When zero-RPO high availability is required across availability zones (or low-latency metro regions under 5 ms RTT), deploy a consensus-backed Git storage layer such as GitLab's **Gitaly Cluster (Praefect)** or a Raft-backed storage proxy:

1. A client initiates `git push`.
2. The coordinator routes `git-receive-pack` to the primary storage node and replicates the incoming packfile to secondary nodes.
3. Git's **`reference-transaction` hook** pauses the ref update at the `prepared` phase on all voting nodes.
4. Once a quorum (2 of 3 nodes) votes `prepared`, the coordinator issues `committed`, and all quorum nodes update the ref atomically.

This eliminates the single-node disk failure risk of NFS or single-instance block storage while keeping ref state strictly consistent.

## Executing a Safe Regional Failover

Failover fails most often not because replication broke, but because operators skip **fencing the old primary** or overlook auxiliary dependencies. Follow a deterministic runbook:

1. **Fence the Old Primary First**: Before promoting the standby, block writes to the old primary (revoke its DB write role, lock its load balancer, or set `read_only = on` / `git` maintenance lock). Unfenced primaries cause split-brain if a transient network partition heals.
2. **Promote Standby PostgreSQL**: Execute `pg_ctl promote` (or cloud replica promote) and verify `SELECT pg_is_in_recovery();` returns `false`.
3. **Verify Git Sync Watermark**: Compare the latest synced commit timestamps against the promoted DB's last committed transaction timestamp. Any repository with a gap is flagged for reconciliation once the old primary comes back online.
4. **Update DNS / BGP**: Flip the `git.example.com` record (keep TTL <= 60s) to the standby ingress, and verify SSH host keys match the old primary so CI runners do not abort on `REMOTE HOST IDENTIFICATION HAS CHANGED`.

```bash
# Standby promotion verification script
set -euo pipefail

# 1. Confirm PostgreSQL is promoted and writable
IS_REPLICA=$(psql -h 127.0.0.1 -U postgres -tAc "SELECT pg_is_in_recovery();")
if [[ "${IS_REPLICA}" != "f" ]]; then
  echo "ERROR: Database is still in recovery mode" >&2
  exit 1
fi

# 2. Smoke-test a critical bare repository
git -C /var/git/repos/org/core.git fsck --connectivity-only

# 3. Confirm forge health endpoint returns 200 OK
curl -sf https://127.0.0.1/-/health >/dev/null
echo "Standby region promoted and verified."
```

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| **Split-Brain Dual Primary** | DNS failed over to standby while old primary remained reachable to cached clients/runners | Always fence the old primary (revoke DB/LB access or enable read-only mode) before promoting standby |
| **CI Runners Reject Standby SSH Host Key** | Standby region generated its own `/etc/ssh/ssh_host_ed25519_key` on boot | Provision identical SSH host keys across primary and standby from a central secrets manager |
| **Silent Replication Lag** | Async Git sync queue stalled days earlier without alerting | Monitor `max(primary_push_time - standby_sync_time)` per repository and page when lag exceeds RPO |
| **Failover Fails on Expired Certs or Missing KMS** | Standby ingress TLS cert or cloud KMS key was never tested or replicated | Run quarterly live failover drills to the standby region and automate cert/KMS key parity checks |
