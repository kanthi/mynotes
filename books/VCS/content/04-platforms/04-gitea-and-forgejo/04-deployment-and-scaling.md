---
title: Deployment and Scaling
---

# Deployment and Scaling

Gitea and Forgejo ship as statically linked Go binaries with an embedded web server, SSH server, task queue, and Git CLI wrapper. Unlike multi-service platforms such as GitLab, a single binary serves HTTP, Git-over-HTTPS, Git-over-SSH, webhooks, package registries, and the Actions coordinator. Understanding where that single-process architecture scales effortlessly—and where shared state forces architectural boundaries—is the difference between a 50 MB homelab instance and a resilient multi-thousand-user deployment.

## Single-Binary Topology and Process Boundaries

In its default configuration, a single `gitea` or `forgejo` process handles:

- **HTTP/HTTPS traffic** (web UI, REST/GraphQL APIs, Git smart HTTP, LFS, and package registries)
- **SSH Git transport** (either via the built-in Go SSH server or by delegating to OpenSSH `AuthorizedKeysCommand`)
- **Background queues** (webhook delivery, mail, repository indexing, mirror syncs, and issue indexing)
- **Actions coordination** (job scheduling and log streaming to/from external `act_runner` or `forgejo-runner` daemons)

```text
                        ┌──────────────────────────────┐
   HTTPS / Git HTTP ───▶│  Reverse Proxy (Caddy/Nginx) │
                        └──────────────┬───────────────┘
                                       │ :3000
   Git SSH (:2222)  ───────────────────▼───────────────┐
                        │   gitea / forgejo binary     │
                        │  ┌──────────┐  ┌──────────┐  │
                        │  │ Web/API  │  │ Queues   │  │
                        │  └──────────┘  └──────────┘  │
                        └──┬────────┬────────┬─────────┘
                           │        │        │
            ┌──────────────▼─┐   ┌──▼───┐   ┌▼───────────────┐
            │ PostgreSQL     │   │POSIX │   │ S3 / MinIO     │
            │ (metadata)     │   │ Disk │   │ (LFS/packages/ │
            │                │   │(Git) │   │  attachments)  │
            └────────────────┘   └──────┘   └────────────────┘
```

The critical constraint in both Gitea and Forgejo is **Git repository storage**: bare Git repositories on disk require POSIX filesystem semantics (atomic `rename()`, hardlinks during `git repack`, and file locking for `packed-refs`). Object storage (S3/MinIO) is supported for **LFS objects, attachments, avatars, Actions artifacts/logs, and packages**, not for the bare `.git` object store itself.

> [!IMPORTANT]
> Never store bare Git repositories on NFSv3 or eventual-consistency network mounts without strict lockd/NFSv4.1+ lease guarantees. Concurrent `git push` operations rely on `.lock` files (`refs/heads/main.lock`) and atomic renames; broken lock semantics corrupt `packed-refs` and lose branch updates.

## Database, Queue, and Storage Tiers

### SQLite vs. PostgreSQL

SQLite (with WAL mode enabled) is viable for personal instances and small teams (up to ~50 active users), because Go's `database/sql` serializes writes cleanly when `SQLITE_JOURNAL_MODE = WAL` and `SQLITE_BUSY_TIMEOUT` is tuned. Beyond small teams, concurrent webhook workers, Actions log ingestion, and API polling trigger `database is locked` errors under bursty write loads.

For production deployments, **PostgreSQL 15+** is the standard choice:

```ini
[database]
DB_TYPE  = postgres
HOST     = postgres.internal:5432
NAME     = forgejo
USER     = forgejo
PASSWD   = ${DB_PASSWORD}
SSL_MODE = require
MAX_OPEN_CONNS = 100
MAX_IDLE_CONNS = 25
CONN_MAX_LIFETIME = 30m
```

### Embedded vs. External Queues and Cache

By default, Gitea and Forgejo use `level` (LevelDB on local disk) for persistent task queues and `memory` for caching. That works for a single node, but any multi-instance or zero-downtime blue/green setup requires externalizing state into **Redis** (or Valkey):

