# Jail model and lifecycle

## Treat service jails as disposable deployments

Jails can host focused services such as a Git server, message broker, or web application. Keep application data on a distinct dataset, expose only the required ports, and record the service's update and backup procedure next to its configuration. Patch the base jail as well as the application; replacing a jail image does not update persistent data or a separately mounted runtime dependency.

For a patch-level upgrade, build or update a replacement jail, validate the service, then switch traffic and retain the old instance briefly for rollback. The [jail patch update procedure](https://nafn.de/blog/freebsd-patch-updates-for-jails/) and deployment examples for [NATS](https://simonevellei.com/blog/posts/running-nats-on-a-freebsd-jail/) and [Mastodon](https://honeyguide.eu/posts/run-your-own-mastodon-server/) are useful service-specific references.

Interactive applications such as a web browser can also run inside a jail to limit their view of the host. This adds isolation but still shares the kernel, and graphics, sound, and device access make the setup more complex. Use a VM when the stronger kernel boundary matters more than the lighter jail footprint. See the [browser-in-a-jail example](https://www.tumfatig.net/2024/running-web-browsers-in-freebsd-jail/) for implementation details.

## Build and remove jails as repeatable units

Classic jails can use a distinct root tree, while thin-provisioned or ZFS-backed jails can share a base image and keep only their differences. A single-process jail can reduce the installed footprint for a narrowly scoped service, but it also means the image must contain every runtime dependency that process expects. Design the lifecycle in both directions: create from a known release, configure and test, snapshot before upgrades, and remove the jail and its datasets deliberately when retired.

For immutable deployments, snapshot a tested base and clone a new jail for each release. Move traffic only after health checks pass; rollback then means switching back to the previous instance instead of patching a failed jail in place. Keep persistent application state outside the disposable release dataset, and practice cleanup so old clones do not accumulate unnoticed. The [jail container patterns](https://vermaden.wordpress.com/2023/06/28/freebsd-jails-containers/), [jail walkthrough](https://jdgwf.com/posts/2023-08-09-freebsd-jails-made-easy/), and [ZFS-backed immutable deployment example](https://conradresearch.com/articles/immutable-software-deploy-zfs-jails) informed these patterns.

A jail is a set of processes constrained by a root directory, identity, hostname, and selected system resources. It shares the host kernel, so it is lightweight and integrates naturally with the base system, but it is not a separate kernel boundary like a virtual machine.

## Build a jail from explicit inputs

Choose the jail release and root filesystem intentionally. Keep host configuration and jail configuration separate, and store persistent data outside a disposable root where practical. Before starting a service, check that the jail has the expected userland and that its mount points are present.

The built-in `jail` utility and `jail.conf` expose the underlying model. Tools such as Bastille and AppJail provide higher-level workflows for creating, updating, networking, and managing jail templates. They are convenient, but the host administrator still needs to understand the generated mounts, interfaces, and service settings.

## Update without losing state

Separate the jail's base userland from application data. A safe update plan records the current release, snapshots persistent data, updates the base or package set, then checks the service before removing the rollback point. For immutable-style deployments, build a new jail image and switch traffic only after its health checks pass.

Jails can run different userland releases supported by the host kernel, subject to compatibility rules. Keep host and jail releases within supported combinations and test upgrades before applying them to every host.

## Know when to use a VM

Use a jail for trusted services that benefit from low overhead and shared-kernel administration. Use a VM when the workload needs a different kernel, a stronger boundary, or independent kernel configuration. Neither boundary removes the need for patching, backups, and least-privilege service accounts.

## Run network services inside a jail

A game server is a useful example of a workload that benefits from a jail boundary: install its packages and service account inside the jail, expose only the required ports, and keep world data on a dataset with an explicit backup policy. Host the service through the jail's own lifecycle and logs so that a restart or package change does not affect unrelated services. The [Minecraft in a FreeBSD jail walkthrough](https://vermaden.wordpress.com/2025/04/05/minecraft-server-freebsd-jails-container/) demonstrates this pattern.

For routine jail administration, small tools such as `jmore` can make listing and entering jails more convenient, but they sit on top of the native `jls`, `jexec`, and service controls. Keep the underlying commands in your runbook so operations remain understandable if a helper is unavailable. See [the jmore jail manager](https://vermaden.wordpress.com/2024/11/22/new-jless-freebsd-jails-list-manage-tool/).
