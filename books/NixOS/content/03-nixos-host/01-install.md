---
title: Installing NixOS
---

# Installing NixOS

NixOS supports two primary installation workflows: an **interactive ISO install** (`parted` + `nixos-generate-config` + `nixos-install`) for single machines where you want direct shell visibility, and an **unattended declarative install** (`disko` + `nixos-anywhere`) for repeatable bare-metal and VM provisioning from an existing flake. Both workflows produce the same result: a bootable `/nix/store`, `/etc/nixos`, and an initial system generation.

## Pre-install decisions

Lock down four layout choices before touching any disk:

| Decision | Recommendation (2025–2026) | Why |
|----------|----------------------------|-----|
| Firmware mode | **UEFI** (`systemd-boot`) | Simpler than GRUB; writes clean BLS entries to `/boot/loader/entries/` |
| `/boot` (ESP) size | **`1024 MiB` (1 GiB) minimum** | 512 MiB fills up after ~5–8 kernel generations (see [Boot partition full](19-boot-partition-full.md)) |
| Root filesystem | `ext4` (simple) or `btrfs` (`@`, `@nix`, `@home`) | Btrfs snapshots + compression pair well with `/nix`; `ext4` has lowest ops overhead |
| Swap | `zramSwap.enable = true;` (+ swapfile/partition if hibernating) | Compresses RAM pages cleanly without consuming fixed disk |

> [!WARNING]
> Boot the installer ISO in **UEFI mode**, not Legacy BIOS/CSM. Verify `/sys/firmware/efi/efivars` exists before partitioning; otherwise `systemd-boot` installation fails at the end of `nixos-install`.

## Workflow 1: Interactive ISO install

Boot the NixOS minimal ISO, verify network connectivity and UEFI mode, then switch to a root shell (`sudo -i`).

```bash
# Confirm UEFI mode
ls /sys/firmware/efi/efivars

# Identify target disk (for example /dev/vda or /dev/nvme0n1)
lsblk -d -o NAME,SIZE,MODEL
```

### 1. Partition and format the disk

Replace `/dev/vda` with your actual target device. This creates a 1 GiB EFI System Partition and an `ext4` root partition:

```bash
DISK=/dev/vda

parted -s "$DISK" -- mklabel gpt
parted -s "$DISK" -- mkpart ESP fat32 1MiB 1025MiB
parted -s "$DISK" -- set 1 esp on
parted -s "$DISK" -- mkpart root ext4 1025MiB 100%

mkfs.fat -F 32 -n boot "${DISK}1"
mkfs.ext4 -L nixos "${DISK}2"
```

> [!NOTE]
> On NVMe devices (`/dev/nvme0n1`), partition device names carry a `p` separator (`${DISK}p1`, `${DISK}p2`) rather than `${DISK}1`.

### 2. Mount filesystems and generate hardware config

Mount root first, then `/mnt/boot`, and generate the initial NixOS configuration:

```bash
mount /dev/disk/by-label/nixos /mnt
mkdir -p /mnt/boot
mount -o umask=0077 /dev/disk/by-label/boot /mnt/boot

nixos-generate-config --root /mnt
```

Inspect `/mnt/etc/nixos/hardware-configuration.nix` to confirm `fileSystems."/"`, `fileSystems."/boot"`, and `boot.initrd.availableKernelModules` were detected accurately.

### 3. Configure initial host settings

Edit `/mnt/etc/nixos/configuration.nix` so your new host boots with flakes enabled, SSH reachable, and a wheel user ready:

```nix
{ config, pkgs, ... }:

{
  imports = [ ./hardware-configuration.nix ];

  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;

  # Keep boot menu uncluttered; prevents /boot exhaustion
  boot.loader.systemd-boot.configurationLimit = 10;

  networking.hostName = "lab-host";
  networking.networkmanager.enable = true;

  time.timeZone = "UTC";

  nix.settings.experimental-features = [ "nix-command" "flakes" ];

  users.users.alice = {
    isNormalUser = true;
    extraGroups = [ "wheel" "networkmanager" ];
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAA... alice@workstation"
    ];
  };

  services.openssh.enable = true;
  zramSwap.enable = true;

  environment.systemPackages = with pkgs; [
    vim
    git
    curl
  ];

  # Set once at install time; never bump casually later.
  system.stateVersion = "26.05";
}
```

### 4. Install and set initial passwords

```bash
nixos-install --root /mnt
```

At the end of `nixos-install`, you are prompted to set the `root` password. Also set a password for `alice` before rebooting so `sudo` works:

```bash
nixos-enter --root /mnt -c 'passwd alice'
umount -R /mnt
reboot
```

## Workflow 2: Unattended install with `disko` and `nixos-anywhere`

When provisioning VMs or bare-metal servers from your workstation, `nixos-anywhere` connects over SSH to a target booted into the NixOS minimal ISO (or any Linux host with `kexec`), partitions the disk declaratively via `disko`, copies the flake closure, and installs NixOS in a single command.

Add `disko` to your `flake.nix`:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { nixpkgs, disko, ... }: {
    nixosConfigurations.lab-host = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        disko.nixosModules.disko
        ./hosts/lab-host/disko.nix
        ./hosts/lab-host/configuration.nix
      ];
    };
  };
}
```

Define `hosts/lab-host/disko.nix`:

```nix
{
  disko.devices = {
    disk.main = {
      type = "disk";
      device = "/dev/vda";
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
  };
}
```

Run `nixos-anywhere` from your workstation against the target's temporary root SSH session:

```bash
nix run github:nix-community/nixos-anywhere -- \
  --flake .#lab-host \
  --target-host root@192.0.2.10
```

> [!CAUTION]
> `nixos-anywhere` wipes the disk specified in `disko.devices` without interactive confirmation. Always double-check `--target-host` and `device` in `disko.nix` before executing.

## Post-install verification

Log in to the newly booted host and verify the system generation, bootloader, filesystems, and units:

```bash
nixos-version
bootctl status | head -n 25
findmnt --real
systemctl --failed
```

## Failure modes and troubleshooting

| Failure | Cause | Fix |
|---------|-------|-----|
| `nixos-install` fails with `No space left on device` on `/mnt/nix` | Root partition was not mounted at `/mnt`, writing into live ISO `tmpfs` RAM | Verify `findmnt /mnt` shows your disk before running `nixos-install` |
| `bootctl` / `efibootmgr` fails during install | Installer ISO was booted in Legacy BIOS mode | Reboot firmware in UEFI mode and verify `/sys/firmware/efi/efivars` |
| Stage 1 boot hangs: `Timed out waiting for device /dev/disk/by-uuid/...` | Missing storage/NVMe/VirtIO module in `boot.initrd.availableKernelModules` | Boot ISO, mount `/mnt`, add missing module (`nvme`, `virtio_pci`, `ahci`) or re-run `nixos-generate-config` |
| `nixos-anywhere` fails with `Permission denied (publickey)` | Target ISO `root` has no SSH key or password auth disabled | On target ISO run `passwd` or append your pubkey to `/root/.ssh/authorized_keys` |
| `/boot` fills up after several rebuilds | ESP sized at 100–512 MiB without `configurationLimit` | Size ESP to `>= 1 GiB` and set `boot.loader.systemd-boot.configurationLimit = 10;` |

Next: organize your host configuration as a maintainable Git-tracked flake in [Flake-defined hosts](02-flake-host.md).
