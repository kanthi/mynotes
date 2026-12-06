---
title: Capacity and TCO
---

# Capacity and TCO

Capacity planning for a version control platform is fundamentally different from sizing a standard CRUD web application. Git servers are CPU- and memory-intensive during packfile negotiation (`git-pack-objects`), I/O-sensitive on storage metadata, and bandwidth-heavy during CI clone storms. Total Cost of Ownership (TCO) analysis must account for all five bottlenecks alongside operational headcount when comparing SaaS seats against self-hosted deployments.

## First-Principles Capacity Dimensions

| Resource | Primary Driver | Sizing Rule of Thumb |
| --- | --- | --- |
| CPU | `git-pack-objects` delta compression on uncached clones | 1 vCPU per 2–4 concurrent full clones |
| RAM | Pack window/depth cache (`pack.windowMemory`) + OS page cache | Keep hot packfiles (`.pack`/`.idx`) resident in page cache |
| Storage IOPS | Random reads on loose objects and ref traversal | NVMe SSDs for Git object stores; never high-latency spinning disks |
| Network Egress | Parallel CI runners cloning large monorepos | Model peak concurrent CI jobs × effective clone size |
| Disk Capacity | Git packfiles + LFS + container/package registries + backups | Provision 2.5×–3× raw repo size for repack headroom and snapshots |

> [!WARNING]
> Under-provisioning RAM on Git storage nodes triggers the Linux OOM killer during concurrent `git-pack-objects` runs. Cap `pack.windowMemory` (for example, `512m` or `1g`) and `pack.threads` in server-side Git config so a burst of simultaneous clones degrades latency gracefully instead of crashing the host.

## TCO Comparison: SaaS vs. Self-Hosted

In 2025–2026 enterprise environments, SaaS pricing (GitHub Enterprise, GitLab.com) bundles platform availability and upgrades into a per-seat fee plus metered storage, egress, and CI runner minutes. Self-hosted deployments eliminate per-seat markups at scale or satisfy air-gap/residency mandates, but introduce fixed infrastructure and SRE costs:

- **SaaS TCO**: `(Seats × Monthly_Seat_Price) + (Extra_Runner_Minutes × Rate) + (LFS_Registry_Storage_Overage) + (Egress_Overage)`.
- **Self-Hosted TCO**: `(Compute + NVMe + Object_Storage + Cross_AZ_Transfer) + (HA_DB_Replicas + Backup_Storage) + (Vendor_License) + (SRE_FTE_Allocation)`.

For organizations under ~250–400 developers without strict air-gap or sovereign-cloud mandates, SaaS almost always wins on TCO once 0.5–1.5 FTE of dedicated SRE maintenance (upgrades, security patching, backup drills, and on-call rotation) is priced in. Above ~1,000 developers—or when heavy GPU/bare-metal CI workloads make metered cloud runners prohibitively expensive—hybrid or self-hosted topologies become cost-effective.

## Runnable Capacity and TCO Model

The following Python script models daily CI bandwidth, required NVMe storage with repack headroom, and a 12-month TCO comparison between SaaS and self-hosted infrastructure:

```python
#!/usr/bin/env python3
"""Estimate VCS clone-storm bandwidth, storage headroom, and annual TCO."""

from dataclasses import dataclass


@dataclass
class Workload:
    developers: int
    ci_clones_per_day: int
    avg_repo_gb: float
    blobless_reduction: float   # e.g. 0.85 means --filter=blob:none cuts transfer by 85%
    lfs_and_registry_tb: float
    saas_seat_monthly_usd: float
    self_hosted_infra_monthly_usd: float
    sre_fte_fraction: float
    sre_annual_loaded_usd: float


def evaluate(w: Workload) -> None:
    effective_clone_gb = w.avg_repo_gb * (1.0 - w.blobless_reduction)
    daily_egress_tb = (w.ci_clones_per_day * effective_clone_gb) / 1024.0
    monthly_egress_tb = daily_egress_tb * 30.0

    # Git packfiles + 2.5x headroom for repacking, snapshots, and growth
    git_storage_tb = (w.avg_repo_gb * 2.5) / 1024.0
    total_storage_tb = git_storage_tb + w.lfs_and_registry_tb

    saas_annual = w.developers * w.saas_seat_monthly_usd * 12.0
    self_hosted_annual = (
        (w.self_hosted_infra_monthly_usd * 12.0)
        + (w.sre_fte_fraction * w.sre_annual_loaded_usd)
    )

    print(f"Effective clone payload : {effective_clone_gb * 1024:.1f} MB")
    print(f"Monthly CI egress       : {monthly_egress_tb:.2f} TB")
    print(f"Provisioned storage     : {total_storage_tb:.2f} TB (incl. 2.5x Git headroom)")
    print(f"SaaS annual TCO         : ${saas_annual:,.0f}")
    print(f"Self-hosted annual TCO  : ${self_hosted_annual:,.0f}")


if __name__ == "__main__":
    sample = Workload(
        developers=600,
        ci_clones_per_day=4000,
        avg_repo_gb=1.8,
        blobless_reduction=0.85,
        lfs_and_registry_tb=12.0,
        saas_seat_monthly_usd=21.0,
        self_hosted_infra_monthly_usd=4200.0,
        sre_fte_fraction=0.75,
        sre_annual_loaded_usd=180000.0,
    )
    evaluate(sample)
```

## Engineering Levers to Cut Cost Without Losing Speed

Before scaling hardware vertically, eliminate wasted CPU and bandwidth in the Git transport layer:

1. **Blobless and shallow CI clones**: Switching CI pipelines from full clones to `git clone --filter=blob:none --depth=1` (or `--sparse` for monorepos) eliminates 80–95% of packfile CPU and egress. See [Clone and Fetch Performance](../07-storage-and-scale/03-clone-and-fetch-performance.md).
2. **Geometric repacking and bitmaps**: Schedule `git repack --geometric=2 -d` and enable packfile bitmaps (`repack.writeBitmaps = true`) so `git-upload-pack` computes reachable objects in milliseconds without walking the entire commit graph on every fetch.
3. **Aggressive artifact and registry retention**: Container layers and CI build caches routinely consume 10× more storage than Git repositories. Enforce automated TTL policies on untagged OCI manifests and expired job artifacts.

## Failure Modes in Capacity and TCO Planning

- **Ignoring cloud NAT gateway and cross-AZ charges**: Self-hosting a forge in one AWS Availability Zone while autoscaling CI runners across three AZs incurs silent per-GB cross-AZ transfer fees that can rival compute costs. Keep runner pools and read caches AZ-local or use VPC endpoints.
- **Unbounded repository growth**: A single team committing 200 MB compiled binaries or unpruned test snapshots inflates backup windows and page-cache pressure for every tenant on the same storage shard. Monitor [repository growth](../07-storage-and-scale/01-repository-growth.md) and enforce pre-receive size limits.
- **Orphaned LFS and registry blobs**: Deleting a branch or tag does not automatically reclaim LFS objects or container layers unless garbage collection runs against unreferenced digests. Without scheduled GC, storage grows monotonically even when active code size is flat.
