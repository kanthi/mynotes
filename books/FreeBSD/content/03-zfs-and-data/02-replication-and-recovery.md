# Replication and recovery

## Automate snapshots with dataset policy

Snapshot automation works best when retention is defined by dataset role. A tagging tool such as `zfs-autobackup` can select datasets by property and apply separate local and off-site schedules. This reduces per-dataset command lists, but retention pruning can destroy recovery points if the selector or schedule is wrong. Start with a harmless test dataset, inspect the exact snapshot set before enabling deletion, and send replicas to a destination with separate credentials and failure domains.

Run restores periodically. A snapshot job that succeeds every day but has never been restored is an untested assumption. The [tag-based ZFS snapshot workflow](https://it-notes.dragas.net/2024/08/21/automating-zfs-snapshots-for-peace-of-mind/) inspired this policy-oriented approach.

ZFS send and receive can transfer snapshots efficiently to another pool or host. This creates a useful backup path, provided the destination has independent hardware, credentials, and failure modes.

## Replicate a consistent stream

Take snapshots at a defined cadence and send incremental changes from a common base. Protect the receiving host from deletion or credential compromise on the source. A one-way backup account should not be able to erase every prior snapshot.

For databases and other stateful services, coordinate snapshots with the application's consistency requirements. Filesystem snapshots are crash-consistent, but an application may need a checkpoint or quiesce step for a clean recovery point.

## Test restoration

Periodically receive a snapshot into an isolated dataset and verify that files, ownership, jail configuration, and service data are usable. A successful `zfs send` only proves that bytes moved. A restore drill proves that the recovery procedure works.

Plan for host loss: keep the FreeBSD release, pool import details, encryption keys, boot configuration, and service inventory outside the machine. Encrypt off-site backups and keep decryption material in a separate recovery channel. If using native encryption, confirm that the receiving workflow preserves and can load the required keys.

OpenZFS releases add features over time, but a feature flag enabled on a pool can prevent older systems from importing it. Before upgrading a pool's feature set, check every host that may need to read it, including rescue environments.

## Treat long-lived storage as a maintenance practice

A decade-old, multi-disk ZFS NAS can demonstrate that a system may run for years without a drive failure, but a single success story cannot predict another pool's reliability. Monitor SMART and pool health, schedule scrubs, keep replacement parts available, and test restores from an independent backup. RAIDZ protects against selected disk failures; it does not protect against deletion, theft, controller damage, or an operator mistake. The [71 TiB NAS field report](https://louwrentius.com/my-71-tib-zfs-nas-after-10-years-and-zero-drive-failures.html) is useful as an operational account, not a substitute for a recovery plan.
