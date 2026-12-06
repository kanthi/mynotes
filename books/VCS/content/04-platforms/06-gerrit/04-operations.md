---
title: Gerrit Operations
---

# Gerrit Operations

Production Gerrit runs as a stateful JVM service backed directly by Git repositories on disk. Since Gerrit 3.0, all review metadata—changes, votes, inline comments, accounts, groups, and project permissions—lives in **NoteDb**, a schema of Git refs and commits stored inside the same bare repositories as the source code. Operating Gerrit reliably in 2025–2026 centers on three subsystems: NoteDb storage and Git packfile maintenance, Lucene or OpenSearch secondary indexing, and multi-node replication or high-availability clustering.

## NoteDb Storage Layout

In NoteDb, every reviewable change is a Git ref under `refs/changes/` inside the target project's bare repository, rather than a row in PostgreSQL or MySQL.

```text
$GERRIT_SITE/git/
├── All-Projects.git/
│   └── refs/
│       ├── meta/config          # Global ACLs, submit requirements, label definitions
│       └── sequences/changes    # Monotonic change number counter
├── All-Users.git/
│   └── refs/
│       ├── users/01/1000001     # Account metadata, SSH keys, preferences
│       └── groups/ab/abcdef...  # Group memberships
└── my-service.git/
    └── refs/
        ├── heads/main           # Branch heads
        └── changes/42/1042/
            ├── 1                # Patch Set 1 commit
            ├── 2                # Patch Set 2 commit
            └── meta             # JSON-in-commit-message review history, votes, comments
```

Because `refs/changes/<shard>/<change-id>/meta` is a standard Git commit chain, every vote, comment, and status transition has an immutable Git commit with author, timestamp, and parent hash.

> [!IMPORTANT]
> Never run destructive `git` commands such as `git gc --prune=now` on live Gerrit repositories while the server is writing refs. Use Gerrit's built-in `gc` task or `jgit gc`, which respects JGit's internal ref-locking and keeps unreferenced patch-set objects intact for the configured grace period.

## Core Configuration (`gerrit.config` and `secure.config`)

Gerrit splits non-secret settings (`$GERRIT_SITE/etc/gerrit.config`) from credentials (`$GERRIT_SITE/etc/secure.config`) using Git's INI config syntax. For a production single-primary or HA node running Gerrit 3.10+, tune JVM heap, JGit packfile caching, and SSH thread pools explicitly:

```ini
# $GERRIT_SITE/etc/gerrit.config
[gerrit]
  basePath = git
  canonicalWebUrl = https://gerrit.example.com/
  serverId = prod-gerrit-01

[index]
  type = lucene
  threads = 4

[core]
  packedGitOpenFiles = 4096
  packedGitLimit = 4g
  packedGitWindowSize = 16k
  streamFileThreshold = 200m

[sshd]
  listenAddress = *:29418
  threads = 48
  batchThreads = 16
  commandStartThreads = 8
  idleTimeout = 10m

[httpd]
  listenUrl = proxy-https://127.0.0.1:8080/

[receive]
  enableSignedPush = false
  maxObjectSizeLimit = 100m

[gc]
  startTime = 02:00
  interval = 1 day
  aggressive = false

[container]
  javaOptions = -XX:+UseG1GC
  javaOptions = -XX:MaxGCPauseMillis=200
  javaOptions = -Xms16g
  javaOptions = -Xmx16g
```

Separating `sshd.batchThreads` from `sshd.threads` prevents automated CI bots (which Gerrit identifies as non-interactive batch users via the `Non-Interactive Users` group) from starving interactive developer `git push` and `git fetch` sessions.

> [!TIP]
> Set `core.packedGitLimit` to roughly 25–40% of the JVM `-Xmx` heap so JGit can memory-map hot packfile windows without triggering `OutOfMemoryError` during large monorepo clones.

## Garbage Collection and Packfile Maintenance

Active Gerrit repositories accumulate loose objects and small packfiles rapidly because every amended patch set creates new commits and `meta` refs. Without scheduled compaction, `git upload-pack` latency degrades and inode usage spikes.

You can trigger or inspect repository GC over SSH as an administrator:

```bash
# Run GC on a specific repository
ssh -p 29418 admin@gerrit.example.com gerrit gc my-service

# Run GC across all repositories (run during low-traffic windows)
ssh -p 29418 admin@gerrit.example.com gerrit gc --all --show-progress
```

