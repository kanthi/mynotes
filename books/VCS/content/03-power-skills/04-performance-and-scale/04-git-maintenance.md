---
title: git maintenance
---

# git maintenance

Unmaintained Git repositories degrade along predictable axes: loose objects accumulate on disk, packfiles fragment into dozens of overlapping deltas, `git log` walks commit parent chains without a precomputed graph, and `packed-refs` bloats with stale remote-tracking branches. Historically, `git gc --auto` ran synchronously at the end of `git commit` or `git fetch`, blocking the developer's terminal while repacking gigabytes of history. `git maintenance` replaces synchronous garbage collection with a configurable, scheduled, incremental task runner designed for continuous background upkeep.

## Architecture of `git maintenance`

`git maintenance` separates **what** work runs (tasks) from **when** it runs (schedules) and **where** it is registered (per-user global config pointing to specific repositories).

```text
  ~/.gitconfig [maintenance]
    repo = /path/to/repo-a
    repo = /path/to/repo-b
         │
         ▼
  OS Scheduler (systemd timer / launchd / cron)
         │  invokes: git for-each-repo --config=maintenance.repo maintenance run --schedule=<freq>
         ▼
  Per-Repo Tasks
    ├── hourly  ──▶ prefetch, loose-objects, incremental-repack
    ├── daily   ──▶ commit-graph, loose-objects, incremental-repack, pack-refs
    └── weekly  ──▶ gc (or geometric repack + prune on servers)
```

When you run `git maintenance start`, Git performs three operations:

1. Appends the repository's absolute path to the multi-valued `maintenance.repo` key in your global Git config (`~/.gitconfig`).
2. Sets `maintenance.auto = false` and `maintenance.strategy = incremental` in the local repository's `.git/config`, disabling blocking `gc --auto` invocations during interactive commands.
3. Installs platform-native background timers (`systemd --user` timers on Linux, `launchd` agents on macOS, scheduled tasks on Windows, or `crontab` entries as a fallback).

> [!NOTE]
> `git maintenance` respects the `GIT_TEST_MAINTENANCE_SCHEDULER` environment variable and `--scheduler=<name>` flag, allowing you to force `crontab`, `systemd-timer`, `launchd`, or `schtasks` explicitly in containerized or headless Linux environments where `systemd --user` is unavailable.

## Built-in Maintenance Tasks

Each task targets a specific bottleneck in Git's storage or query path. Understanding what each task touches prevents accidental lock contention or data loss.

| Task | Default Schedule | Primary Artifact Updated | Safe While Working? |
| :--- | :--- | :--- | :--- |
| `prefetch` | `hourly` | `refs/prefetch/*` + packfiles | Yes (never touches `refs/remotes/*`) |
| `loose-objects` | `hourly` / `daily` | `.git/objects/pack/pack-*.pack` | Yes (packs loose objects, prunes only unreferenced ones older than grace period) |
| `incremental-repack` | `hourly` / `daily` | `.git/objects/pack/multi-pack-index` | Yes (uses geometric repacking, avoids full repack) |
| `commit-graph` | `daily` | `.git/objects/info/commit-graph` | Yes (atomic rename of graph chain) |
| `pack-refs` | `daily` | `.git/packed-refs` | Yes (uses `packed-refs.lock`) |
| `gc` | `weekly` (disabled in `incremental`) | Full packfile + prune | Expensive I/O; avoid on active monorepos |

### `prefetch`

`prefetch` fetches all configured remotes into `refs/prefetch/<remote>/*` instead of `refs/remotes/<remote>/*`. Because it never updates your visible remote-tracking branches (`origin/main`), `git status`, `git merge`, and `git rebase` behave identically to before the prefetch. When you later run `git fetch` or `git pull`, Git already has the new objects locally in packfiles, reducing network transfer to a tiny ref negotiation.

### `commit-graph`

Without a commit-graph file, `git log --graph`, `git merge-base`, and `git branch --contains` must inflate and parse raw commit objects from packfiles. The `commit-graph` task writes a binary commit-graph chain with generation numbers (`v2`) and **changed-path Bloom filters** (`--changed-paths`). Changed-path filters let `git log -- path/to/file.go` skip entire commits in O(1) bitmask checks without decompressing tree objects.

### `loose-objects` and `incremental-repack`

`loose-objects` packs loose objects created by recent commits and rebases into a small packfile, then removes loose copies that are now safely inside a pack. `incremental-repack` updates the **multi-pack-index (MIDX)** and performs a geometric repack (`git repack --geometric=2`), merging small packfiles so that pack sizes grow exponentially (e.g., 1 MB, 2 MB, 4 MB, 8 MB) and the total pack count stays logarithmic ($O(\log N)$) without ever rewriting the multi-gigabyte base packfile.

