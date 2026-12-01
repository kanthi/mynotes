---
title: Introduction
unnumbered: true
---

# Boring Linux

A progressive, end-to-end guide to understanding, operating, and programming Linux systems—from your first terminal command and VirtualBox VM to C systems programming, ELF binary internals, kernel architecture, and production performance engineering.

## Learning Order (Five Progressive Phases)

The sidebar is organized in **pedagogical learning order** so each phase builds directly on the concepts introduced before it:

| Phase | Included Parts | What You Master |
|-------|----------------|-----------------|
| **Phase 1: Foundations** | [Linux Fundamentals](content/00-linux-fundamentals/index.md) (Chapters 1–35) | History, distros, licensing, Debian 13 / CentOS Stream 10 / Ubuntu 26.04 VMs, CLI & FHS, shell mechanics, filters, regex, `vi`, Bash scripting, users, groups, permissions, ACLs, inodes & links |
| **Phase 2: Core System Administration** | Parts 01–07 (`Machine & Lab`, `Install & Provisioning`, `Boot & Recovery`, `Identity & PAM`, `Packages`, `systemd`, `Processes & cgroups v2`) | Single-host administration, UEFI/initramfs/boot recovery, NSS/PAM/sudo/SSSD, `dpkg`/`apt`, `systemd` units & sandboxing, memory accounting, cgroups v2, PSI |
| **Phase 3: Distributions, Networking & Security** | `Ubuntu 26.04 LTS`, `Networking in Linux`, `Securing Linux from Kernel to Cloud` | Production Ubuntu Server/Desktop & Canonical Academy track, L2/L3/VLAN/bridge/nftables/WireGuard networking, kernel-to-cloud security hardening & MAC (SELinux/AppArmor) |
| **Phase 4: Systems Programming & Binary Internals** | [Advanced Linux Programming](content/42-advanced-linux-programming/index.md), `ELF Technical Reference` | GCC/Make/GDB, `getopt_long`, `fork`/`exec`/signals, Pthreads, IPC (pipes, shared memory, semaphores, sockets), devices/`ioctl`, `/proc`, syscalls, inline assembly, secure C, modular web monitor, ELF linking/PLT/GOT/TLS |
| **Phase 5: Kernel Architecture, Virtualization & Performance** | `ext4 Internals`, `Virtual Memory & Paging`, `microVMs`, `Multiple Kernels`, `Linux Performance Engineering` | On-disk ext4 & JBD2, buddy/SLUB allocators & paging, VT-x/KVM/VirtIO/Firecracker, bare-metal multi-kernel & `kexec`, `perf`/eBPF flame graphs & production benchmarking |

## Choose a Route

- **Complete beginner to confident admin:** Work through **Phase 1 (Linux Fundamentals)** and **Phase 2 (Core System Administration)** in order.
- **Networking & security engineer:** Complete Phase 1–2, then focus on **Phase 3 (Networking in Linux & Securing Linux)**.
- **Systems / C programmer:** After Phase 1–2, jump directly into **Phase 4 (Advanced Linux Programming & ELF)** and then **Phase 5 (ext4, Virtual Memory, microVMs, Performance)**.

Worked examples target **Ubuntu 26.04 LTS**, **Debian 13 (Trixie)**, and **CentOS Stream 10**, distinguishing general Linux/POSIX mechanisms from distribution-specific defaults.
