---
title: 'Immutable & Atomic Distributions: OSTree, bootc, and systemd-sysupdate'
---

# Immutable & Atomic Distributions: OSTree, bootc, and systemd-sysupdate

Traditional package managers (`apt`, `dnf`, `pacman`) mutate `/usr` in place: a power loss mid-upgrade or a broken post-install script can leave `libc.so.6` half-replaced and the system unbootable. **Immutable and atomic distributions** eliminate in-place mutation by separating the read-only OS image from mutable machine state (`/etc` and `/var`), staging complete OS releases alongside the running system, and switching between them atomically at reboot.

![Immutable Linux update pipelines comparing OSTree and bootc OCI image deployment with systemd-sysupdate A/B partitions protected by dm-verity and signed Unified Kernel Images](../../images/diagram-immutable-ostree-ab.svg)

## Two Dominant Immutable Architectures

| Dimension | Object-Tree Model (`ostree` / `bootc`) | Block A/B Image Model (`systemd-sysupdate` + `dm-verity`) |
| :--- | :--- | :--- |
| **Update Unit** | Content-addressed filesystem objects or OCI container layers | Raw partition images (`usr`/`root` slots + UKI on ESP) |
| **Storage Efficiency** | High — hardlinks deduplicate identical files across deployments | Fixed dual-slot overhead (two root partitions) |
| **Integrity Enforcement** | Read-only bind mount on `/usr` + optional `fs-verity` / composefs | Cryptographic kernel block-level Merkle tree (`dm-verity`) |
| **Customization** | Derive a new OCI image with `Containerfile` or layer `systemd-sysext` | Bake immutable image variants or attach signed `systemd-sysext` |
| **Examples** | Fedora Silverblue/CoreOS, Endless OS, RHEL Image Mode (`bootc`) | SteamOS, ChromeOS, ParticleOS / systemd Image-Based Linux |

## OSTree: "Git for Operating System Binaries"

**OSTree** stores complete Linux root filesystem trees inside a content-addressed object repository at `/ostree/repo`, keyed by SHA256 hashes of file contents and metadata:

- **Hardlink Checkouts:** Deploying a commit checks out files into `/ostree/deploy/<osname>/deploy/<commit>.0/` using hardlinks into `/ostree/repo/objects/`, so keeping two or three bootable OS versions consumes space only for changed files.
- **Read-Only `/usr`, Writable `/var`, 3-Way `/etc`:** At boot, `ostree-prepare-root` mounts `/usr` read-only, leaves `/var` persistent and writable across upgrades, and performs a **3-way merge** on `/etc` (comparing *previous default* vs. *admin-edited `/etc`* vs. *new release default*).
- **Boot Loader Specification (BLS):** Each deployment writes a separate entry in `/boot/loader/entries/` pointing to its own kernel, initramfs, and `ostree=/ostree/boot.1/...` kernel argument.

## `bootc`: Bootable OCI Container Images

Modern OSTree-based distributions increasingly deliver OS updates as standard **OCI container images** via **`bootc`** (Bootable Containers), unifying server/desktop OS engineering with container CI/CD pipelines:

```dockerfile
# Containerfile — Build a custom bootable BYOL image on top of a bootc base
FROM quay.io/fedora/fedora-bootc:41

# Install packages directly into the immutable OS image layer
RUN dnf -y install \
        nginx \
        wireguard-tools \
        jq \
    && dnf clean all

# Configure services declaratively inside the image
COPY etc/nginx/byol.conf /etc/nginx/conf.d/byol.conf
RUN systemctl enable nginx.service

# Validate that the image satisfies bootc kernel/initramfs/ostree invariants
RUN bootc container lint
```

Once pushed to an OCI registry (`ghcr.io/org/byol-edge:1.2`), target nodes switch or upgrade with a single transactional command:

```bash
# Switch a running bootc host to a new signed OCI image tag
sudo bootc switch ghcr.io/org/byol-edge:1.2

# Stage an update in the background without rebooting yet
sudo bootc upgrade

# Inspect staged vs. booted deployments or revert to the previous slot
sudo bootc status
sudo bootc rollback
```

> [!IMPORTANT]
> Inside a `bootc` container build, `/var` is treated as *initial state templates only* (populated via `systemd-tmpfiles` at boot). Never store runtime application data in `/var` during `Containerfile` builds expecting an upgrade to overwrite existing `/var` data on live hosts.

## `systemd-sysupdate`, `dm-verity`, and Unified Kernel Images

For embedded appliances and zero-trust servers where even individual files on disk must be cryptographically verified on every read, **`systemd-sysupdate`** pairs **A/B root partitions** with **`dm-verity`** and signed **Unified Kernel Images (UKIs)** (introduced in [Chapter 9.3](../09-security-foundations/03-secure-boot-and-chain-of-trust.md)).

### How A/B + `dm-verity` Works

