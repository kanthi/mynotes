---
title: Database Scaling
---

# Database Scaling

A Git forge splits its state between two fundamentally different engines: Git object storage (immutable, content-addressed blobs/trees/commits plus mutable refs) and a relational database (typically PostgreSQL) that holds everything else. While Git storage scales horizontally by repository sharding, the relational database frequently becomes the first hard bottleneck for merge requests, CI/CD pipelines, permissions checks, and webhook delivery.

## What Lives in the Forge Database

Every Git operation that touches the UI, API, or CI triggers database queries:

- **Identity and Authorization**: Users, groups, nested namespaces, SSH key fingerprints, personal access tokens, and transitive RBAC memberships.
- **Code Review Metadata**: Merge/pull requests, diff note positions, approval rules, and commit-to-MR associations.
- **CI/CD State Machines**: Pipeline graphs, job queues (`ci_builds`), runner heartbeats, job variables, and trace metadata.
- **Event and Audit Streams**: Webhook delivery logs, system audit events, and activity feeds.

Unlike Git objects, these rows are mutable, heavily indexed, and subject to high-concurrency `UPDATE` and `INSERT` workloads.

## Connection Pooling and Read/Write Separation

PostgreSQL forks a dedicated OS process per connection. At 500+ concurrent application workers, CI runners, and background job processors, direct connections exhaust memory and trigger severe context-switching overhead.

### Transaction Pooling with PgBouncer

Deploy PgBouncer in **transaction pooling** mode (`pool_mode = transaction`) between application nodes and PostgreSQL. In transaction mode, a server connection is assigned to a client only for the duration of a single SQL transaction and returned to the pool immediately on `COMMIT` or `ROLLBACK`.

```ini
# /etc/pgbouncer/pgbouncer.ini
[databases]
vcs_prod = host=10.20.1.10 port=5432 dbname=vcs_prod

[pgbouncer]
listen_addr = 0.0.0.0
listen_port = 6432
auth_type = scram-sha-256
pool_mode = transaction
max_client_conn = 4000
default_pool_size = 80
reserve_pool_size = 20
reserve_pool_timeout = 3
server_reset_query =
ignore_startup_parameters = extra_float_digits
```

> [!CAUTION]
> Transaction pooling breaks session-scoped PostgreSQL features: `SET` variables without `LOCAL`, `LISTEN`/`NOTIFY`, advisory session locks (`pg_advisory_lock`), and unnamed/server-side prepared statements unless PgBouncer 1.21+ `max_prepared_statements` is explicitly configured. Route long-lived `LISTEN` workers or migration jobs to a dedicated session-pooled port.

### Read Replicas and Read-Your-Own-Writes

Offload read-heavy forge endpoints—issue lists, blame views, commit history pages, and repository browsing—to PostgreSQL streaming read replicas. However, naive read/write splitting introduces **replication lag bugs**:

1. A developer pushes a new branch or merges a PR (written to Primary).
2. The UI immediately redirects to the branch page or triggers a CI pipeline (read from Replica).
3. Because the WAL stream lags by 50–300 ms, the replica returns `404 Not Found` or stale permissions.

Solve this by **pinning the session to the primary** using the primary's Write-Ahead Log LSN (`pg_current_wal_lsn()`):

```python
# Python example: primary-pinning / LSN-wait pattern after a write
def get_db_connection(user_id: str, min_wal_lsn: str | None = None):
    if min_wal_lsn is None:
        return primary_pool.acquire()

    conn = replica_pool.acquire()
    with conn.cursor() as cur:
        cur.execute("SELECT pg_wal_lsn_diff(pg_last_wal_replay_lsn(), %s::pg_lsn)", (min_wal_lsn,))
        lag_bytes = cur.fetchone()[0]
        if lag_bytes is not None and lag_bytes >= 0:
            return conn

    # Replica has not caught up; fall back to primary for this request
    replica_pool.release(conn)
    return primary_pool.acquire()
```