```ini
[cache]
ADAPTER = redis
HOST    = redis://:${REDIS_PASSWORD}@redis.internal:6379/0?pool_size=100&idle_timeout=180s

[session]
PROVIDER        = redis
PROVIDER_CONFIG = redis://:${REDIS_PASSWORD}@redis.internal:6379/1

[queue]
TYPE       = redis
CONN_STR   = redis://:${REDIS_PASSWORD}@redis.internal:6379/2
```

### Object Storage for Large Blobs

Moving LFS, package registries, and CI artifacts out of local disk keeps the Git volume small, fast, and easy to snapshot. Both platforms support S3-compatible object storage via `MINIO` storage type:

```ini
[storage]
STORAGE_TYPE         = minio
MINIO_ENDPOINT       = s3.internal:9000
MINIO_ACCESS_KEY_ID  = ${S3_ACCESS_KEY}
MINIO_SECRET_ACCESS_KEY = ${S3_SECRET_KEY}
MINIO_BUCKET         = forgejo-blobs
MINIO_USE_SSL        = true
MINIO_BASE_PATH      = data/
```

Granular overrides (`[lfs]`, `[attachment]`, `[packages]`, `[actions.artifacts]`) allow keeping attachments in one bucket and ephemeral CI artifacts with a 30-day lifecycle policy in another.

## SSH Transport Scaling: Built-in vs. OpenSSH

There are two ways to serve Git over SSH:

1. **Built-in Go SSH server** (`START_SSH_SERVER = true`, typically listening on port `2222` or `22` with `CAP_NET_BIND_SERVICE`): Zero dependency on host `/etc/passwd` or `sshd`, easy to containerize, and handles key lookup directly in memory/DB.
2. **Host OpenSSH with `AuthorizedKeysCommand`**: `sshd` authenticates the key by invoking `gitea keys` (or `forgejo keys`), then executes `gitea serv key-<id>` over a forced command.

| Dimension | Built-in Go SSH Server | OpenSSH + `AuthorizedKeysCommand` |
| :--- | :--- | :--- |
| Containerization | Self-contained; no `sshd` in container | Requires `sshd` sidecar or host SSH passthrough |
| Throughput & ciphers | Uses `golang.org/x/crypto/ssh`; slightly higher CPU per handshake | Native OpenSSH C implementation; hardware AES-NI/ChaCha20 |
| Connection limits | Controlled via `SSH_SERVER_MAX_CONNECTIONS` | Controlled via `MaxStartups` and `MaxSessions` in `sshd_config` |
| Key lookup overhead | Direct DB/cache query inside process | Spawns a short-lived Go CLI process per SSH auth attempt |

> [!TIP]
> Under heavy CI polling over SSH (hundreds of `git ls-remote` or `git fetch` calls per minute), spawning a Go binary via `AuthorizedKeysCommand` on every handshake adds measurable fork/exec latency. Use the built-in Go SSH server or switch CI runners to short-lived HTTPS tokens.

## CI Runners: Isolation and Autoscale Patterns

Both Gitea Actions (`act_runner`) and Forgejo Actions (`forgejo-runner`) follow a pull-based architecture: runners open outbound HTTPS connections to the forge, poll for queued jobs, and stream logs back. They never require inbound firewall rules.

Production runner topologies fall into three tiers:

- **Static Docker-in-Docker (DinD) or rootless Podman runners**: Suitable for internal teams; requires strict CPU/memory cgroup limits (`--cpus`, `--memory`) in the runner config so a runaway `cargo build` or `npm ci` does not starve co-located jobs.
- **Ephemeral VM runners (LXC/Firecracker/cloud autoscalers)**: Required for untrusted public repositories or multi-tenant organizations, because container escape or privileged `--docker-privileged` builds compromise the runner host and any cached credentials on it.
- **Rootless/unprivileged labels**: Map labels explicitly (for example `ubuntu-24.04:docker://ghcr.io/catthehacker/ubuntu:act-24.04`) and disable `--privileged` unless a dedicated, isolated builder pool handles container image builds.

