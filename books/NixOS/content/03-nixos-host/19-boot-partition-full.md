---
title: "/boot Is Full: How systemd-boot Fills the ESP, and How to Empty It"
---

# `/boot` Is Full: How systemd-boot Fills the ESP, and How to Empty It

On UEFI NixOS hosts, `/boot` is typically the **EFI System Partition (ESP)**—a FAT32 filesystem often sized between 100 MiB (on Windows dual-boot disks) and 512 MiB. Even when your root filesystem has hundreds of gigabytes free, `nixos-rebuild switch` can suddenly fail during bootloader installation with `No space left on device`. Understanding what `systemd-boot` copies onto the ESP explains both why it fills up and how to reclaim space without breaking bootability.

![What systemd-boot puts on the ESP](../../images/diagram-nixos-boot-is-full.svg)

## Why `/boot` Fills Up While `/nix/store` Has Space

Unlike `/nix/store`, the UEFI firmware can only read FAT32 filesystems and cannot follow symlinks into `/nix/store` (unless `/boot` is separated from `/efi` with a NixOS-aware driver). Therefore, NixOS's `systemd-boot-builder.py` script **copies** every retained generation's kernel and initramfs from `/nix/store` into `/boot/EFI/nixos/`:

```text
/boot/
├── EFI/
│   ├── BOOT/BOOTX64.EFI
│   ├── systemd/systemd-bootx64.efi
│   └── nixos/
│       ├── <hash>-linux-6.12.10-bzImage.efi        (~15 MiB)
│       ├── <hash>-initrd-linux-6.12.10-initrd.efi  (~50–120 MiB)
│       └── ... (one pair per unique kernel/initrd across retained generations)
└── loader/
    ├── loader.conf
    └── entries/
        ├── nixos-generation-41.conf
        └── nixos-generation-42.conf
```

Although `systemd-boot-builder.py` deduplicates identical store hashes, **every** kernel patch bump, initrd module change, microcode update, or specialisation with a distinct kernel/initrd writes a new 60–140 MiB pair to `/boot/EFI/nixos/`. Ten generations with distinct initrds easily consume over 1 GiB.

### The Partial-Switch Trap

When `nixos-rebuild switch` runs out of space while copying files to `/boot`:

1. The new generation **has already been built** in `/nix/store` and linked as the latest `/nix/var/nix/profiles/system-N-link`.
2. User-space units may already be activated in memory.
3. `systemd-boot-builder.py` aborts with `OSError: [Errno 28] No space left on device`, leaving **no boot entry** for the new generation (and sometimes leaving a truncated `.efi` file on `/boot`).

> [!CAUTION]
> Never run `rm -rf /boot/EFI/nixos/*` manually. Deleting files directly from `/boot/EFI/nixos/` can leave `/boot/loader/entries/*.conf` pointing to missing kernels, making all generations unbootable on the next reboot.

## Emptying `/boot` Safely

To reclaim space on `/boot`, delete old NixOS system generations first and then re-run the bootloader installer so it prunes unreferenced `.efi` files cleanly.

### Step 1: Check Current Usage and Retained Generations

```bash
df -h /boot
sudo nix-env --list-generations --profile /nix/var/nix/profiles/system
```

### Step 2: Delete Old System Generations

Keep the last 3–5 generations (always keeping at least the currently booted generation and one fallback) and delete the rest:

```bash
# Keep the 3 most recent generations, delete all older ones
sudo nix-env --delete-generations +3 --profile /nix/var/nix/profiles/system
```

### Step 3: Re-Run the Bootloader Installer

Deleting generations from `/nix/var/nix/profiles/system` does **not** remove files from `/boot` until the bootloader builder runs. Trigger it without rebuilding the system:

```bash
sudo /run/current-system/bin/switch-to-configuration boot
```

Verify that `/boot` usage dropped and that every remaining entry in `bootctl list` points to a valid kernel and initrd:

```bash
df -h /boot
bootctl list | grep -E "title:|linux:|initrd:"
```

If you had a failed `nixos-rebuild switch` right before cleaning `/boot`, run `sudo nixos-rebuild boot` (or `switch`) again now that space is available.

