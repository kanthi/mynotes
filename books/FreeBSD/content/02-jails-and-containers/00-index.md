---
title: Jails and containers
---

# Jails and containers

Jails provide OS-level isolation using the FreeBSD kernel. This part moves from the jail lifecycle to networking, resource boundaries, and orchestration choices.

| Chapter | Scope |
| :--- | :--- |
| [Jail model and lifecycle](01-jail-model-and-lifecycle.md) | Host and jail responsibilities, release trees, and updates |
| [Jail networking with VNET](02-jail-networking-vnet.md) | Shared networking, VNET, epair, bridge, and routing |
| [Jail security and resource limits](03-jail-security-and-limits.md) | Filesystem, devfs, privileges, and isolation pitfalls |
| [Orchestrating jails and OCI workloads](04-jail-orchestration-and-oci.md) | Bastille, Pot, Nomad, AppJail, and OCI compatibility |
