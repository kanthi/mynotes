---
title: Live vs. Minimal ISO Strategies
---

# Live vs. Minimal ISO Strategies

Every Linux distribution ships at least one of two distinct ISO architectures: a **Live ISO** (which boots directly into a usable desktop or rescue environment via a compressed root filesystem image) or a **Minimal / Netinstall ISO** (which boots only an installer runtime and fetches packages or container layers over the network or from a local repository tree). Choosing the wrong strategy inflates image build times, breaks air-gapped deployments, or wastes hundreds of megabytes of RAM on constrained hosts.

## Architectural Comparison

| Dimension | Live ISO (`squashfs` / `erofs` + `overlayfs`) | Minimal / Netinstall ISO | Hybrid / Offline DVD ISO |
| :--- | :--- | :--- | :--- |
| **ISO Size** | 1.5 GB – 4.5 GB | 400 MB – 950 MB | 4.5 GB – 12 GB |
| **Boot Target** | Full OS (`systemd` + DE/CLI + Installer) | Installer-only `stage2` (`anaconda.target` / `subiquity`) | Installer-only `stage2` + local RPM/DEB repo |
| **Install Speed** | Fast (block/file copy from `squashfs`/`erofs`) | Network-bound (resolves & downloads packages) | Fast (local disk read, zero WAN needed) |
| **Air-Gapped Support** | Native (fixed package set baked into image) | None (requires local mirror/registry) | Native (customizable via repo metadata) |
| **RAM Requirement** | High (especially with `rd.live.ram=1`) | Moderate (512 MB – 1.5 GB for `stage2`) | Moderate |
| **Hardware Validation** | Immediate (test Wi-Fi, GPU, NVMe before install) | Limited to kernel/initramfs drivers | Limited to kernel/initramfs drivers |

## Live ISO Architecture: Compressed Image + OverlayFS

A Live ISO mounts a read-only compressed filesystem image (traditionally `SquashFS`, and increasingly `EROFS` for faster random-read decompression in 2025–2026) and layers a writable `tmpfs` (or persistent partition) on top using `overlayfs`.

```text
Live Medium (/dev/sr0 or /dev/sdb1)
  └─▶ /LiveOS/squashfs.img (or /casper/filesystem.squashfs)
        │  [read-only lowerdir]
        ▼
  overlayfs mount at /sysroot
        ▲
        │  [writable upperdir + workdir]
  tmpfs in RAM (or persistent USB ext4 partition)
```

### SquashFS vs. EROFS Compression Trade-Offs

When building your own Live ISO (covered in [Embedding Bootloader, Kernel, and SquashFS](02-embedding-bootloader-kernel-squashfs.md)), choosing the compression algorithm directly controls boot latency and CPU load:

```bash
# High-ratio Zstd SquashFS (balanced boot speed & size for Live Desktop ISOs)
mksquashfs ./rootfs ./LiveOS/squashfs.img \
  -comp zstd -Xcompression-level 15 -b 1M -noappend

# Ultra-compact XZ SquashFS (smallest ISO size, slower decompression on older CPUs)
mksquashfs ./rootfs ./LiveOS/squashfs.img \
  -comp xz -Xbcj x86 -b 1M -noappend

# EROFS with LZ4HC (superior random-read IOPS and lower memory overhead)
mkfs.erofs -zlz4hc,9 -C 65536 ./LiveOS/erofs.img ./rootfs
```

> [!TIP]
> For live rescue ISOs or container-focused distributions that boot frequently into RAM or over slow USB 2.0 buses, `zstd` (level 12–15) or `erofs` with `lz4hc` cuts application launch latency significantly compared to `xz`, at a modest 10–15% size increase.

### Live ISO Strengths and Failure Modes