### `pack-refs`

In repositories with thousands of branches or tags, loose ref files under `.git/refs/` cause slow `stat()` storms during `git fetch` or `git show-ref`. `pack-refs` consolidates immutable and stale loose refs into `.git/packed-refs`. (For repositories using the `reftable` backend, `pack-refs` compacts reftable segments instead; see [The Reftable Reference Backend](../01-internals/06-reftable-ref-backend.md).)

## Configuring and Running `git maintenance`

To enable background maintenance on an active repository with the modern incremental strategy:

```bash
cd /path/to/monorepo

# Register the repo and start OS-native timers
git maintenance start

# Verify the local config written by start
git config --list --local | grep -E '^(maintenance|gc)\.'
```

Expected local configuration:

```text
maintenance.auto=false
maintenance.strategy=incremental
```

Inspect registered repositories and active timers:

```bash
# List all repos managed by the global scheduler
git config --global --get-all maintenance.repo

# On Linux with systemd --user, verify timers are active
systemctl --user list-timers 'git-maintenance@*'
```

You can also run a one-off maintenance pass manually—useful in CI/CD runners, container builds, or after a massive rebase:

```bash
# Run all tasks scheduled for 'daily' right now
git maintenance run --schedule=daily

# Run only specific tasks explicitly
git maintenance run --task=commit-graph --task=incremental-repack
```

### Customizing Task Schedules

If your repository has a slow or VPN-gated remote, `prefetch` failing every hour creates noisy logs. Disable `prefetch` locally while keeping local object optimization active:

```bash
git config maintenance.prefetch.enabled false
git config maintenance.commit-graph.schedule hourly
git config maintenance.pack-refs.schedule hourly
```

For large repositories where `git status` and `git log` run constantly, enabling `commit-graph` and `pack-refs` on the `hourly` schedule keeps query latency flat even under heavy branch churn.

## Server-Side and Bare Repository Maintenance

On Git servers, CI caches, and shared mirror volumes, `systemd --user` timers often do not run because there is no active login session. Instead, run `git maintenance` from a system cron job or systemd system timer with `--no-quiet` logging:

```bash
# Run as the git service user on a bare mirror
git -C /srv/git/platform.git maintenance run \
  --task=commit-graph \
  --task=loose-objects \
  --task=incremental-repack \
  --task=pack-refs
```

> [!WARNING]
> Never run `git gc --prune=now` on a server or shared repository while concurrent `git push`, `git fetch`, or `git worktree` processes are active. Pruning unreferenced objects without a grace period (`gc.pruneExpire`, default `2.weeks.ago`) can delete newly uploaded blobs or trees that a concurrent `git receive-pack` has not yet anchored to a ref, corrupting the repository.

## Failure Modes and Diagnostics

### Lock Contention (`Unable to create ... .lock: File exists`)

If a background `git maintenance run` overlaps with a long-running `git fetch` or `git rebase`, one of them will hit `.git/objects/pack/multi-pack-index.lock` or `.git/packed-refs.lock`. `git maintenance` is designed to exit cleanly or skip locked files rather than corrupt state, but stale locks left after a `SIGKILL` or power loss block future runs.

Check for stale lock files before deleting them:

```bash
# Check if any git process holds the lock before removing it
lsof .git/packed-refs.lock .git/objects/pack/multi-pack-index.lock 2>/dev/null
```

Only remove a `.lock` file if `lsof` confirms no `git` process is alive and the file timestamp is older than any plausible operation.

### `prefetch` Consuming Disk Space or Bandwidth

In repositories with large binary assets or CI tags pushed every minute, `refs/prefetch/*` accumulates objects that you never check out. Inspect how many prefetch refs exist:

```bash
git for-each-ref refs/prefetch/ --count=10
git count-objects -vH
```

If `prefetch` is unwanted, disable it (`git config maintenance.prefetch.enabled false`) and delete existing prefetch refs:

```bash
git for-each-ref --format='delete %(refname)' refs/prefetch/ | git update-ref --stdin
```

### Verifying Repository Health After Maintenance

After tuning maintenance tasks, verify the commit-graph, MIDX, and object store integrity:

```bash
# Verify commit-graph chain and Bloom filters
git commit-graph verify

# Verify multi-pack-index consistency
git multi-pack-index verify

# Summarize packfile count and loose object count
git count-objects -vH
```

A healthy maintained repository shows `in-pack` accounting for nearly 100% of objects, `packs` in single digits or low teens, and zero errors from `commit-graph verify` and `multi-pack-index verify`.