For repositories exceeding several gigabytes, enable JGit bitmap generation (`pack.buildBitmaps = true` in `[pack]` or repository `config`) so clone and fetch negotiations compute reachable objects in milliseconds rather than walking full commit graphs.

## Secondary Indexing: Lucene vs. OpenSearch

While NoteDb is the source of truth, Gerrit relies on a secondary index for dashboards, `is:open` queries, change search, and account lookups.

| Aspect | Embedded Lucene | OpenSearch / Elasticsearch |
| :--- | :--- | :--- |
| Deployment | Single-node or active-passive | Multi-primary active-active clusters |
| Index storage | Local disk (`$GERRIT_SITE/index/`) | External cluster |
| Zero-downtime upgrades | Requires offline or online reindex per node | Supports rolling index-version migrations |
| Operational overhead | Minimal | Requires managing OpenSearch cluster |

When upgrading Gerrit across minor versions that bump the index schema, run an online reindex or offline reindex before routing traffic:

```bash
# Offline reindex (containerized or stopped service)
java -jar /var/gerrit/bin/gerrit.war reindex \
  -d /var/gerrit \
  --index changes \
  --threads 8
```

Check index readiness via SSH before enabling a node in your load balancer:

```bash
ssh -p 29418 admin@gerrit.example.com gerrit index start changes --force
```

## High Availability and Multi-Site Replication

Production teams scale Gerrit using one of three patterns depending on latency and RPO/RTO requirements:

1. **Read-only mirrors (`replication` plugin)**: Push branch and tag updates (`refs/heads/*`, `refs/tags/*`) to downstream Git mirrors or CI caches using `$GERRIT_SITE/etc/replication.config`.
2. **Active-active HA (`high-availability` plugin)**: Two or more primaries share a POSIX filesystem (such as NFSv4 or AWS EFS) for `git/` and communicate cache evictions and index updates over HTTP or a broker.
3. **Geo-distributed Multi-Site (`multi-site` + `pull-replication` + Kafka)**: Each region keeps local NVMe storage for `git/`. A Kafka broker streams NoteDb ref-update events, and `pull-replication` fetches updated refs over HTTP/SSH between sites.

A minimal `replication.config` for pushing `main` and release branches to read-only mirrors looks like this:

```ini
# $GERRIT_SITE/etc/replication.config
[gerrit]
  autoReload = true
  replicateOnStartup = false

[remote "ci-mirror"]
  url = ssh://git@mirror.internal.example.com:22/repos/${name}.git
  push = +refs/heads/*:refs/heads/*
  push = +refs/tags/*:refs/tags/*
  threads = 4
  replicationDelay = 5
  rescheduleDelay = 15
  mirror = true
```

## Backup and Disaster Recovery

Because NoteDb stores all state in Git, backups must capture consistent snapshots of `$GERRIT_SITE/git/`, `$GERRIT_SITE/etc/`, and `$GERRIT_SITE/index/`.

1. **Filesystem snapshots (LVM / ZFS / EBS)**: Quiesce or snapshot the volume containing `git/`. Even if a snapshot catches an in-flight push, Git's atomic ref updates (`ref.lock` -> rename) ensure repositories remain structurally valid.
2. **Continuous off-site replication**: Configure a `replication` target with `push = +refs/*:refs/*` (including `refs/changes/*` and `refs/meta/*`) for `All-Projects`, `All-Users`, and all code repositories. In a disaster, a fresh Gerrit binary pointed at those replicated bare repos and reindexed recovers 100% of reviews and ACLs.

## Common Operational Failure Modes

| Symptom | Root Cause | Remediation |
| :--- | :--- | :--- |
| `LockFailedException` on `refs/sequences/changes` | Multiple processes writing to the same bare repo without coordination, or stale `.lock` file after `SIGKILL` | Inspect `All-Projects.git/refs/sequences/` for leftover `.lock` files; ensure no external `git` process writes directly to `$GERRIT_SITE/git` |
| Merged changes still appear as `Open` in search | Secondary index missed a NoteDb update or local Lucene index diverged from another HA node | Reindex the specific change via `ssh ... gerrit index changes <change-id>` or trigger full reindex |
| `git fetch` / CI clones timing out under load | `sshd.batchThreads` exhausted or missing packfile bitmaps | Raise `sshd.batchThreads`, move CI bots to `Non-Interactive Users`, and enable `pack.buildBitmaps = true` |
| Replication queue backlog growing indefinitely | `replicationDelay` too high or unreachable mirror blocking worker threads | Check `ssh ... replication list --detail`, increase `threads`, and set `replicationRetry` limits |
