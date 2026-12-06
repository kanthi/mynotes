---
title: Monitoring Repository Health
---

# Monitoring Repository Health

A version control server can return `HTTP 200` on health checks while individual repositories degrade silently. Corrupt packfiles, thousands of unpacked loose objects, missing multi-pack indexes, and stale lockfiles cause CPU spikes during `git-upload-pack`, failed pushes, and broken clones long before disk space runs out.

Repository health monitoring tracks the internal structural state of bare Git directories on disk and triggers automated maintenance before user-facing latency degrades.

## Structural Health Indicators

Monitor these six structural metrics per repository (or per storage shard):

| Indicator | Healthy State | Warning Threshold | Failure Impact |
| :--- | :--- | :--- | :--- |
| **Loose objects** (`count`) | `< 1,000` | `> 5,000` | Slow object lookups, excessive inode usage, high `stat()` overhead |
| **Packfile count** | `1–5` packs | `> 20` packs | Degraded delta compression, slow `pack-objects` negotiation |
| **Commit-graph** | Present & valid | Missing or stale `> 7d` | `O(N)` commit walks during `git log`, `merge-base`, and `rev-list` |
| **Reachability bitmaps** | `.bitmap` exists | Missing on active repos | High CPU on full clones and CI fetches |
| **Stale `.lock` files** | `0` older than `15m` | Any `.lock` `> 15m` | Blocked ref updates (`cannot lock ref`), stalled `gc` |
| **Object integrity** (`fsck`) | `0` errors | Any `> 0` | Corrupt clones, failed pushes, silent data loss |

## Automated Health Exporter

Running `git fsck --full` across thousands of repositories every five minutes will saturate storage IOPS. Instead, split checks into two cadences:

- **Fast structural scan (every 5–15 minutes)**: Inspect `git count-objects -v`, packfile counts, commit-graph existence, and stale `.lock` files. This reads only metadata and completes in milliseconds per repository.
- **Deep integrity scan (nightly / weekly, rate-limited)**: Run `git fsck --connectivity-only` or `--full` with `ionice` and `nice` across a rolling shard of repositories.

The following Python exporter emits Prometheus textfile metrics for node_exporter's `textfile_collector`:

