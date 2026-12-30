# Pools, datasets, and snapshots

## Use release notes to guide ZFS upgrades

OpenZFS releases add operational tooling as well as on-disk and performance changes. The 2.3 development notes highlight improvements to userspace pool debugging, task-queue visibility, and machine-readable command output. These can help with diagnosis and automation, but availability depends on the OpenZFS version packaged by the host OS. Before adopting a new command or relying on new behavior, check the release notes and FreeBSD package version; do not treat an upstream feature as present on every supported system.

The [OpenZFS 2.3 feature overview](https://despairlabs.com/blog/posts/2024-10-05-nice-things-in-openzfs-23/) is a version-specific example of the kind of changes worth checking before an upgrade.

ZFS checksums can detect a damaged block even when only one copy exists. Repair requires a valid copy or enough redundancy to reconstruct the data. The pool layout determines both performance and failure tolerance, so plan vdevs around the workload and the number of disks rather than choosing a RAID label by habit.

## Choose vdevs for the failure domain

![FreeBSD ZFS pool, vdev, and dataset hierarchy](../../images/diagram-freebsd-zfs-pool-datasets.svg)

Mirrors provide straightforward growth and strong random I/O. RAID-Z can use capacity more efficiently, but its width and parity affect rebuild behavior and small-write performance. A pool loses data when a top-level vdev is lost, so multiple vdevs change the pool's failure profile. Keep a tested backup outside the pool regardless of redundancy.

Use `zpool status` to inspect health, and schedule scrubs so checksummed data is read and repaired from redundant copies where possible. A scrub cannot reconstruct data when every copy is damaged. Watch pool capacity; performance and recovery options become constrained as a pool fills.

## Model datasets around policy

Datasets let you set independent mount points, quotas, reservations, compression, and snapshot policies. Separate operating-system state, jail roots, databases, and media when their lifecycle differs. For a jail, a dataset per workload can make snapshots and quotas easier to target.

Snapshots are point-in-time references to blocks, not independent backups. They are fast and useful for rollback, but they share the pool's failure domain. Keep retention bounded because long-lived snapshots can pin deleted data and consume space.

## Read a scrub report

Use `zpool status -v` to inspect the pool without starting a new scrub. Read the scan timestamp, the device error counters and the final data-error summary separately. A scrub completed last month says little about a failure this morning.

| Observation | Interpretation |
| --- | --- |
| A mirror reports repaired bytes and no known data errors | Redundancy supplied recoverable data. Check which device recorded errors and whether they recur. |
| The report lists a permanent error for a file | Identify the affected data and verify a separate recovery copy before attempting replacement. |
| The last scan is still in progress | Record the current state and revisit the completed report before drawing conclusions. |

A useful drill is to ask which copy would survive losing the entire pool. A snapshot on that pool shares its fate. Follow [replication and recovery](02-replication-and-recovery.md) to test a restore, and compare your report with the [FreeBSD ZFS handbook](https://docs.freebsd.org/en/books/handbook/zfs/).

## Use properties with intent

Compression such as `lz4` is often a sensible default, but validate it for the data type. Record special settings such as `recordsize`, `atime`, and `sync` in the workload documentation. Changing properties does not rewrite all existing blocks, so measure behavior after the data is rewritten or restored.