1. **Discoverable GPT Partition Layout:** The disk contains an EFI System Partition (ESP), two alternating root or `/usr` partitions (`RootA`, `RootB`), two matching `dm-verity` hash partitions (`RootVerityA`, `RootVerityB`), and one persistent encrypted `/var` partition.
2. **Transfer Policy (`/usr/lib/sysupdate.d/`):** Declarative drop-ins tell `systemd-sysupdate` how to stream compressed raw partition images and signed UKIs from an HTTPS server directly into the **inactive** slot:

```ini
# /usr/lib/sysupdate.d/50-root.transfer
[Transfer]
ProtectVersion=%A

[Source]
Type=url-file
Path=https://updates.byol.local/releases/
MatchPattern=byol_@v.root-x86_64.raw.xz

[Target]
Type=partition
Path=auto
MatchPattern=byol_@v
MatchPartitionType=root-x86-64
ReadOnly=1
```

3. **Kernel-Enforced Verification:** When `systemd-boot` boots the newly installed UKI (say `byol_2.0.0+3-0.efi`, using boot counting `+3-0`), the initramfs embeds the expected `roothash=<sha256>` in the kernel command line. The `dm-verity` kernel target checks every 4 KiB block read against the Merkle tree—any offline disk tampering immediately returns `-EIO` rather than executing modified binaries.
4. **Automatic Fallback:** If the new slot crashes before `systemd-bless-boot.service` marks the boot successful, `systemd-boot` decrements the boot counter and automatically falls back to Slot A on the next reset.

## Hands-On Lab: Build a Local OSTree Repo and a `dm-verity` Verified Root Image

You can test both immutable mechanisms on any Linux workstation without dedicated hardware using a local directory and a loopback SquashFS/ext4 image.

### Part A: Commit, Diff, and Roll Back an OSTree Repository

```bash
#!/usr/bin/env bash
set -euo pipefail

LAB=/tmp/byol-ostree-lab
rm -rf "$LAB"
mkdir -p "$LAB"/{repo,tree/usr/bin,tree/usr/lib,tree/etc}

# 1. Initialize a bare archive OSTree repository
ostree --repo="$LAB/repo" init --mode=archive

# 2. Populate v1.0 of a minimal /usr + /etc tree and commit it
printf '#!/bin/sh\necho "BYOL v1.0"\n' > "$LAB/tree/usr/bin/byol-ver"
chmod +x "$LAB/tree/usr/bin/byol-ver"
echo "NAME=BYOL" > "$LAB/tree/etc/os-release"

ostree --repo="$LAB/repo" commit -b byol/x86_64/stable -s "Release 1.0" "$LAB/tree"

# 3. Modify the binary for v1.1 and commit again
printf '#!/bin/sh\necho "BYOL v1.1"\n' > "$LAB/tree/usr/bin/byol-ver"
ostree --repo="$LAB/repo" commit -b byol/x86_64/stable -s "Release 1.1" "$LAB/tree"

# 4. Inspect commit history and binary file delta between v1.0 and v1.1
ostree --repo="$LAB/repo" log byol/x86_64/stable
ostree --repo="$LAB/repo" diff byol/x86_64/stable^ byol/x86_64/stable
```

### Part B: Format and Verify a `dm-verity` Block Image

```bash
# Create a 16 MB ext4 rootfs image and attach a cryptographic dm-verity hash tree
dd if=/dev/zero of="$LAB/rootfs.img" bs=1M count=16 status=none
mkfs.ext4 -q -d "$LAB/tree" "$LAB/rootfs.img"

# Generate the Merkle tree in rootfs.verity and print the trusted Root Hash
veritysetup format "$LAB/rootfs.img" "$LAB/rootfs.verity" | tee "$LAB/verity.txt"
ROOT_HASH=$(awk '/Root hash:/ {print $3}' "$LAB/verity.txt")
echo "Trusted Root Hash: $ROOT_HASH"

# Verify integrity (exits 0 while untampered)
veritysetup verify "$LAB/rootfs.img" "$LAB/rootfs.verity" "$ROOT_HASH"

# Simulate a 1-byte disk corruption and confirm veritysetup catches it
printf '\xFF' | dd of="$LAB/rootfs.img" bs=1 seek=4096 conv=notrunc status=none
veritysetup verify "$LAB/rootfs.img" "$LAB/rootfs.verity" "$ROOT_HASH" \
    && echo "UNEXPECTED PASS" || echo "Tampering detected cleanly (exit $?)"
```

> [!TIP]
> On a system with `CAP_SYS_ADMIN` (for example inside a test VM), run `sudo veritysetup open "$LAB/rootfs.img" byol-ro "$LAB/rootfs.verity" "$ROOT_HASH"` and mount `/dev/mapper/byol-ro` read-only to observe the kernel enforcing `dm-verity` directly at read time.