- **Strength — Pre-install Hardware Verification**: Users and technicians can verify display scaling, Wi-Fi firmware (`linux-firmware`), and NVMe RAID controllers inside the live session before committing changes to disk.
- **Strength — Predictable Image Deployment**: Installers like Calamares (`unpackfs`) or Anaconda (`liveimg`) copy the exact tested filesystem tree rather than resolving dynamic dependency graphs at install time.
- **Failure Mode — `tmpfs` Exhaustion**: Because all writes during a live session go to RAM (`upperdir`), running `dnf update` or downloading large files in a live session fills `tmpfs` (typically capped at 50% of physical RAM), causing `ENOSPC` crashes even when the target SSD is empty.
- **Failure Mode — Live Artifact Leakage**: If the image builder bakes `/etc/machine-id`, SSH host keys, or live-user autologin rules (`gdm`/`sddm` configs) into the SquashFS without a post-install cleanup hook, every installed machine inherits identical cryptographic identities.

## Minimal / Netinstall ISO Architecture

A Minimal (or Netinstall) ISO strips out all target OS packages and desktop environments. It ships only:
1. A hardware-enablement kernel (`vmlinuz`) and `initramfs`.
2. A minimal stage-2 installer runtime (`install.img` for Anaconda, `casper`/`subiquity` squashfs for Ubuntu Server).

During installation, the installer downloads packages from an upstream mirror, an internal Pulp/Artifactory repository, or an OCI container registry (`bootc` / `ostree`).

```bash
# Example: Building a minimal bootable AlmaLinux/Fedora image that pulls
# an OCI bootc container image instead of an RPM repository
cat <<'EOF' > ./bootc-minimal.ks
text
cmdline
reboot
zerombr
clearpart --all --initlabel
autopart --type=plain
ostreecontainer --url=ghcr.io/myorg/custom-rhel-bootc:2026.03 --no-signature-verification
EOF

mkksiso --ks ./bootc-minimal.ks \
  ./Fedora-Everything-netinst-x86_64-42.iso \
  ./custom-bootc-netinst.iso
```

### Minimal ISO Strengths and Failure Modes

- **Strength — Always Up-to-Date**: Every installation pulls the latest patched packages or container digest from the repository, avoiding a massive `dnf upgrade` immediately after first boot.
- **Strength — Tiny Artifact Footprint**: At ~500–800 MB, minimal ISOs fit easily on small BMC virtual media buffers (iDRAC/iLO/IPMI virtual CDs, which often throttle or timeout on 4 GB+ ISOs over WAN).
- **Failure Mode — Mirror Drift & Reproducibility**: Unless you pin repository snapshots (for example, Pulp snapshots or immutable OCI digests), two installations run a week apart may receive different kernel or library versions.
- **Failure Mode — Early Network Dependency**: If the target machine uses an out-of-tree NIC driver or requires 802.1X authentication before DHCP succeeds, a Netinstall ISO stalls before reaching the package phase.

## The 2025–2026 Convergence: `bootc` and Image-Mode ISOs

Traditional distinctions between "live image cloning" and "package-based netinstall" are converging around **OCI container-backed OS images** (`bootc` / `rpm-ostree` / `systemd-repart`). Instead of maintaining separate Kickstart/Preseed scripts and SquashFS rootfs builders, teams build a single `Containerfile`:

```dockerfile
FROM quay.io/fedora/fedora-bootc:42
RUN dnf -y install nginx chrony && dnf clean all
COPY ./nginx.conf /etc/nginx/nginx.conf
RUN systemctl enable nginx chronyd
```

From that single OCI image, tools like `bootc-image-builder` generate either:
- A **self-contained Offline Install ISO** (embedding the OCI image layers directly inside the ISO's SquashFS so air-gapped servers install atomically with zero network access).
- A **minimal Netinstall ISO** whose Kickstart points `ostreecontainer --url=...` at your internal registry.

> [!IMPORTANT]
> When designing an installation strategy for a new distribution or internal platform, use a **Minimal/Netinstall ISO** when you control local repositories/registries and need small BMC virtual-media transfers; use a **Live ISO** when hardware diagnostics, graphical onboarding, or zero-network field recovery is required.