### Step 4: Garbage-Collect the Nix Store (Optional)

Deleting profile generations unlinks them from `/nix/var/nix/profiles/system`. Run garbage collection to free the underlying `/nix/store` paths as well:

```bash
sudo nix-collect-garbage
```

## Long-Term Prevention

### 1. Cap `systemd-boot.configurationLimit`

Set `boot.loader.systemd-boot.configurationLimit` so `systemd-boot-builder.py` only keeps the most recent N boot entries on the ESP, regardless of how many generations remain in `/nix/var/nix/profiles/system`:

```nix
{
  boot.loader.systemd-boot = {
    enable = true;
    # Keep at most 10 boot entries on /boot
    configurationLimit = 10;
  };
}
```

On a 512 MiB ESP, `configurationLimit = 5` to `8` provides safe headroom when initrds are large (e.g., with NVIDIA drivers, ZFS, or `systemd` Stage 1). On a cramped 100 MiB dual-boot ESP, set `configurationLimit = 2` or `3`, or move `/boot` to a dedicated Linux partition (`XBOOTLDR` at `/boot` while keeping the ESP at `/efi`).

### 2. Automate Garbage Collection (and Why It Is Off by Default)

NixOS ships with both `nix.gc.automatic = false` and `boot.loader.systemd-boot.configurationLimit = null` (unlimited) out of the box. NixOS avoids deleting historical generations or unpinned `/nix/store` paths silently unless you opt in—otherwise an unattended timer could remove an older rollback target or an unpinned build output before you notice.

The trade-off is that an unconfigured host accumulates generations indefinitely until a routine kernel update hits `No space left on device` on `/boot`. Enable scheduled garbage collection early on every new NixOS host:

```nix
{
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };
}
```

> [!NOTE]
> `nix.gc` prunes old profile generations and unreachable `/nix/store` paths, which stops future unbounded growth—but it does **not** remove existing `.efi` kernels and initrds from `/boot` until the bootloader builder runs (`nixos-rebuild switch`/`boot` or `switch-to-configuration boot`). Pairing `nix.gc` with `configurationLimit` bounds `/boot` on every switch while `nix.gc` reclaims `/nix/store`.

If you manage hosts with [`nh`](../07-ops-and-fleet/18-nh-nix-helper.md), you can replace `nix.gc` with `programs.nh.clean` instead (which supports keeping both a time window and a minimum generation count, such as `--keep-since 14d --keep 5`). Do not enable both `nix.gc.automatic` and `programs.nh.clean.enable` at the same time—NixOS emits a module warning because they compete over store locks and cleanup schedules. See [GC and store hygiene](../07-ops-and-fleet/11-gc-hygiene.md) for full details.

### 3. Trim Unnecessary Initrd Bloat

Check the size of your current initrd on `/boot/EFI/nixos/`. If it exceeds 100 MiB, audit `boot.initrd.availableKernelModules` and avoid pulling heavy user-space packages or large GPU firmware blobs into Stage 1 unless required to mount `/`.

## Failure Modes

- **`nix-collect-garbage -d` run without `switch-to-configuration boot`:** Space in `/nix/store` is freed, but `/boot` stays 100% full because `systemd-boot-builder.py` never ran. Always follow generation deletion with `switch-to-configuration boot`.
- **`configurationLimit = 1` on an unstable host:** Leaving only one entry on `/boot` means a broken kernel or initrd update leaves zero fallback entries in the boot menu. Keep `configurationLimit` at `>= 3` whenever ESP capacity permits.
- **Truncated `.efi` left behind after an aborted `switch`:** If an interrupted copy left a zero-byte or partial `.efi` file in `/boot/EFI/nixos/`, `switch-to-configuration boot` overwrites or removes it once space is freed; verify with `ls -lh /boot/EFI/nixos/` if boot fails after an `ENOSPC` error.

For bootloader setup, disk partitioning, and generation management, see [Rebuild and Generations](03-rebuild-and-generations.md), [Boot and Hardware](10-boot-and-hardware.md), and [Filesystems](11-filesystems.md).