## High Availability and Failure Modes

### Active-Passive vs. Active-Active

Because Git repositories live on a POSIX filesystem, **active-passive** (a primary node with warm standby + PostgreSQL streaming replication + block-level or ZFS/Btrfs snapshot replication of `REPO_ROOT`) is dramatically simpler and safer than active-active.

Active-active across multiple stateless web nodes is possible *only* if all nodes mount a shared clustered POSIX filesystem (such as CephFS with active-active MDS or enterprise NFSv4.1+ with tested flock/fcntl locking) *and* externalize queues, sessions, and caches to Redis, and use an external search indexer (Bleve on local disk is single-node only; use Elasticsearch/OpenSearch or Meilisearch for multi-node code/issue search).

### Common Production Failure Modes

1. **Unbounded `git-upload-pack` memory/CPU storms**: A misconfigured CI loop or scraper cloning a large monorepo spawns dozens of concurrent `git pack-objects` processes, exhausting RAM and triggering the OOM killer.
   - *Mitigation*: Enable `[git.timeout]` limits, configure `git config --global pack.threads 2` and `pack.windowMemory 256m`, and enable `[repository.upload]` or reverse-proxy rate limiting on `git-upload-pack`.
2. **Webhook retry amplification**: A downstream Jenkins/Argo/Slack endpoint times out after 10 seconds while Gitea/Forgejo queues retries, saturating the webhook worker pool.
   - *Mitigation*: Tune `[webhook] DELIVER_TIMEOUT = 5` and `QUEUE_LENGTH`, and monitor queue depth via the `/metrics` Prometheus endpoint.
3. **Database connection exhaustion during Actions spikes**: Each runner job streams logs and status updates via API. With `MAX_OPEN_CONNS = 0` (unlimited) in `app.ini`, a burst of 200 jobs can exhaust PostgreSQL's `max_connections`.
   - *Mitigation*: Cap `MAX_OPEN_CONNS` per instance (e.g., `80`–`100`) and place PgBouncer in transaction-pooling mode if running multiple replicas.
4. **Full-disk lockup from unpruned Actions logs and LFS orphans**: CI logs and deleted-repo LFS objects accumulate silently until the data volume hits 100%, halting all Git pushes.
   - *Mitigation*: Schedule built-in cron tasks (`[cron.delete_old_actions]`, `[cron.gc_lfs]`) and alert at 75% disk utilization.

## Backup, Restore, and Zero-Downtime Upgrades

`gitea dump` / `forgejo dump` zips the database, `app.ini`, and *all* Git repositories into a single archive. That works for small instances (< 10 GB), but fails at scale because it holds locks or misses concurrent pushes during long tar operations.

For production instances, decouple backups by tier:

1. **PostgreSQL**: Continuous WAL archiving + nightly `pg_basebackup` (or `pgBackRest`).
2. **Git repositories**: Atomic filesystem snapshots (ZFS `zfs snapshot`, LVM thin snapshots, or cloud volume snapshots) synced via `rsync` or `restic`/`borg` to off-site storage.
3. **Object storage**: Cross-region bucket replication or versioned S3 backups.

> [!WARNING]
> Because PostgreSQL metadata (issue numbers, PR head SHAs, webhook state) and Git refs on disk can drift by a few seconds during a live backup, always test restores by verifying `gitea doctor check` / `forgejo doctor check` on the restored staging instance.

Upgrades are binary replacements: stop the service (or drain behind the reverse proxy), swap the single binary, run `forgejo migrate` (or let startup run schema migrations automatically), and restart. Always back up PostgreSQL *before* upgrading across major versions, because schema migrations are forward-only.

See [Architecture Comparison](03-comparison.md) for Gitea vs. Forgejo feature differences and [Hands-On: Gitea and Forgejo](05-hands-on-gitea-forgejo.md) for a complete runnable deployment.
