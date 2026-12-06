---
title: Disko Storage and Ephemeral Base System
---

# Disko Storage and Ephemeral Base System

Imperative partitioning and long-lived mutable root filesystems are the primary source of configuration drift in Linux fleets. Over months of operation, stray files in `/etc`, `/var/tmp`, and `/opt` accumulate outside NixOS management. Pairing **Disko** (declarative GPT, LUKS2, and ZFS/Btrfs provisioning) with an **ephemeral root** (impermanence) guarantees that every reboot starts from a clean, known-good root filesystem where only explicitly declared state survives.

## Declarative Partitioning with Disko

Disko translates a single Nix attribute set into both the initial partitioning/formatting script (`disko-install`) and the runtime `fileSystems` and `swapDevices` NixOS options. This eliminates mismatches between `parted`/`mkfs` commands used at provisioning time and `hardware-configuration.nix`.

### Encrypted ZFS-on-LUKS Layout for Production Nodes

The layout below provisions a 1 GiB EFI System Partition (ESP) and an encrypted LUKS2 container backing a ZFS pool (`zroot`). The root dataset (`zroot/local/root`) takes an empty `@blank` snapshot at creation time so Stage 1 can roll it back on every boot, while `/nix` and `/persist` live on separate datasets with tailored compression and snapshot policies.

```nix
# hosts/db-01/disko.nix
{ ... }:
{
  disko.devices = {
    disk.main = {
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
          luks = {
            size = "100%";
            content = {
              type = "luks";
              name = "cryptroot";
              settings = {
                allowDiscards = true;
                bypassWorkqueues = true; # Improves NVMe IOPS on modern kernels
              };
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
      options = {
        ashift = "12";
        autotrim = "on";
      };
      rootFsOptions = {
        compression = "zstd";
        acltype = "posixacl";
        xattr = "sa";
        atime = "off";
        mountpoint = "none";
      };
      datasets = {
        "local/root" = {
          type = "zfs_fs";
          mountpoint = "/";
          options."com.sun:auto-snapshot" = "false";
          postCreateHook = "zfs list -t snapshot -H -o name | grep -E '^zroot/local/root@blank$' || zfs snapshot zroot/local/root@blank";
        };
        "local/nix" = {
          type = "zfs_fs";
          mountpoint = "/nix";
          options."com.sun:auto-snapshot" = "false";
        };
        "safe/persist" = {
          type = "zfs_fs";
          mountpoint = "/persist";
          options."com.sun:auto-snapshot" = "true";
        };
      };
    };
  };

  fileSystems."/persist".neededForBoot = true;
}
```

> [!IMPORTANT]
> Always set `fileSystems."/persist".neededForBoot = true;`. Without this flag, `impermanence` bind-mounts and `sops-nix` host key lookups during Stage 1/early activation fail because `/persist` is not mounted yet.

### Validating Disko Layouts Before Provisioning

Inspect the generated `fileSystems` and `boot.initrd.luks` options without touching any disk:

```bash
nix eval .#nixosConfigurations.db-01.config.fileSystems --json | jq 'keys'
```

On a fresh target booted into the NixOS installer ISO, partition, format, and install the system in a single reproducible command:

```bash
sudo nix --experimental-features "nix-command flakes" run \
  github:nix-community/disko/latest -- \
  --mode disko ./hosts/db-01/disko.nix

sudo nixos-install --flake .#db-01 --no-root-passwd
```

## Ephemeral Root Rollback in Stage 1

With `boot.initrd.systemd.enable = true`, rolling back the root dataset happens as a deterministic `systemd` oneshot unit after ZFS pool import (`zfs-import-zroot.service`) and before `sysroot.mount`:

```nix
# modules/base/ephemeral.nix
{ lib, ... }:
{
  boot.initrd.systemd.enable = true;

  boot.initrd.systemd.services.rollback = {
    description = "Rollback ZFS root dataset to @blank snapshot";
    wantedBy = [ "initrd.target" ];
    after = [ "zfs-import-zroot.service" ];
    before = [ "sysroot.mount" ];
    path = [ ];
    unitConfig.DefaultDependencies = "no";
    serviceConfig.Type = "oneshot";
    script = ''
      zfs rollback -r zroot/local/root@blank
    '';
  };
}
```

> [!WARNING]
> `zfs rollback -r` destroys all snapshots newer than `@blank` on `zroot/local/root`. Never store databases, logs, or user home directories on `zroot/local/root`; keep them on `zroot/safe/persist` or dedicated datasets (`zroot/safe/postgres` with `recordsize=8K` for PostgreSQL).

