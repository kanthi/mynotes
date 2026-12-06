---
title: Operations and Licensing
---

# Operations and Licensing

Operating GitLab in production requires matching the deployment topology to team size, maintaining strict backup parity between PostgreSQL and `gitlab-secrets.json`, and respecting required upgrade stops. Licensing decisions directly shape both total cost of ownership (TCO) and which governance features are available at the platform layer.

## Deployment Topologies

GitLab supports three primary production deployment models:

### 1. Omnibus GitLab (Linux Package)

Omnibus bundles Rails, Workhorse, Gitaly, PostgreSQL, Redis, NGINX, and Prometheus into a single `.deb` or `.rpm` package managed declaratively via `/etc/gitlab/gitlab.rb` and `gitlab-ctl reconfigure`.

- **Best for:** Up to ~1,000–2,000 users on a single well-provisioned VM, or as dedicated Gitaly storage nodes in larger multi-node Reference Architectures.
- **Advantage:** Predictable, battle-tested lifecycle management with minimal orchestration overhead.

### 2. Cloud Native Hybrid (Kubernetes + VMs)

Stateless components (Webservice/Puma, Sidekiq, Workhorse, KAS, Registry) run as Kubernetes Pods via the official GitLab Helm chart, while stateful services—**Gitaly**, **PostgreSQL**, and **Redis**—run on dedicated VMs or managed cloud services (RDS/Cloud SQL, ElastiCache/Memorystore).

- **Best for:** Organizations running 2,000+ users or requiring zero-downtime rolling web deployments and horizontal autoscaling of API/Sidekiq pods.
- **Avoid:** Running Gitaly inside Kubernetes pods backed by network-attached persistent volumes for heavy monorepos unless storage IOPS and latency are rigorously benchmarked.

### 3. GitLab.com / GitLab Dedicated

Multi-tenant SaaS (`gitlab.com`) or single-tenant managed cloud (`GitLab Dedicated`) eliminates server, PostgreSQL, and Gitaly operations entirely, leaving the customer responsible only for managing self-hosted CI runners (if private network access is needed).

## Hardware Sizing and Reference Baselines

GitLab's Rails runtime and bundled services have a substantial memory floor:

| Deployment Scale | vCPU | RAM | Storage Notes |
| :--- | :--- | :--- | :--- |
| Lab / Evaluation (<25 users) | 4 | 8 GiB | 4 GiB is bare minimum and risks OOM without swap |
| Small Team (up to 500 users) | 8 | 16 GiB | Local SSD/NVMe for `/var/opt/gitlab/git-data` |
| 1,000–2,000 Users (Single/Split) | 16+ | 32–64 GiB | Offload artifacts/LFS to S3; consider external PostgreSQL |
| 3,000+ Users (HA Reference) | Multi-node | Multi-node | Dedicated Puma, Sidekiq, PgBouncer, 3x Gitaly/Praefect |

> [!CAUTION]
> Never run CI runners on the same host as the GitLab server in production. A single runaway build or container layer unpack will starve PostgreSQL and Gitaly of CPU, RAM, and disk IOPS, taking down the entire platform.

## Backup, Restore, and Zero-Downtime Upgrades

A GitLab backup is split across two artifacts that **must** be backed up together:

1. **Application data backup (`gitlab-backup create`):** Dumps PostgreSQL databases (`main`, `ci`), Gitaly repository bundles (`gitaly-backup`), and local uploads/builds. When object storage is enabled, S3 buckets must be backed up via bucket replication or snapshots separately.
2. **Configuration and encryption secrets (`/etc/gitlab/gitlab-secrets.json` and `/etc/gitlab/gitlab.rb`):** Excluded from `gitlab-backup create` by design so encryption keys are not stored alongside encrypted database dumps.

```bash
# Create an application backup while skipping large transient registries if backed up separately
sudo gitlab-backup create STRATEGY=copy

# Archive configuration and secrets to a separate encrypted location
sudo tar -czf /secure-backups/gitlab-config-$(date +%F).tar.gz \
    /etc/gitlab/gitlab.rb \
    /etc/gitlab/gitlab-secrets.json
```

### Upgrade Path Discipline

GitLab publishes mandatory **required upgrade stops** (for example, `17.5 -> 17.8 -> 17.11 -> 18.0`). Jumping directly across multiple minor versions skips batched background migrations that convert legacy database columns.

- Before upgrading, verify no background migrations are still queued or running in **Admin Area -> Monitoring -> Background Migrations** (or via `gitlab-rake gitlab:background_migrations:status`).
- On multi-node HA deployments, zero-downtime upgrades require following the exact component order (Gitaly -> PostgreSQL/migrations -> Puma/Sidekiq) within supported minor-version jumps.

## Licensing Tiers and Total Cost of Ownership

GitLab licenses per active billable user per month across **Free**, **Premium**, and **Ultimate** tiers. When modeling TCO for self-managed vs. SaaS:

- **SaaS (`gitlab.com`):** Eliminates infrastructure and DBA/SRE labor, includes hosted Linux/macOS/GPU runner minutes (with overage or BYO runners), and receives continuous upgrades.
- **Self-Managed:** Requires factoring in cloud VM/Kubernetes compute, NVMe storage, S3 object storage, PostgreSQL HA, and **0.25–1.0 FTE** of platform engineering time for upgrades, runner fleet maintenance, and incident response.
- **Seat hygiene:** Configure LDAP/SAML group sync and automated user deactivation/blocking for departing employees so inactive accounts do not consume paid seats.

## Operational Failure Modes

1. **Lost `gitlab-secrets.json`:** Restoring a database backup without the matching `gitlab-secrets.json` breaks `db_key_base` decryption. Users cannot log in with 2FA, CI/CD masked variables fail to decrypt, and runner registration/auth tokens break.
2. **Unbounded `ci_job_artifacts` and `uploads`:** Leaving artifact expiration unset (`expire_in`) fills local disks or drives runaway S3 bills. Enforce instance-wide default artifact expiration in Admin Settings.
3. **Skipped required upgrade stops:** Results in `ActiveRecord::StatementInvalid` or missing column errors after upgrade, requiring a full restore to the pre-upgrade snapshot.
4. **PostgreSQL autovacuum lag on `ci_builds`:** Heavy CI pipelines generate millions of dead tuples. Monitor transaction ID wraparound and dead-tuple ratios, and tune `autovacuum_vacuum_cost_limit` on busy instances.
