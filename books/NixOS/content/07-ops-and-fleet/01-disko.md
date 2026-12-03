---
title: Disko
---

# Disko

Traditional NixOS installation splits storage definition across two worlds: imperative partitioning (`parted`, `cryptsetup`, `mkfs.btrfs`) run once by hand, and a generated `hardware-configuration.nix` containing UUIDs that `nixos-generate-config` discovered after the fact. If a disk fails or you provision ten identical nodes, that imperative sequence is undocumented and unverified.

**Disko** eliminates the split. You declare block devices, GPT partitions, LUKS2 containers, LVM/RAID arrays, Btrfs subvolumes, and ZFS pools once in Nix. Disko compiles that declaration into two outputs:

1. Standard NixOS `fileSystems` and `swapDevices` options evaluated at build time.
2. Idempotent shell scripts (`disko-format`, `disko-mount`, and `disko-destroy`) that partition, encrypt, format, and mount the target disks identically every time.

![Disko declarative storage pipeline from NixOS disk configuration to GPT partitions, LUKS2 encryption, Btrfs or ZFS pools, and generated fileSystems](../../images/nix-disko-layout.svg)

## Flake integration

Add `disko` to your `flake.nix` inputs and follow your `nixpkgs` input so evaluation does not fetch a second package set:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, disko, ... }: {
    nixosConfigurations.edge-01 = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        disko.nixosModules.disko
        ./hosts/edge-01/disko.nix
        ./hosts/edge-01/configuration.nix
      ];
    };
  };
}
```

> [!IMPORTANT]
> Never import an old `nixos-generate-config` `fileSystems` block alongside `disko.nixosModules.disko`. Disko generates `fileSystems` and `swapDevices` directly from `disko.devices`; duplicate mount points cause module evaluation conflicts.

## Production layout: GPT + ESP + LUKS2 + Btrfs

For single-disk servers and workstations, Btrfs on top of LUKS2 gives transparent `zstd` compression, subvolume isolation between `/` and `/nix`, and snapshot capability without LVM overhead.

```nix
# hosts/edge-01/disko.nix
{
  disko.devices = {
    disk.main = {
      type = "disk";
      # Always prefer /dev/disk/by-id/... over /dev/nvme0n1 or /dev/sda
      device = "/dev/disk/by-id/nvme-Samsung_SSD_990_PRO_1TB_S6Z1NJ0W000001";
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
          luks = {
            size = "100%";
            content = {
              type = "luks";
              name = "cryptroot";
              # Interactive passphrase during bootstrap; switch to TPM2 post-install
              settings = {
                allowDiscards = true;
                bypassWorkqueues = true;
              };
              content = {
                type = "btrfs";
                extraArgs = [ "-f" ];
                subvolumes = {
                  "@" = {
                    mountpoint = "/";
                    mountOptions = [ "compress=zstd" "noatime" ];
                  };
                  "@nix" = {
                    mountpoint = "/nix";
                    mountOptions = [ "compress=zstd" "noatime" ];
                  };
                  "@persist" = {
                    mountpoint = "/persist";
                    mountOptions = [ "compress=zstd" "noatime" ];
                  };
                  "@log" = {
                    mountpoint = "/var/log";
                    mountOptions = [ "compress=zstd" "noatime" ];
                  };
                };
              };
            };
          };
        };
      };
    };
  };
}
```

Several details in this layout prevent common production failures:

- **`/boot` size (`1G`):** Modern kernels, initrds, and multiple NixOS boot generations (plus Lanzaboote/Secure Boot `.efi` binaries) quickly exhaust `256M` or `512M` ESPs. Allocate at least `1G`.
- **`umask=0077` on `/boot`:** Prevents unprivileged local users from reading random seed files or kernel images inside the FAT32 ESP, eliminating `systemd-boot` permission warnings.
- **`allowDiscards = true` and `bypassWorkqueues = true`:** Enables TRIM passthrough on NVMe/SSD drives and avoids kernel `dm-crypt` workqueue bottlenecks on high-IOPS NVMe devices.
- **`noatime` on `@nix`:** `/nix/store` contains hundreds of thousands of immutable files; disabling access-time writes eliminates unnecessary SSD wear.

## Production layout: Mirrored ZFS with native encryption

For storage servers or hypervisors requiring checksummed blocks, ARC caching, and dataset-level quotas, Disko configures `zpool` mirrors and encrypted datasets declaratively:

```nix
{
  disko.devices = {
    disk = {
      nvme0 = {
        type = "disk";
        device = "/dev/disk/by-id/nvme-Micron_7450_MTFDKBA960TFR_01";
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
            zfs = {
              size = "100%";
              content = {
                type = "zfs";
                pool = "zroot";
              };
            };
          };
        };
      };
      nvme1 = {
        type = "disk";
        device = "/dev/disk/by-id/nvme-Micron_7450_MTFDKBA960TFR_02";
        content = {
          type = "gpt";
          partitions = {
            # Secondary ESP kept in sync or reserved for redundancy
            ESP = {
              size = "1G";
              type = "EF00";
            };
            zfs = {
              size = "100%";
              content = {
                type = "zfs";
                pool = "zroot";
              };
            };
          };
        };
      };
    };

    zpool.zroot = {
      type = "zpool";
      mode = "mirror";
      options = {
        ashift = "12";
        autotrim = "on";
      };
      rootFsOptions = {
        compression = "zstd";
        acltype = "posixacl";
        xattr = "sa";
        dnodesize = "auto";
        normalization = "formD";
        mountpoint = "none";
        encryption = "aes-256-gcm";
        keyformat = "passphrase";
        keylocation = "prompt";
      };
      datasets = {
        "local/root" = {
          type = "zfs_fs";
          mountpoint = "/";
          options."com.sun:auto-snapshot" = "false";
        };
        "local/nix" = {
          type = "zfs_fs";
          mountpoint = "/nix";
          options = {
            atime = "off";
            "com.sun:auto-snapshot" = "false";
          };
        };
        "safe/persist" = {
          type = "zfs_fs";
          mountpoint = "/persist";
          options."com.sun:auto-snapshot" = "true";
        };
      };
    };
  };
}
```

> [!WARNING]
> ZFS requires a unique 32-bit `networking.hostId` (8 hex characters, e.g. `head -c4 /dev/urandom | od -A none -t x4`) in your NixOS configuration. Without it, ZFS refuses to import `zroot` automatically during boot, dropping you to an emergency shell.

## Running Disko locally and remotely

From a NixOS live ISO, run Disko directly against your flake without cloning the repository onto the target machine if it is reachable over HTTPS, or from a local checkout:

```bash
# Preview the generated partition/format/mount script without touching disks
nix run github:nix-community/disko/latest -- \
  --mode destroy,format,mount \
  --flake .#edge-01 \
  --dry-run

