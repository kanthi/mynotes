---
title: Who Should Build a Distribution?
---

# Who Should Build a Distribution?

Every custom Linux distribution trades engineering velocity for architectural control. Upstream distributions such as Debian, Fedora, Arch Linux, and Alpine already employ thousands of maintainers to track CVE advisories, coordinate compiler transitions, and test hardware regressions. Building your own distribution is justified only when the requirements of your workload conflict with what an upstream distribution—or a derived container/image—can safely provide.

## Valid Engineering Reasons to Build a Distribution

### Minimal Attack Surface and Confidential Compute Appliances

General-purpose distributions ship with a shell, package manager, dynamic linker caches, and hundreds of kernel modules enabled by default. In high-assurance appliances, edge routers, and confidential-compute VMs (AMD SEV-SNP, Intel TDX), every unnecessary binary increases the measured boot surface (`PCR` measurements) and CVE exposure. Building a bespoke rootfs lets you strip out `bash`, `apt`/`dnf`, `perl`, and unused filesystems, leaving only a statically linked or `musl`-linked workload, a minimal PID 1, and a signed Unified Kernel Image (UKI) backed by `dm-verity`.

### Custom Silicon and Kernel Enablement

When bringing up non-standard ARM64 SoCs, RISC-V boards, or specialized PCIe accelerators, upstream distribution kernels often lack vendor Device Tree Blobs (`.dtb`), out-of-tree patches, or required `Kconfig` options (such as specific DMA engines or real-time `PREEMPT_RT` settings). Controlling the kernel, bootloader, and userspace toolchain together ensures the kernel ABI, `linux-firmware` blobs, and userspace daemons stay synchronized.

### Deterministic Fleet and Immutable OS Semantics

Traditional package managers mutate `/usr` and `/etc` in place, creating configuration drift across thousands of nodes. Engineering teams build custom image-based distributions (using `ostree`, `bootc`, A/B squashfs partitions, or declarative NixOS profiles) so every node runs an identical, cryptographically verifiable OS image with atomic rollbacks.

### Deep Systems Engineering Mastery

Building a distribution from source forces direct confrontation with every layer of the Linux stack: ELF dynamic linking, `initramfs` pivot_root mechanics, `udev` device coldplugging, `systemd` or `s6` supervision, and package dependency graphs. That knowledge transfers directly to debugging production kernel panics, container runtime failures, and toolchain regressions.

## When Not to Build One (And What to Use Instead)

Before committing to maintaining a custom distribution, evaluate whether a lighter abstraction solves the problem:

| Requirement | Recommended Approach | Why a Full Custom Distro Is Overkill |
| :--- | :--- | :--- |
| Standard cloud/server fleet with custom apps | Upstream LTS (Debian, RHEL, Ubuntu) + cloud-init / Ansible | You need predictable security patching, not a custom libc |
| Microservices & isolated application runtimes | OCI containers (`FROM scratch` or distroless) | The host kernel and hardware drivers remain upstream's problem |
| Hardened, immutable Linux appliance using standard packages | `mkosi` or `bootc` derived from Fedora/Debian/Arch | You get atomic A/B updates and `dm-verity` without compiling GCC |
| Embedded IoT / single-purpose firmware (< 64 MB) | Buildroot or Yocto Project | Mature cross-compilation recipes already handle BSPs and licensing |
| Full ABI, toolchain, and lifecycle ownership | Custom distribution (LFS-style, custom repo, or NixOS fork) | Justified when you must own every binary and update channel |

> [!NOTE]
> In 2025–2026, `bootc` (bootable OCI containers) and `mkosi` cover roughly 80% of use cases that previously required a custom Yocto or LFS build. Reserve full source-up distribution builds for cases where you need custom toolchain flags, a non-standard C library, custom kernel/hardware enablement, or complete independence from upstream package repositories.

## Quantitative Maintenance Footprint

The cost of a distribution is rarely the initial build; it is the ongoing maintenance of shared libraries and security updates. Consider how quickly the dependency graph—and therefore your CVE surface—grows when moving from a minimal appliance to a general-purpose system.

You can measure the shared-library fan-out of any existing rootfs or staging directory with a quick Python audit script:

```python
#!/usr/bin/env python3
"""Audit ELF binaries and unique shared-library dependencies in a rootfs."""
import os
import subprocess
import sys
from collections import Counter

rootfs = sys.argv[1] if len(sys.argv) > 1 else "/"
needed_libs: Counter[str] = Counter()
elf_count = 0

for dirpath, _, filenames in os.walk(rootfs):
    # Skip virtual filesystems when inspecting a live root
    if dirpath.startswith(("/proc", "/sys", "/dev", "/run")):
        continue
    for name in filenames:
        full = os.path.join(dirpath, name)
        if os.path.islink(full) or not os.path.isfile(full):
            continue
        try:
            with open(full, "rb") as f:
                if f.read(4) != b"\x7fELF":
                    continue
        except OSError:
            continue

        elf_count += 1
        res = subprocess.run(
            ["readelf", "-d", full],
            capture_output=True,
            text=True,
            check=False,
        )
        for line in res.stdout.splitlines():
            if "(NEEDED)" in line and "[" in line:
                lib = line.split("[", 1)[1].rstrip("]")
                needed_libs[lib] += 1

print(f"ELF files scanned: {elf_count}")
print(f"Unique NEEDED shared libraries: {len(needed_libs)}")
for lib, count in needed_libs.most_common(10):
    print(f"  {count:4d}x  {lib}")
```

Every unique shared library printed by this script represents an upstream project whose security advisories you must monitor, whose soname bumps require rebuilding all dependent binaries, and whose license terms (GPL, LGPL, MIT, Apache-2.0) you must track for compliance.

## Common Organizational Failure Modes

- **Day-2 Abandonment:** A team spends three weeks crafting a bootable ISO, ships it to hardware, and has no automated pipeline to rebuild `openssl`, `glibc`, or the kernel when a critical CVE lands two months later.
- **Unpinned Upstream Sources:** Fetching `main` branches or unverified URLs without SHA-256 pinning causes builds to break silently when an upstream project moves a tag or changes a build flag.
- **Undocumented Local Patches:** Hotfixing a C header directly in a build container without committing a clean quilt/git patch makes the build impossible to reproduce when the build host is replaced.

To understand the technical components you will own if you proceed, read [What Makes a Distribution a Distribution](../01-anatomy-of-a-linux-system/01-what-makes-a-distribution.md). For modern immutable alternatives and security patch workflows, see [Immutable and Atomic Systems: OSTree and bootc](../15-modern-immutable-and-multiarch/01-immutable-atomic-ostree-bootc.md) and [Backporting Security Patches](../12-maintenance-and-release-engineering/06-backporting-security-patches.md).
