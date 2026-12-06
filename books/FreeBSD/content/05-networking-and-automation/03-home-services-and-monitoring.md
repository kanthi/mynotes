# A small FreeBSD home lab

## Benchmark the workload you plan to run

A static-site benchmark comparing a FreeBSD jail with Linux, OpenBSD, NetBSD, and SmartOS on one Intel N150 found similar plain-HTTP throughput for most native and jail/container setups. HTTPS exposed larger differences in CPU headroom, with FreeBSD and the tested Linux hosts performing strongly in that configuration. This is evidence about one CPU, nginx build, TLS stack, and test method—not a platform ranking. Reproduce the test on the hardware, TLS settings, and request pattern that matter to the deployment before making a capacity decision.

The [multi-OS static hosting comparison](https://it-notes.dragas.net/2025/11/19/static-web-hosting-intel-n150-freebsd-smartos-netbsd-openbsd-linux/) includes its setup and caveats and is best read as a methodology example.

## Segment services and management traffic

A home server that exposes public services also needs a deliberate path for administration, storage, and private east-west traffic. Separate those roles with VLANs or bridges where practical, document IPv4 and IPv6 routes, and ensure firewall rules allow management access before changing the edge router. A service jail should receive only the interfaces and ports it needs; database replication and application traffic can remain on a private segment while reverse proxies face the public network.

The [FreeBSD home network case study](https://antranigv.am/posts/2024/06/freebsd-server-network-homelab/) illustrates how a single host can grow into a segmented lab. Treat its hardware and provider details as one design example, then adapt the boundaries to the actual network.

FreeBSD can host a modest home environment with jails for isolated services, ZFS for datasets and snapshots, and bhyve for guests that need a separate kernel. A successful lab is one you can rebuild and restore, not merely one that has many services running.

## Keep service boundaries visible

Place each service in a jail or VM according to its isolation, kernel, and resource needs. Keep configuration under version control, persistent data on named datasets, and inbound access behind a deliberate firewall or private VPN. Avoid exposing jail management or VM consoles to the public network.

For email, source hosting, or a small website, check the operational requirements before deployment: DNS records, TLS renewal, backups, mail reputation, and upgrade cadence can dominate the application installation itself. Prefer a static site or externally managed mail when that reduces risk and maintenance.

## Observe the host and rehearse recovery

Track ZFS health, disk capacity, CPU and memory pressure, service status, and backup results. Simple periodic reports can catch a failed scrub or an unexpectedly growing dataset. Keep logs off the only disk when possible.

Test restoring one jail dataset and one VM. Record how to import the pool, recreate network interfaces, restore keys, and restart services. A compact inventory and tested runbook are more valuable than a dashboard with no recovery procedure.

## Move a jail based installation between hosts

When services live in jails, moving a FreeBSD installation can be staged: prepare the target host with compatible networking and firewall configuration, transfer the jail datasets with ZFS send/receive, check mount points and service configuration, then start the jails and move DNS. Keep the old host available until the new instance passes health checks and clients have moved. This reduces the migration to host setup plus service data transfer, but version compatibility, external storage, and network identity still need explicit checks. See the [host or VM migration walkthrough](https://it-notes.dragas.net/2024/09/16/moving-freebsd-installation-new-host-vm/).