# Wipe, format, and mount under /mnt
sudo nix run github:nix-community/disko/latest -- \
  --mode destroy,format,mount \
  --flake .#edge-01

# Install NixOS onto the mounted tree
sudo nixos-install --flake .#edge-01 --no-root-passwd
```

For unattended remote provisioning, [nixos-anywhere](04b-nixos-anywhere-comin-and-deploy-landscape.md) automates booting into a `kexec` NixOS ramdisk, running `disko` in `destroy,format,mount` mode, copying the system closure, and rebooting into the finished host in one command.

## Re-mounting an existing system for recovery

When booting a rescue ISO to repair an already-provisioned host, **never** pass `destroy,format,mount`. Use `--mode mount` so Disko opens LUKS containers, imports pools, and mounts subvolumes under `/mnt` without formatting:

```bash
sudo nix run github:nix-community/disko/latest -- \
  --mode mount \
  --flake .#edge-01
```

## Failure modes and guardrails

| Failure Mode | Root Cause | Prevention |
| :--- | :--- | :--- |
| Wrong disk wiped on multi-drive server | Kernel reordered `/dev/nvme0n1` and `/dev/nvme1n1` across boots | Always specify `/dev/disk/by-id/...` (or `/dev/disk/by-path/...` for identical virtual disks). |
| LUKS keyfile leaked to world-readable `/nix/store` | Putting a static `keyFile` inside a Nix path literal (`./keyfile`) | Pass `passwordFile = "/tmp/secret.key"` out-of-band during bootstrap, or enroll TPM2 via [Secure Boot and TPM](12-secure-boot-tpm.md). |
| `disko` fails with `device is busy` | Existing LVM, `mdadm`, or ZFS pool holding kernel locks on partitions | Run `wipefs -a` or `zpool export -f` before retrying `destroy,format,mount`, or reboot into a clean `kexec` environment. |
| System boots to emergency shell waiting for `/persist` | Missing `neededForBoot = true` on persistent mount used in Stage 1/2 | Set `fileSystems."/persist".neededForBoot = true;` in your NixOS config (see [Impermanence](02-impermanence.md)). |
| `/boot` fills up during generation switch | `512M` ESP exhausted by multiple kernels and initrds | Provision `1G` ESPs and set `boot.loader.systemd-boot.configurationLimit = 10;`. |