Store `min_wal_lsn` in a short-lived Redis key or signed cookie per user/project for 5 seconds after any mutating request.

## Partitioning and Vacuum Tuning for High-Churn Tables

In production forges, 80% of database growth and dead-tuple bloat comes from three append-mostly or high-churn tables: `ci_builds`, `webhook_logs`, and `audit_events`. Unpartitioned multi-terabyte tables cause index bloat that no longer fits in `shared_buffers`, turning fast index lookups into random disk reads.

### Declarative Time-Based Partitioning

Partition high-volume event tables by month or week so retention drops become instant `DROP TABLE` / `DETACH PARTITION` metadata operations rather than massive `DELETE` sweeps that generate gigabytes of WAL:

```sql
CREATE TABLE webhook_deliveries (
    id          BIGINT GENERATED ALWAYS AS IDENTITY,
    project_id  BIGINT NOT NULL,
    hook_id     BIGINT NOT NULL,
    status_code SMALLINT NOT NULL,
    duration_ms INTEGER NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (id, created_at)
) PARTITION BY RANGE (created_at);

CREATE TABLE webhook_deliveries_2026_12
    PARTITION OF webhook_deliveries
    FOR VALUES FROM ('2026-12-01 00:00:00Z') TO ('2027-01-01 00:00:00Z');

CREATE INDEX idx_webhook_deliveries_2026_12_project
    ON webhook_deliveries_2026_12 (project_id, created_at DESC);
```

### Autovacuum Tuning on Queue-Like Tables

Tables like `ci_builds` undergo rapid state transitions (`pending` -> `running` -> `success`/`failed`). PostgreSQL's default `autovacuum_vacuum_scale_factor = 0.2` means a 50-million-row table must accumulate 10 million dead tuples before autovacuum even starts. Override thresholds per table:

```sql
ALTER TABLE ci_builds SET (
    autovacuum_vacuum_scale_factor = 0.01,
    autovacuum_vacuum_threshold = 5000,
    autovacuum_analyze_scale_factor = 0.005,
    autovacuum_vacuum_cost_limit = 2000
);
```

## Functional Decomposition and Cell-Based Sharding

When a single PostgreSQL primary hits vertical write limits (CPU saturation from WAL generation, lock contention, or `max_wal_size` I/O), scale out in two stages:

1. **Functional Decomposition**: Split the monolithic database into independent PostgreSQL clusters by domain—for example, `main_db` (users, repos, issues, MRs), `ci_db` (pipelines, runners, job queues), and `registry_db` (container/package metadata). Cross-domain joins are replaced by application-level batch lookups or asynchronous events.
2. **Tenant / Organization Sharding (Cells)**: Partition organizations into isolated **Cells**, each containing its own PostgreSQL cluster, Redis, and Git storage nodes, behind a lightweight global routing layer that maps `org_id` or `repo_path` to a Cell. This bounds the blast radius of schema migrations, vacuum storms, and noisy-neighbor CI workloads.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| **Replication Lag 404s** | Read-after-write queries routed to an async replica before WAL replay completes | Pin user/project reads to primary for 5s or verify `pg_last_wal_replay_lsn()` >= write LSN |
| **Autovacuum Starvation / Wraparound** | Long-running analytical queries hold back `xmin` horizon, preventing dead tuple cleanup on `ci_builds` | Enforce `statement_timeout` (e.g., `15s` for web, `5m` for background) and route analytics to a dedicated `hot_standby_feedback = off` replica |
| **Connection Exhaustion During CI Storms** | Thousands of runners poll `/api/jobs/request` simultaneously, exhausting `max_connections` | Terminate connections in PgBouncer (`transaction` mode), add Redis/in-memory long-polling or backoff jitter on runners |
| **Row Lock Contention on `repositories`** | Concurrent pushes update `last_activity_at` or `size_bytes` on the same repository row | Debounce or batch repository statistics updates in Redis/background workers rather than updating synchronously in the `post-receive` path |