```python
#!/usr/bin/env python3
"""Collect structural Git repository health metrics in Prometheus textfile format."""

import os
import subprocess
import sys
import time
from pathlib import Path

STALE_LOCK_SECONDS = 900  # 15 minutes


def count_objects(repo_dir: Path) -> dict[str, int]:
    res = subprocess.run(
        ["git", "-C", str(repo_dir), "count-objects", "-v"],
        capture_output=True,
        text=True,
        check=True,
    )
    stats: dict[str, int] = {}
    for line in res.stdout.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        val = val.strip()
        if val.isdigit():
            stats[key.strip()] = int(val)
    return stats


def stale_locks(repo_dir: Path, now: float) -> int:
    count = 0
    for root, _, files in os.walk(repo_dir):
        for name in files:
            if name.endswith(".lock"):
                mtime = (Path(root) / name).stat().st_mtime
                if (now - mtime) > STALE_LOCK_SECONDS:
                    count += 1
    return count


def has_bitmap(repo_dir: Path) -> int:
    pack_dir = repo_dir / "objects" / "pack"
    if not pack_dir.is_dir():
        return 0
    return 1 if any(pack_dir.glob("*.bitmap")) else 0


def has_commit_graph(repo_dir: Path) -> int:
    info_dir = repo_dir / "objects" / "info"
    if (info_dir / "commit-graph").is_file():
        return 1
    if (info_dir / "commit-graphs" / "commit-graph-chain").is_file():
        return 1
    return 0


def main() -> int:
    repos_root = Path(sys.argv[1])
    now = time.time()
    lines = [
        "# HELP vcs_repo_loose_objects Number of loose objects in repository",
        "# TYPE vcs_repo_loose_objects gauge",
        "# HELP vcs_repo_pack_files Number of packfiles in repository",
        "# TYPE vcs_repo_pack_files gauge",
        "# HELP vcs_repo_pack_kib Total packfile size in KiB",
        "# TYPE vcs_repo_pack_kib gauge",
        "# HELP vcs_repo_stale_locks Lock files older than 15 minutes",
        "# TYPE vcs_repo_stale_locks gauge",
        "# HELP vcs_repo_has_bitmap Whether a reachability bitmap exists (1=yes, 0=no)",
        "# TYPE vcs_repo_has_bitmap gauge",
        "# HELP vcs_repo_has_commit_graph Whether a commit-graph exists (1=yes, 0=no)",
        "# TYPE vcs_repo_has_commit_graph gauge",
    ]

    for repo_dir in sorted(repos_root.glob("*/*.git")):
        if not (repo_dir / "objects").is_dir():
            continue
        label = f'repo="{repo_dir.parent.name}/{repo_dir.name}"'
        try:
            stats = count_objects(repo_dir)
            lines.append(f"vcs_repo_loose_objects{{{label}}} {stats.get('count', 0)}")
            lines.append(f"vcs_repo_pack_files{{{label}}} {stats.get('packs', 0)}")
            lines.append(f"vcs_repo_pack_kib{{{label}}} {stats.get('size-pack', 0)}")
            lines.append(f"vcs_repo_stale_locks{{{label}}} {stale_locks(repo_dir, now)}")
            lines.append(f"vcs_repo_has_bitmap{{{label}}} {has_bitmap(repo_dir)}")
            lines.append(f"vcs_repo_has_commit_graph{{{label}}} {has_commit_graph(repo_dir)}")
        except subprocess.CalledProcessError as exc:
            print(f"Error inspecting {repo_dir}: {exc}", file=sys.stderr)

    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <repos-root>", file=sys.stderr)
        sys.exit(2)
    sys.exit(main())
```

> [!WARNING]
> Exporting per-repository Prometheus labels works well up to a few thousand repositories. Beyond `5,000` repositories, aggregate by storage shard and emit only top-N outliers or threshold violations to avoid Prometheus cardinality exhaustion.

## Safe Automated Maintenance

Modern Git (2.30+) provides `git maintenance run` as a safer replacement for ad-hoc `git gc` cron jobs. On bare server repositories, configure geometric repacking (`--geometric=2`) and incremental commit-graph updates so large monorepos do not rewrite multi-gigabyte packfiles on every minor push:

```bash
# Enable geometric repacking and commit-graph maintenance on a bare repository
git -C /var/opt/vcs/repositories/org/monorepo.git maintenance run --task=commit-graph
git -C /var/opt/vcs/repositories/org/monorepo.git maintenance run --task=incremental-repack
git -C /var/opt/vcs/repositories/org/monorepo.git maintenance run --task=loose-objects
```

When full consolidation is required during a low-traffic window, generate a multi-pack index (`--write-midx`) and reachability bitmap:

```bash
git -C /var/opt/vcs/repositories/org/monorepo.git repack \
  --geometric=2 -d --write-midx --write-bitmap-index
```

## Failure Modes in Repository Maintenance

- **Unreachable object pruning during active pushes**: Running `git gc --prune=now` while a `git-receive-pack` process is writing new objects can delete unreferenced blobs before the incoming ref update completes, corrupting the repository. Always keep a grace period (`--prune=2.weeks.ago` or `gc.pruneExpire=2.weeks.ago`).
- **Stuck `packed-refs.lock`**: If a maintenance job is OOM-killed while packing references, `packed-refs.lock` remains on disk and blocks all branch creations and deletions. Verify no `git pack-refs` PID holds the lock (`fuser` / `lsof`) before removing it.
- **Missing `commit-graph` after `repack`**: A repository with 500,000+ commits without a `commit-graph` forces `git merge-base` and pull request diff calculations to decompress raw commit objects from packfiles on every request, driving storage IOPS to saturation.
