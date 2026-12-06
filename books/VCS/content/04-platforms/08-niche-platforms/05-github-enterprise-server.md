---
title: GitHub Enterprise Server
---
# GitHub Enterprise Server

GitHub Enterprise Server (GHES) packages the GitHub web application, Git storage engine, Actions orchestrator, Packages registry, and Dependabot into a self-hosted virtual appliance. Organizations deploy GHES in private clouds, bare-metal hypervisors, or air-gapped networks when data residency, regulatory compliance, or network isolation prohibits multi-tenant SaaS hosting.

## Appliance Architecture and Storage Topology

Unlike modular open-source forges where administrators assemble separate database, cache, and Git daemon containers, GHES ships as a monolithic VM image (`.ova`, `.vhd`, `.qcow2`, AMI, or GCP image) with a curated internal service topology. Every service runs inside the appliance and is managed by `ghe-config-apply` rather than direct systemd or config-file edits.

| Internal Component | Responsibility | Scaling & HA Behavior |
| :--- | :--- | :--- |
| **Spokes (DGit)** | Distributed Git object storage and replication | Replicates repos across nodes in HA/Cluster; 3-copy quorum in Cluster mode |
| **MySQL** | Users, organizations, PRs, issues, permissions | Active/passive replication in HA; single-primary in standard |
| **Redis** | Session state, background job queues (Resque/Aqueduct) | Replicated to passive replica in HA |
| **Elasticsearch** | Code search, issue/PR search, audit log indexing | Rebuilt via `ghe-es-reindex` on corruption or major upgrades |
| **MinIO / External Object Store** | Git LFS, Actions artifacts/logs, Packages, Pages | External S3/Azure Blob/GCS required for Actions at scale |
| **Nomad / Actions Runner** | Orchestrates self-hosted runner jobs and workflows | Runners always execute outside the GHES appliance |

> [!IMPORTANT]
> Never modify files inside `/etc` or service configs directly on a GHES appliance. `ghe-config-apply` overwrites manual edits on every configuration run or upgrade. All persistent configuration belongs in `/data/user/common/ghe.conf` or the Management Console (`https://<hostname>:8443`).

### Deployment Topologies

1. **Single Instance**: One VM with root disk (OS/binaries) and attached data disk (`/data/user`). Suitable for evaluation or small teams with acceptable RPO/RTO from snapshots.
2. **High Availability (Active/Passive)**: Two identical appliances where the passive replica continuously streams MySQL binlogs, Redis state, and Spokes Git writes. Failover is **manual** (`ghe-repl-promote`) to prevent split-brain on transient network partitions.
3. **Geo-replication**: Extends HA with read-only replicas in distant regions, serving local `git fetch`/`clone` traffic while forwarding writes to the primary.
4. **Cluster Mode**: Multi-node horizontal scaling across separate compute, storage (Spokes), and database tiers. Reserved for very large deployments (tens of thousands of active users) and requires dedicated GitHub engineering support.

## Provisioning and Configuration Lifecycle

Administrative access to GHES happens over two isolated planes: the web-based Management Console on TCP port `8443` and an administrative SSH shell on TCP port `122` (distinct from Git SSH on port `22`).

```bash
# Connect to the GHES administrative shell (port 122)
ssh -i ~/.ssh/ghes_admin_ed25519 -p 122 admin@git.internal.example

# Inspect current appliance health and service status
ghe-service-list
ghe-diagnostics

# Apply pending configuration changes from /data/user/common/ghe.conf
ghe-config-apply
```

### Subdomain Isolation and TLS

Enabling **Subdomain Isolation** separates user-controlled content (GitHub Pages, raw file downloads, release attachments, avatars) onto distinct hostnames (`pages.git.internal.example`, `raw.git.internal.example`) rather than serving them from the primary domain. Without subdomain isolation, a malicious SVG or HTML file rendered in a repository could share cookies or origin privileges with the main web UI.

