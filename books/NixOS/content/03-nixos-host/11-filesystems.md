---
title: Filesystems and state
---
# Filesystems and state

NixOS generates `/etc/fstab` and systemd `.mount` units directly from `fileSystems` and `swapDevices`. Every persistent mount, subvolume, swap target, and runtime directory layout is declared in Nix so disk topology stays aligned with stage-1 initrd and systemd service ordering.

## Declarative mounts and stable device identifiers

Always reference block devices by UUID, PARTUUID, PARTLABEL, or `/dev/disk/by-id/...`—never by `/dev/sda1` or `/dev/nvme0n1p2`, which can renumber across kernel updates or controller changes:

```nix
{
  fileSystems."/" = {
    device = "/dev/disk/by-uuid/3f8a9c12-4b1e-4d2a-9c7b-1e2f3a4b5c6d";
    fsType = "ext4";
    options = [ "noatime" ];
  };

  fileSystems."/boot" = {
    device = "/dev/disk/by-partlabel/ESP";
    fsType = "vfat";
    options = [ "fmask=0077" "dmask=0077" ];
  };
}
```

Setting `fmask=0077` and `dmask=0077` on `/boot` prevents `systemd-boot` warnings about world-readable random seed files on the VFAT EFI System Partition.

## Btrfs subvolumes and ZFS

Btrfs subvolumes let you separate OS state (`@nix`), logs (`@log`), and user data (`@home`) on a single partition with independent snapshot policies:

```nix
{
  fileSystems."/" = {
    device = "/dev/disk/by-partlabel/root";
    fsType = "btrfs";
    options = [ "subvol=@" "compress=zstd" "noatime" ];
  };

  fileSystems."/nix" = {
    device = "/dev/disk/by-partlabel/root";
    fsType = "btrfs";
    options = [ "subvol=@nix" "compress=zstd" "noatime" ];
    neededForBoot = true;
  };

  fileSystems."/var/log" = {
    device = "/dev/disk/by-partlabel/root";
    fsType = "btrfs";
    options = [ "subvol=@log" "compress=zstd" "noatime" ];
    neededForBoot = true;
  };

  services.btrfs.autoScrub = {
    enable = true;
    interval = "monthly";
  };
}
```

For ZFS roots or data pools, enable kernel support, set a unique 8-hex-digit `networking.hostId`, and enable periodic scrubs:

```nix
{
  boot.supportedFilesystems = [ "zfs" ];
  networking.hostId = "8425e349"; # head -c 8 /etc/machine-id
  services.zfs.autoScrub.enable = true;
}
```

> [!WARNING]
> Changing `boot.kernelPackages` when ZFS is enabled can fail if OpenZFS has not yet added support for the newest mainline kernel. Prefer `pkgs.linuxPackages` (LTS) or `boot.zfs.package` compatibility checks on ZFS hosts.

## `neededForBoot` and ephemeral root

Stage-1 initrd mounts `/` and any filesystem marked `neededForBoot = true` before pivoting to stage-2 systemd. In standard layouts, `/nix` (if on a separate partition or subvolume), `/var/log` (if journald starts early), and `/persist` (on ephemeral-root or `impermanence` hosts) must set `neededForBoot = true`:

```nix
{
  fileSystems."/" = {
    device = "none";
    fsType = "tmpfs";
    options = [ "defaults" "size=2G" "mode=755" ];
  };

  fileSystems."/persist" = {
    device = "/dev/disk/by-partlabel/persist";
    fsType = "ext4";
    neededForBoot = true;
  };
}
```

If `/nix` or `/persist` lacks `neededForBoot = true` when `/` is ephemeral `tmpfs`, stage-2 cannot find `/nix/store` or persistent host keys (`/etc/ssh/ssh_host_*`), and boot hangs or regenerates host identity on every reboot.

## Declarative partitioning with `disko`

In 2025–2026 production deployments, `disko` replaces manual `parted`/`mkfs` commands by generating both the partitioning script for initial provisioning and the `fileSystems` attribute set for NixOS from a single declaration:

```nix
{
  disko.devices.disk.main = {
    type = "disk";
    device = "/dev/nvme0n1";
    content = {
      type = "gpt";
      partitions = {
        ESP = {
          size = "1G";
          type = "EF00";
          content = {
            type = "filesystem";
            format = "vfat";
            mountpoint = "/boot";
            mountOptions = [ "umask=0077" ];
          };
        };
        root = {
          size = "100%";
          content = {
            type = "filesystem";
            format = "ext4";
            mountpoint = "/";
          };
        };
      };
    };
  };
}
```

## Swap, zram, and SSD trim

Combine compressed in-memory swap (`zramSwap`) with an optional disk swapfile or partition for memory-pressure spikes or hibernation:

```nix
{
  zramSwap = {
    enable = true;
    memoryPercent = 50;
  };

  swapDevices = [
    {
      device = "/var/lib/swapfile";
      size = 8192; # MiB
    }
  ];

  services.fstrim.enable = true;
}
```

For hibernation, `boot.resumeDevice` must point to the swap partition (or the underlying block device with `resume_offset` kernel parameter for a swapfile). Hibernation to `zram` is not possible.

## Declarative directory state with `systemd.tmpfiles.rules`

Never create mutable runtime directories with ad-hoc `system.activationScripts`. Use `systemd.tmpfiles.rules` so systemd creates, owns, and cleans up directories deterministically on boot and activation:

```nix
{
  systemd.tmpfiles.rules = [
    "d /var/lib/app-cache 0750 appuser appgroup 7d"
    "L+ /var/lib/app/current - - - - /var/lib/app/v2"
  ];
}
```

## Common failure modes

- **Btrfs swapfile failures**: On Btrfs, swapfiles require `NOCOW` (`chattr +C`) and no compression; NixOS's `swapDevices` handles this automatically when `size` is set, but pre-creating a compressed swapfile manually causes `swapon` to fail with `EINVAL`.
- **Missing `neededForBoot = true`**: Placing `/nix/store` or `/persist` on a separate mount without `neededForBoot = true` leaves stage-1 unable to pivot into stage-2.
- **Duplicate ZFS `hostId`**: Cloning a VM image without regenerating `networking.hostId` causes ZFS to refuse pool import or risk multi-host pool corruption on shared storage.