## Managing Persistent State with `impermanence`

`impermanence` bind-mounts declared directories and files from `/persist` into the ephemeral root during early boot. Anything not listed in `environment.persistence."/persist"` is discarded on the next reboot.

```nix
# modules/base/ephemeral.nix (continued)
{ config, ... }:
{
  environment.persistence."/persist" = {
    hideMounts = true;
    directories = [
      "/var/log"
      "/var/lib/nixos"
      "/var/lib/systemd/coredump"
      "/var/lib/sbctl"
      {
        directory = "/var/lib/postgresql";
        user = "postgres";
        group = "postgres";
        mode = "0750";
      }
    ];
    files = [
      "/etc/machine-id"
      "/etc/ssh/ssh_host_ed25519_key"
      "/etc/ssh/ssh_host_ed25519_key.pub"
    ];
  };
}
```

### Handling `sops-nix` and Machine Identity Ordering

`sops-nix` decrypts secrets during Stage 2 activation using the host's SSH Ed25519 key (or age key). Because `/etc/ssh/ssh_host_ed25519_key` is bind-mounted by `impermanence` *after* `/persist` is mounted, point `sops.age.sshKeyPaths` directly at `/persist/etc/ssh/ssh_host_ed25519_key` so decryption never races the bind-mount:

```nix
sops.age.sshKeyPaths = [ "/persist/etc/ssh/ssh_host_ed25519_key" ];
```

Similarly, ensure `services.openssh.hostKeys` points to `/persist/etc/ssh/ssh_host_ed25519_key` if you want `openssh` to generate the initial key directly in persistent storage on first boot.

## Auditing Unpersisted State Before Reboot

Before rebooting a newly configured host, diff the live root filesystem against `/persist` and `/nix` to verify that no service is silently writing critical state to ephemeral storage:

```bash
# Find files modified on the ephemeral root in the last 24 hours
sudo find / -xdev -mtime -1 \
  -not -path "/nix/*" \
  -not -path "/persist/*" \
  -not -path "/run/*" \
  -not -path "/tmp/*" \
  -not -path "/proc/*" \
  -not -path "/sys/*"
```

Any unexpected path under `/var/lib/` or `/etc/` reported by this command must either be added to `environment.persistence."/persist".directories` or redirected to `/run/` if it is purely transient.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| Boot drops to `initrd` emergency shell | `Failed to mount /sysroot` or `rollback.service` fails | `zfs-import-zroot.service` failed (dirty pool or missing `hostId`) or `@blank` snapshot missing | Set `networking.hostId` (8 hex chars) in NixOS config; verify `@blank` exists with `zfs list -t snapshot` before reboot |
| `sops-nix` fails to decrypt on first boot | Services fail with missing `/run/secrets/*` | `sops.age.sshKeyPaths` points to `/etc/ssh/...` instead of `/persist/etc/ssh/...` | Always reference `/persist/etc/ssh/ssh_host_ed25519_key` in `sops.age.sshKeyPaths` |
| ESP (`/boot`) fills up during kernel upgrades | `nixos-rebuild switch` fails with `No space left on device` | Multiple UKIs or old initrds exhaust small ESP | Allocate `1G` ESP in Disko and cap `boot.loader.systemd-boot.configurationLimit = 10` |
| `zroot/safe/postgres` suffers write amplification | High NVMe wear and poor PostgreSQL throughput | Default ZFS `recordsize=128K` mismatches PostgreSQL `8K` pages | Create a dedicated `safe/postgres` dataset in Disko with `recordsize = "8K"` and `logbias = "throughput"` |

## Impermanent roots and explicit persistence

An impermanent design can recreate the root filesystem from a temporary filesystem at boot and persist only selected paths on durable storage. The security and operational value comes from making state locations visible: users, machine identity, service data, SSH host keys, and application databases must either be explicitly persisted or be intentionally regenerated. A tmpfs root also needs a reliable boot-time mount sequence, a separate persistent filesystem, and a recovery plan for a broken configuration. Pair this design with encrypted storage where appropriate, and test reboot behavior in a VM before applying it to the only copy of important data. References: [impermanent NixOS with tmpfs and LUKS](https://willbush.dev/blog/impermanent-nixos/) and [tmpfs-root design notes](https://elis.nu/blog/2020/05/nixos-tmpfs-as-root/).