> [!WARNING]
> Enabling Subdomain Isolation requires a wildcard TLS certificate (`*.git.internal.example` plus `git.internal.example`) and wildcard DNS records. Rolling it out without matching DNS and TLS immediately breaks avatar loading, raw file views, and Actions artifact downloads.

## Identity, EMU, and GitHub Connect

GHES supports built-in authentication, LDAP, SAML 2.0, and CAS, paired with SCIM for automated user provisioning and deprovisioning. For organizations operating both GHES and GitHub Enterprise Cloud, two architectural patterns govern identity:

- **Standard Accounts with SAML/SCIM**: Users authenticate via the corporate IdP, and SCIM suspends accounts automatically when employees leave. Users retain personal namespaces and can collaborate across organizations.
- **Enterprise Managed Users (EMU)**: The IdP owns the entire lifecycle. Usernames carry an enterprise suffix, personal public repositories are disabled, and all access is strictly scoped to enterprise organizations.
- **GitHub Connect**: Links a private GHES instance to a GitHub.com enterprise account. It enables unified search across private and public repositories, Dependabot vulnerability alerts synced from the GitHub Advisory Database, and access to official GitHub.com Actions without mirroring every action repository manually.

## GitHub Actions and Self-Hosted Runners

GHES does not run workflow jobs on the appliance itself. All workflow execution happens on external self-hosted runners, either static VMs or ephemeral Kubernetes pods managed by **Actions Runner Controller (ARC)**.

```yaml
# Example Helm values for Actions Runner Controller (ARC) scale set targeting GHES
githubConfigUrl: "https://git.internal.example/my-org"
githubConfigSecret: ghes-app-credentials
minRunners: 2
maxRunners: 50
template:
  spec:
    containers:
      - name: runner
        image: ghcr.io/actions/actions-runner:latest
        command: ["/home/runner/run.sh"]
        env:
          - name: ACTIONS_RUNNER_REQUIRE_JOB_CONTAINER
            value: "false"
```

Because Actions generates high-throughput blob traffic (logs, caches, artifacts), GHES requires an external S3-compatible object store (AWS S3, Azure Blob Storage, GCS, or on-prem MinIO/Ceph) before Actions can be enabled in production.

## Backup, Restore, and Upgrades

GHES uses `github-backup-utils` running on an external backup host over SSH (port `122`). Backups are incremental using `rsync` hard-links for Git objects and consistent snapshots for MySQL and Redis.

```bash
# Run an incremental backup from a dedicated backup host
/usr/local/bin/ghe-backup -v

# Verify backup integrity and snapshot timestamps
ls -lh /var/backups/ghes/current/

# Restore to a standby appliance (destructive to target /data/user)
/usr/local/bin/ghe-restore -v -c git-standby.internal.example
```

Upgrades follow two tracks:
- **Hotpatches**: Zero-downtime or minimal-restart security patches applied via `ghe-upgrade <package>.hpkg` without rebooting the VM.
- **Feature Releases**: Major/minor upgrades (e.g., `3.15` to `3.16`) requiring a maintenance window, pre-flight disk space verification, and `ghe-upgrade` with a `.pkg` bundle.

## Common Failure Modes

- **Data Disk Exhaustion (`/data/user`)**: Unbounded Actions logs, unpruned container packages, or runaway MySQL binlogs fill `/data/user`, causing Git pushes and web requests to fail with read-only or 500 errors. Monitor `/data/user` usage below 75% and enforce Actions retention policies.
- **HA Replication Lag and Split-Brain**: Promoting a passive replica while the primary is still reachable over the network creates divergent MySQL and Spokes state. Always fence or power off the failed primary before running `ghe-repl-promote`.
- **Expired SAML/TLS Certificates**: An expired IdP signing certificate or appliance TLS certificate locks all SSO users out of the web UI. Keep the built-in Management Console root password in a break-glass vault (`port 8443`) and maintain an admin SSH key on `port 122`.
- **Backup Snapshot Lock Contention**: Running `ghe-backup` against an under-provisioned appliance during peak CI traffic stalls `rsync` and leaves stale snapshot locks. Schedule backups off-peak and monitor `ghe-backup` exit codes.
