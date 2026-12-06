---
title: Operational Complexity
---

# Operational Complexity

Hosting Git in production is not serving static files behind a reverse proxy. A self-hosted Git platform combines stateful transactional databases, latency-sensitive filesystem I/O, CPU-intensive packfile compression, real-time webhook dispatch, and arbitrary untrusted code execution in CI runners. Operational complexity scales non-linearly with repository size, concurrency, and availability targets.

## The Hidden Cost Surface of Self-Hosted Git

A small team of ten developers can run a single-binary forge on a 2 vCPU virtual machine for years without noticing infrastructure bottlenecks. As soon as an organization crosses a few hundred active engineers, monorepos, or heavy automated CI polling, four distinct resource profiles collide on the same host:

| Workload | Primary Bottleneck | Secondary Bottleneck | Failure Symptom |
| :--- | :--- | :--- | :--- |
| `git clone` / `git fetch` | CPU (zlib/pack delta) + RAM | Network egress | `504 Gateway Timeout`, OOM kills during `pack-objects` |
| `git push` | Random disk I/O (`fsync`) | Hook / policy evaluation | Push stalls, client `RPC failed` errors |
| Web UI / API / Auth | Database connections + latency | Cache hit rate | Slow diff rendering, `502 Bad Gateway` |
| CI Runners | Ephemeral CPU/RAM + registry I/O | Disk space (layers/caches) | Job timeouts, `no space left on device` |

> [!IMPORTANT]
> Automated CI systems generate orders of magnitude more Git traffic than human developers. A misconfigured polling loop or a CI pipeline performing full `git clone` (depth 0) on every matrix job can saturate CPU and disk I/O even when human activity is near zero.

## Storage, Packfiles, and I/O Contention

Git's on-disk format stores objects either as loose compressed files or inside immutable `.pack` files paired with `.idx` indexes. Every `git push` writes new objects; over time, loose objects and fragmented packfiles degrade read performance and inflate disk usage.

### Local NVMe vs. Network Filesystems

Running bare Git repositories over NFS, Amazon EFS, or similar network filesystems is a frequent source of production outages:

- **Metadata latency:** Resolving refs (`refs/heads/*`, `refs/tags/*`) and traversing loose objects requires thousands of `stat()` and `open()` calls. Network round-trips turn millisecond local operations into multi-second stalls.
- **Lock contention:** Git updates references atomically using `.lock` files (`rename()` + `unlink()`). Distributed lock managers on NFS frequently suffer stale locks or split-visibility bugs under concurrent pushes.
- **Bandwidth amplification:** Repacking a 5 GiB repository over a network mount transfers tens of gigabytes across the network interface, starving concurrent clones.

As detailed in [Storage Architectures](04-storage-architectures.md), modern production platforms keep bare repositories on local NVMe SSDs behind an RPC service (such as Gitaly) or accept the single-node constraint with fast block storage and automated snapshots.

### Background Maintenance and Repacking

Without scheduled maintenance, repository performance decays steadily. Production operators must run non-disruptive background maintenance:

- **Geometric repacking:** Instead of rewriting one massive packfile on every `gc`, `git repack --geometric=2` merges smaller packs only when their sizes form a geometric progression, bounding I/O spikes.
- **Commit-graph and bitmaps:** Generating `commit-graph` files and reachability bitmaps (`repack.writeBitmaps=true`) turns `git log` and `git fetch` reachability walks from seconds of CPU time into milliseconds.
- **Object-pool deduplication:** When hundreds of developers fork a 4 GiB monorepo, linking forks via `objects/info/alternates` to a shared object pool prevents 400x storage amplification—at the cost of careful reference-retention rules so garbage collection in the pool never prunes objects still needed by a fork.

You can benchmark local storage readiness for Git workloads with `fio` before provisioning a host:

```bash
# Measure random 4K read/write IOPS and fsync latency on the target Git volume
fio --name=git-io-probe \
    --directory=/var/opt/git-data \
    --rw=randrw \
    --rwmixread=70 \
    --bs=4k \
    --size=1G \
    --numjobs=4 \
    --iodepth=16 \
    --runtime=30 \
    --time_based \
    --group_reporting \
    --fsync=1
```

## Backup Consistency Across Database and Git Storage

Every Git platform splits truth across at least two independent storage engines:

