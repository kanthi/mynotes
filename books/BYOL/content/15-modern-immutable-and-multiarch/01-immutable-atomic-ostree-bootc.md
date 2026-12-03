---
title: 'Immutable & Atomic Distributions: OSTree, bootc, and systemd-sysupdate'
---

# Immutable & Atomic Distributions: OSTree, bootc, and systemd-sysupdate

Mutable package managers (`apt`, `dnf`, `pacman`) mutate `/usr` and `/etc` in place file by file. A power loss mid-transaction, a partial mirror sync, or an incompatible shared library replacement leaves the operating system in a half-upgraded state where neither the old nor the new userland can boot cleanly. Immutable and atomic distributions eliminate this failure class: the root filesystem is deployed as an indivisible, read-only artifact, updates stage into an inactive slot while the system stays online, and switching versions is an atomic pointer or partition flip at reboot.

![Immutable Linux update pipelines comparing OSTree and bootc OCI image deployment with systemd-sysupdate A/B partitions protected by dm-verity and signed Unified Kernel Images](../../images/diagram-immutable-ostree-ab.svg)

## Three Architectural Models for Atomic Updates

Modern Linux distributions converge on three primary mechanisms for atomic OS delivery, each trading off update granularity, cryptographic root-of-trust, and tooling compatibility:

| Mechanism | Unit of Atomicity | Storage & Filesystem | `/etc` Handling | Integrity Model |
| :--- | :--- | :--- | :--- | :--- |
| **OSTree** | Content-addressed filesystem tree | Single partition (`/ostree/repo`), hardlinks or `composefs` | 3-way merge from `/usr/etc` | GPG/Ed25519 commit signatures + `fs-verity` (`composefs`) |
| **bootc** | OCI container image layers | `ostree-rs-ext` + `composefs` on single partition | 3-way merge / container layer diff | Sigstore/cosign OCI signatures + `fs-verity` |
| **systemd-sysupdate** | Raw partition / UKI / DDI images | A/B GPT partitions (`systemd-repart`) | Stateless `/etc` (`tmpfiles.d`, `sysusers.d`) | `dm-verity` Merkle tree + Secure Boot UKI + TPM2 PCRs |

## OSTree: Git for Operating System Trees

OSTree stores complete filesystem trees in a content-addressed object repository at `/ostree/repo`, using SHA-256 digests of file contents and metadata. Every OS version is an immutable commit.

### Deployment Layout and 3-Way `/etc` Merge

When OSTree deploys a commit, it creates a checkout under `/ostree/deploy/<osname>/deploy/<checksum>.<serial>/` and generates a Boot Loader Specification (BLS) entry in `/boot/loader/entries/` pointing the kernel `ostree=` parameter to that exact deployment.

To keep `/usr` immutable without losing local configuration:
- `/usr` is mounted read-only (or backed by `composefs`, which mounts an immutable `erofs` metadata image backed by `overlayfs` pointing to `/ostree/repo/objects` with `fs-verity` verification).
- `/var` is bind-mounted from a single persistent directory shared across deployments, preserving databases, logs, and container storage.
- `/etc` is mutable per deployment. On upgrade, OSTree performs a **3-way merge** between the previous default `/usr/etc`, the previous live `/etc`, and the new `/usr/etc`, preserving local edits while adopting upstream defaults.

```bash
# Inspect staged and active OSTree deployments
ostree admin status

# Pin the current working deployment so garbage collection never prunes it
ostree admin pin 0

# Stage an upgrade from a remote repository without rebooting
ostree admin upgrade --os=custom-linux
```

## `bootc`: Bootable OCI Containers

While OSTree requires specialized build pipelines (`rpm-ostree`, `ostree commit`), `bootc` standardizes the build input as a standard OCI container image. The same `Containerfile` workflow, registry mirroring, and vulnerability scanning used for application workloads now produces bootable bare-metal and cloud hosts.

A `bootc` image places a standard Linux kernel, `initramfs`, and `systemd` userland inside a container image, tagged with `containers.bootc="1"`. At runtime, `bootc` pulls OCI layers from a registry, unpacks them into the underlying OSTree/composefs store, updates the bootloader, and stages the next boot.

```dockerfile
FROM quay.io/fedora/fedora-bootc:41

# Install system packages into the immutable image at build time
RUN dnf -y install \
    wireguard-tools \
    nftables \
    prometheus-node-exporter \
    && dnf clean all

# Configure services declaratively inside the image
COPY etc/nftables/main.nft /etc/nftables/main.nft
RUN systemctl enable nftables.service prometheus-node-exporter.service

# Validate that /var and /etc comply with bootc immutability rules
RUN bootc container lint
```

Build, push, and deploy the image to a target host:

```bash
# Build and push the OCI bootable image
podman build -t ghcr.io/org/edge-os:2026.04 .
podman push ghcr.io/org/edge-os:2026.04

# On an existing bootc host, switch to or upgrade the image atomically
sudo bootc switch ghcr.io/org/edge-os:2026.04
sudo bootc upgrade --apply
```

