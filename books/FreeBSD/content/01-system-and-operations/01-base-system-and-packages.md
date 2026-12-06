# The base system and package boundary

## Join an existing directory with a test-first plan

FreeBSD can use centralized directory identities, but joining a host to Active Directory crosses DNS, Kerberos time synchronization, Samba/winbind, NSS, PAM, and local account policy. Treat a configuration walkthrough as a release-specific case study rather than a copy-paste recipe: package versions and PAM/NSS integration can change. First verify the host's fully qualified name, domain DNS and SRV records, and clock sync; then test authentication and group lookup with a non-privileged account on a disposable host. Keep a local break-glass account and console access, protect SSSD configuration permissions, and verify that a failed directory service does not lock out administrators.

The [FreeBSD 14.1 Active Directory integration example](https://baughj.medium.com/freebsd-active-directory-359d14f29539) describes one SSSD plus Samba/winbind setup and includes a correction that winbind remains required in that configuration. Re-check current FreeBSD, Samba, and SSSD documentation before implementing it.

## Evaluate alternate package tools cautiously

The supported `pkg` and Ports workflows are the baseline for system administration. New package front ends can offer a different user experience or security model, but they may have smaller repositories, fewer maintainers, and less operational history. Before using an alternative on a host, verify its trust model, package provenance, update path, and recovery behavior. Keep the system's critical packages on a workflow that can be reproduced and supported by the team.

The [Bento BSD package manager project](https://github.com/SakamataDenji/bento-bsd) is an example of an emerging alternative worth evaluating in a disposable environment.

## Read the filesystem by purpose

FreeBSD's directory layout separates boot-critical files, the base system, locally installed software, and variable state. Before changing a path, check `hier(7)` and the relevant manual page rather than relying on a Linux convention: `/usr/local` is the usual home for third-party packages, while system configuration and runtime state have their own established locations. This distinction helps keep package-managed files separate from locally maintained configuration and makes upgrades easier to audit.

The [FreeBSD filesystem hierarchy reference](https://man.freebsd.org/cgi/man.cgi?query=hier&sektion=7&manpath=freebsd-release) is the source for this layout overview.

FreeBSD ships a coherent base system: kernel, userland, service scripts, and core tools are developed and released together. Third-party software is installed separately through packages or the Ports Collection. Keeping that distinction clear makes updates and recovery easier to reason about.

## Update the base and packages separately

For a supported release branch, `freebsd-update` applies binary security and release updates to the base system. `pkg` manages prebuilt third-party packages. A typical maintenance window checks both planes:

```sh
freebsd-update fetch
freebsd-update install
pkg update
pkg upgrade
```

Read the release notes before a major version transition, and take a recoverable backup first. Packages may need a second upgrade after a base-system update because ABI versions or library dependencies changed.

The Ports Collection is useful when a package option or patch is not available in the binary repository. It also increases build time and operator responsibility. Prefer packages for routine deployments; maintain a local package repository when a fleet needs a controlled build set.

## Keep configuration reproducible

`/etc` contains host configuration, while `pkg` owns installed package files. Avoid editing package-managed files in place when a supported configuration file or service option exists. Record local changes and keep a recovery copy of `rc.conf`, filesystem tables, PF rules, and boot settings.

When a host runs jails or VMs, pin the release and package set used to build them. A base system update can affect jail userlands, so stage the update and validate the workloads before rolling through multiple hosts.

## Choose the package boundary intentionally

Packages trade some customization for speed and consistency. Ports provide more control at the cost of build maintenance. For a small server, the practical default is the official package repository plus a short list of documented local exceptions.

## Build small, purpose specific FreeBSD images

NanoBSD packages a reduced FreeBSD system image for embedded devices and appliances such as routers. Its build configuration can define the included packages, filesystem layout, and configuration partition, producing a repeatable image rather than an installation assembled by hand on each device. Consider the write endurance and update strategy of the target media, and maintain a recovery image before field upgrades. The [FreeBSD NanoBSD article](https://docs.freebsd.org/en/articles/nanobsd/) explains the image-building model; the [BSD Router Project](https://bsdrp.net/) shows the router-appliance use case.
