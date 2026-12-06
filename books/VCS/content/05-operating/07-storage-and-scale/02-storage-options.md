---
title: Storage Options
---

# Storage Options

Git's access patterns are unforgiving: `git-upload-pack` and `git rev-list` memory-map (`.idx`, `.bitmap`, `commit-graph`) and perform thousands of small random reads and `stat()` calls, while `git-receive-pack` requires atomic `fsync`ed renames for ref updates and packfile installation. Choosing the wrong underlying storage medium turns fast Git operations into I/O stalls.

## Comparing Production Storage Backends

| Storage Type | Latency & `mmap` Performance | Concurrency & Locking | Durability & Failover | Best Production Use Case |
| :--- | :--- | :--- | :--- | :--- |
| **Local NVMe** | Lowest latency; ideal for `mmap()` on large packs | Safe for single-node Git; requires app-level replication | Single-node failure domain; replicate via Raft/Gitaly/DGit | High-throughput monorepos and primary Git RPC shards |
| **Cloud Block Storage (EBS `gp3`/`io2`, Ceph RBD)** | Low, predictable latency if provisioned IOPS are sufficient | Single-writer mount per volume; fast failover by re-attaching | Multi-copy within an availability zone | Standard self-hosted GitLab/Forgejo instances |
| **Shared POSIX (NFSv4, EFS, CephFS)** | High metadata (`stat()`) latency; weak `mmap` cache coherency | Fragile `.lock` contention and `git gc` race conditions | Multi-AZ HA out of the box | **Avoid for active Git repos**; legacy read-mostly mirrors only |
| **Object Storage (S3, GCS, MinIO)** | High first-byte latency; not POSIX-mountable for `objects/` | Immutable object PUTs; no POSIX advisory locks | 11-nines durability across AZs/regions | Git LFS blobs, CI artifacts, `git bundle` backups, promisor offload |

## Why Shared POSIX Filesystems (NFS) Fail at Scale

Historically, teams scaled a forge horizontally by mounting one NFS export onto multiple web/Git application nodes. In practice, NFS introduces three severe failure modes for Git:

1. **Metadata amplification**: Checking thousands of loose objects or walking `refs/` over NFS generates synchronous `GETATTR`/`LOOKUP` RPCs, turning a 50 ms local `git status` or `upload-pack` into a multi-second stall.
2. **Stale file handles during `git gc`**: When Node A runs `git repack -d` and unlinks an old `.pack` file while Node B is actively streaming a `git clone` from that `mmap`ed pack, Node B receives `ESTALE` or `SIGBUS` unless `core.packedGitLimit` and grace periods are carefully managed.
3. **Lock-file races**: Git uses `O_CREAT | O_EXCL` `.lock` files (`packed-refs.lock`, `HEAD.lock`). Under network partitions or clock skew, stale locks block pushes until an operator intervenes manually.

Modern Git platforms (GitLab Gitaly, GitHub DGit) eliminate NFS by placing repositories on **local NVMe or dedicated block volumes** fronted by a Git-aware RPC service that replicates writes at the application layer.

> [!IMPORTANT]
> Never mount S3 or GCS via FUSE (`s3fs`, `gcsfuse`) as a live `.git/objects/` directory. Object-storage FUSE layers lack atomic rename semantics and `mmap` coherence, causing silent repository corruption under concurrent pushes or `git gc`.

## Object Storage for LFS, Bundles, and Backups

While S3-compatible object storage is unsuitable for live packfiles, it is the ideal backend for everything outside the hot packfile path:

- **Git LFS**: Store large binary blobs in S3/GCS with pre-signed HTTPS URLs so clients transfer binaries directly from object storage without tying up Git RPC workers.
- **Continuous Backups**: Upload incremental `git bundle` snapshots and `tar`/`zstd` archives of `refs/` and forge SQL dumps to versioned, immutable (Object Lock) buckets.
- **CI/CD Caches & Artifacts**: Offload build caches, container layers, and job logs from block storage to object storage.

## Linux and Git Storage Tuning

For dedicated Git servers running on local NVMe or cloud block volumes, apply these baseline settings:

```ini
# /etc/gitconfig on dedicated Git server nodes
[pack]
	threads = 4
	windowMemory = 1g
	packSizeLimit = 4g
	writeBitmaps = true
[repack]
	writeBitmaps = true
[transfer]
	advertiseObjectInfo = true
[core]
	fsync = objects,derived-metadata,reference
	fsyncMethod = fsync
```

Mount options and kernel tuning for ext4/xfs volumes holding bare repositories:

```text
# /etc/fstab example for dedicated Git data volume
/dev/nvme1n1  /var/opt/git  xfs  defaults,noatime,nodiratime  0  2
```

- **`noatime`**: Eliminates metadata write amplification every time `git-upload-pack` reads a packfile or `.idx`.
- **`pack.windowMemory`**: Caps per-thread memory during `git repack` so concurrent repacks do not trigger the Linux OOM killer on multi-tenant hosts.
- **`core.fsync`**: Ensures newly written packs, `commit-graph`, and ref updates are flushed to persistent storage before acknowledging a push (`git-receive-pack`).