> [!IMPORTANT]
> Always run `bootc container lint` at the end of a `Containerfile`. Writing runtime state into `/var` during `RUN` steps (for example, initializing a database or creating files in `/var/lib/`) breaks atomic updates because `/var` on a live host is persistent and never overwritten by new image layers. Move runtime directory creation to `systemd-tmpfiles` (`/usr/lib/tmpfiles.d/*.conf`) and user creation to `systemd-sysusers` (`/usr/lib/sysusers.d/*.conf`).

## `systemd-sysupdate`: A/B Partitions, `dm-verity`, and UKIs

For appliances, embedded systems, and confidential-computing VMs that require strict cryptographic attestation from firmware to userspace, OSTree's mutable `/etc` and file-level object store leave too much surface area. `systemd-sysupdate` implements pure **A/B image-based updates** built on three primitives:

1. **Discoverable Partitions Specification (DPS)**: `systemd-repart` provisions fixed A/B root slots (`root-x86-64`) alongside matching `dm-verity` hash-tree partitions (`root-x86-64-verity`) and PKCS#7 signature partitions (`root-x86-64-verity-sig`) using standardized GPT type UUIDs.
2. **Unified Kernel Images (UKIs)**: The kernel, `initramfs`, kernel command line, and OS release metadata are bundled into a single PE binary signed for UEFI Secure Boot, placed in `/EFI/Linux/` on the ESP.
3. **Boot Counting (`systemd-bless-boot`)**: Each UKI filename carries a try counter suffix, such as `myos_2026.04+3-0.efi`. `systemd-boot` decrements the counter on each boot attempt (`+2-1`, `+1-2`). Only after userspace reaches `boot-complete.target` does `systemd-bless-boot.service` rename the file to `myos_2026.04.efi`. If the new slot panics or hangs before reaching `boot-complete.target` three times, `systemd-boot` automatically falls back to the previous known-good slot.

### Configuring `systemd-sysupdate`

Transfer definitions in `/usr/lib/sysupdate.d/` map remote versioned artifacts to local partitions or ESP files:

```ini
# /usr/lib/sysupdate.d/10-uki.conf
[Transfer]
ProtectVersion=%A

[Source]
Type=url-file
Path=https://updates.example.net/images/
MatchPattern=myos_@v.efi

[Target]
Type=regular-file
Path=/EFI/Linux
PathRelativeTo=boot
MatchPattern=myos_@v+@l-@d.efi \
             myos_@v.efi
Mode=0644
TriesLeft=3
TriesDone=0
InstancesMax=2
```

```ini
# /usr/lib/sysupdate.d/20-root-x86_64.conf
[Transfer]
ProtectVersion=%A

[Source]
Type=url-file
Path=https://updates.example.net/images/
MatchPattern=myos_@v.root-x86-64.raw.xz

[Target]
Type=partition
Path=auto
MatchPattern=myos_@v
InstancesMax=2
ReadOnly=1
```

Trigger an atomic A/B update check and apply:

```bash
# Verify manifest signatures (SHA256SUMS + SHA256SUMS.gpg) and stage slot B
sudo /usr/lib/systemd/systemd-sysupdate list
sudo /usr/lib/systemd/systemd-sysupdate update
```

## Failure-Mode Analysis

- **`/etc` 3-Way Merge Conflicts in OSTree/`bootc`**: If an operator modifies `/etc/sshd_config` locally and an upstream image changes the exact same lines, the 3-way merge can silently keep the stale local file or drop a new security directive. Treat `/etc` as read-only in production by shipping drop-in files under `/usr/lib/` (such as `/usr/lib/systemd/system.conf.d/` or `/usr/lib/sysctl.d/`) rather than editing `/etc`.
- **`/var` State Schema Drift Across Rollbacks**: Rolling back an OS image from `v2` to `v1` does not roll back persistent databases in `/var/lib/`. If `v2` migrated an SQLite or PostgreSQL schema on first boot, `v1` may crash on rollback. Gate stateful migrations behind explicit backup hooks or store application data in separate versioned volumes.
- **`dm-verity` Root Hash Mismatch**: Modifying even a single bit on a `dm-verity`-protected root partition causes the kernel device-mapper to return `EIO` and trigger a panic or emergency halt. Ensure no daemon writes to `/` or `/usr` directly; redirect all ephemeral writes to `tmpfs` or `/var` via `systemd-tmpfiles`.
- **Boot Counting Stuck in Fallback Loop**: If a broken health check prevents `boot-complete.target` from completing, `systemd-bless-boot` never marks the new UKI as good, and after `TriesLeft` reaches `0`, the host reverts to the old slot on the next reboot. Always verify `systemctl status systemd-bless-boot.service` and `bootctl list` in staging before deploying to production fleets.

## Related Chapters

- [BIOS, UEFI, and the EFI System Partition](../04-boot-process-and-bootloaders/02-bios-uefi-and-esp.md)
- [GRUB, systemd-boot, and Bootloaders](../04-boot-process-and-bootloaders/03-grub-systemd-boot-and-bootloaders.md)
- [Distribution SBOMs, SLSA Provenance, and Signing Key Lifecycle](03-distro-sboms-and-slsa-provenance.md)