1. **Relational database (PostgreSQL, MySQL, or SQLite):** Stores users, permissions, issues, merge/pull requests, CI job history, and webhook configurations.
2. **Git storage (bare repositories on disk):** Stores commits, trees, blobs, tags, and branch refs.
3. **Object storage (S3/MinIO or local directories):** Stores LFS objects, CI job logs, build artifacts, avatars, and package registries.

If you run `pg_dump` at `02:00:00` and `tar` the Git repositories at `02:15:00`, any merge or push that occurred in those 15 minutes creates an inconsistent backup: the database references a commit SHA or merge request state that does not match the branch tip on disk, or vice versa.

### Consistent Backup Strategies

- **Quiesced or maintenance-window backups:** Acceptable for small teams; briefly pause writes/queues, snapshot DB and disk together, resume.
- **Point-in-Time Recovery (PITR) + per-repo snapshots:** Stream PostgreSQL Write-Ahead Logs (WAL) continuously and back up Git repositories via bundle/stream APIs (e.g., `gitaly-backup`) or ZFS/LVM atomic snapshots.
- **Restore drills:** An untested backup is not a backup. Verify restores into an isolated staging environment quarterly, checking that `git fsck` passes on restored repositories and that secrets/encryption keys (used for 2FA seeds, CI variables, and webhook tokens) are restored alongside the database.

> [!WARNING]
> Database encryption keys are almost always stored in a configuration or secrets file outside the database itself. Restoring a database dump without the matching secrets file leaves encrypted CI/CD variables, runner tokens, and user 2FA records permanently unreadable.

## Upgrade, Migration, and Schema Blast Radius

Self-hosted platforms tie together schema migrations, background data backfills, and external runner protocols. Upgrading carelessly introduces downtime or irreversible state corruption:

- **Required upgrade stops:** Skipping multiple minor versions often skips intermediate background migrations that transform old column formats before newer releases drop those columns. Always follow the vendor's documented upgrade path.
- **Long-running database migrations:** Adding indexes or altering tables with tens of millions of CI build rows can lock writes if migrations are not executed concurrently (`CREATE INDEX CONCURRENTLY`).
- **Runner version skew:** Upgrading the server without upgrading CI runners can break artifact upload APIs, cache signatures, or TLS/token authentication protocols.
- **Rollback asymmetry:** Rolling back a container image is trivial; rolling back a destructive SQL migration is not. Always snapshot the database immediately prior to any minor or major upgrade.

## CI Runner Fleet Economics and Security

In almost every production deployment, CI/CD execution consumes more compute and causes more operational incidents than Git hosting itself.

### Ephemeral vs. Persistent Runners

- **Persistent shell/VM runners** accumulate stale build caches, stray background processes, leaked environment variables, and disk exhaustion. A single job can poison subsequent jobs on the same host.
- **Ephemeral runners** (Kubernetes pods, autoscaled cloud VMs via Fleeting/Docker Autoscaler, or Firecracker microVMs) provision a clean environment per job and destroy it on completion. This eliminates cross-job contamination and scales compute to zero during off-hours.

### Container Build Security

Allowing CI jobs to mount `/var/run/docker.sock` gives any user who can open a pull request root-equivalent access to the underlying runner host. Production fleets avoid privileged Docker-in-Docker (`DinD`) wherever possible, preferring rootless BuildKit, Podman, or isolated single-use VM runners for container image builds.

## Failure Modes and Sizing Checklist

Use the following operational checklist when auditing an existing deployment or designing a new one:

1. **Shallow clones in CI:** Default CI fetch strategies to `git fetch --depth=1` or `--depth=20` unless full history is required for versioning or linting.
2. **Packfile concurrency limits:** Cap concurrent `git upload-pack` and `git pack-objects` processes per node so a burst of clones cannot trigger Linux OOM-killer against the database or web workers.
3. **Artifact and registry retention:** Enforce TTL policies on CI artifacts, job logs, and untagged container image layers; unbounded object storage grows silently until budgets or quotas break.
4. **Monitoring the right signals:** Alert on `pack-objects` CPU time, PostgreSQL connection pool saturation, background job queue latency, disk IOPS wait (`iowait`), and backup age—not just HTTP `200 OK` health checks.
5. **Architecture alignment:** Match the operational footprint to the team's staffing reality, weighing the trade-offs covered in [Monolith vs. Microservices](07-monolith-vs-microservices.md).
