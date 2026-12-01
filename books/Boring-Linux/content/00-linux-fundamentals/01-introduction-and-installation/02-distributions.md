---
title: 'Chapter 2: Distributions'
---

# Chapter 2: Distributions

The Linux kernel by itself is not a usable computer. A **Linux distribution ("distro")** bundles the Linux kernel, GNU/userland tools, an init system (`systemd`), a package manager, security defaults, and curated software repositories into an installable operating system.

## Major Distribution Families

| Family | Flagship Distros | Package Format / Manager | Release Model | Typical Role |
|--------|------------------|--------------------------|---------------|--------------|
| **Debian** | **Debian 13 (Trixie)**, **Ubuntu 26.04 LTS**, Linux Mint | `.deb` / `dpkg` + `apt` | Fixed stable releases (2-year Debian; 5-year Ubuntu LTS) | General servers, cloud VMs, developer desktops |
| **Red Hat (RPM)** | **RHEL 10**, **CentOS Stream 10**, Fedora, Rocky/AlmaLinux | `.rpm` / `rpm` + `dnf` | Enterprise long-term support (10 years RHEL) or rapid upstream (Fedora) | Enterprise datacenters, regulated workloads, SELinux-enforced hosts |
| **SUSE** | SLES, openSUSE Leap / Tumbleweed | `.rpm` / `zypper` | Enterprise LTS or rolling (Tumbleweed) | Enterprise SAP/European infrastructure |
| **Arch** | Arch Linux, EndeavourOS | `.pkg.tar.zst` / `pacman` | Continuous rolling release | Power-user desktops, minimal custom builds |
| **Immutable / Declarative** | **NixOS**, Fedora Silverblue, Talos Linux | Nix store / `ostree` / image | Atomic declarative rollbacks | Reproducible fleets, appliances, Kubernetes nodes |

## Inspecting Your Current Distribution

On any modern Linux host, `/etc/os-release` is the standard machine-readable identity file:

```bash
cat /etc/os-release
uname -a
```

## Choosing a Distribution

- **Learning & everyday servers:** **Debian 13** or **Ubuntu 26.04 LTS** offer massive package repositories, predictable LTS lifetimes, and ubiquitous cloud documentation.
- **Enterprise / RHCSA preparation:** **CentOS Stream 10** (or Rocky/AlmaLinux) gives direct experience with `dnf`, `firewalld`, `NetworkManager`, and enforcing **SELinux**.
