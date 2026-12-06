# FreeBSD: a practical systems guide

This book collects practical FreeBSD administration, storage, isolation, and virtualization patterns. It is organized around the system interfaces you use to build and operate a host, rather than a tour of every available package.

## Parts

| Part | Focus |
| :--- | :--- |
| [System and operations](content/01-system-and-operations/00-index.md) | Base system, packages, services, and upgrades |
| [Jails and containers](content/02-jails-and-containers/00-index.md) | Jail lifecycle, networking, security, and OCI tools |
| [ZFS and data](content/03-zfs-and-data/00-index.md) | Datasets, snapshots, replication, and recovery |
| [bhyve virtualization](content/04-bhyve-virtualization/00-index.md) | VM creation, images, networking, and management tools |
| [Networking and automation](content/05-networking-and-automation/00-index.md) | PF, WireGuard, cloud-init, Ansible, and operations |

Use a disposable VM for experiments that change boot, disk, firewall, or jail configuration. Keep backups outside the host and rehearse restoration before trusting a storage layout.
