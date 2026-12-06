---
title: Impermanence (idea and patterns)
---

# Impermanence (idea and patterns)

Even on NixOS, a long-lived `/` filesystem accumulates invisible state: orphaned files in `/etc`, stale caches in `/var/lib`, manual edits in `/root`, and forgotten test binaries in `/usr/local`. When that host is eventually replaced, services fail on the fresh node because they silently depended on undeclared state left behind on the old root volume.

**Impermanence** ("erase your darlings") inverts the default contract: the root filesystem `/` is wiped on every single boot, and only explicitly declared directories and files survive across reboots via bind mounts or symlinks from `/persist`. If a file is not in your NixOS configuration and not listed under `environment.persistence`, it ceases to exist on the next reboot.

## Two mechanisms for an ephemeral root

Both patterns achieve the same guarantee—a clean `/` on every boot—with different trade-offs in RAM usage and disk I/O.

### Pattern A: `tmpfs` root

Mounting `/` as `tmpfs` guarantees zero persistent writes to `/` because the root filesystem lives strictly in RAM:

```nix
{
  fileSystems."/" = {
    device = "none";
    fsType = "tmpfs";
    options = [ "defaults" "size=2G" "mode=755" ];
  };
}
```

- **Strengths:** Zero disk wear on `/`, instant boot without snapshot commands, works on any underlying filesystem (`ext4`, `xfs`, `btrfs`, `zfs`) for `/persist` and `/nix`.
- **Constraints:** Any unpersisted write (a runaway process writing to `/tmp` or an unmounted `/var/log`) consumes RAM and triggers OOM once `size=2G` is reached. Always mount `/var/log` and `/nix` on real disk.

### Pattern B: Btrfs or ZFS blank-snapshot rollback in Stage 1

With Btrfs or ZFS, `/` lives on disk, and a systemd service in initrd (Stage 1) resets `@` or `zroot/local/root` to an empty `@blank` snapshot before Stage 2 mounts it:

```nix
{
  boot.initrd.systemd.enable = true;
  boot.initrd.systemd.services.rollback = {
    description = "Rollback Btrfs root subvolume to blank state";
    wantedBy = [ "initrd.target" ];
    after = [ "systemd-cryptsetup@cryptroot.service" ];
    before = [ "sysroot.mount" ];
    unitConfig.DefaultDependencies = "no";
    serviceConfig.Type = "oneshot";
    script = ''
      mkdir -p /btrfs_tmp
      mount /dev/mapper/cryptroot /btrfs_tmp
      if [[ -e /btrfs_tmp/@ ]]; then
        mkdir -p /btrfs_tmp/old_roots
        timestamp=$(date --date="@$(stat -c %Y /btrfs_tmp/@)" "+%Y-%m-%d_%H:%M:%S")
        mv /btrfs_tmp/@ "/btrfs_tmp/old_roots/$timestamp"
      fi

      delete_subvolume_recursively() {
        IFS=$'\n'
        for i in $(btrfs subvolume list -o "$1" | cut -f 9- -d ' '); do
          delete_subvolume_recursively "/btrfs_tmp/$i"
        done
        btrfs subvolume delete "$1"
      }

      for i in $(find /btrfs_tmp/old_roots/ -maxdepth 1 -mtime +7); do
        delete_subvolume_recursively "$i"
      done

      btrfs subvolume create /btrfs_tmp/@
      umount /btrfs_tmp
    '';
  };
}
```

> [!TIP]
> Moving the previous `@` to `old_roots/<timestamp>` and pruning entries older than 7 days gives you a 7-day safety net to recover an accidentally unpersisted file after a reboot, without sacrificing an ephemeral root.

## Declaring persistent state with `impermanence`

Add `github:nix-community/impermanence` to your `flake.nix` and import `impermanence.nixosModules.impermanence`. Every persisted path is mounted from `/persist` during Stage 2 activation:

```nix
{ inputs, ... }:
{
  imports = [ inputs.impermanence.nixosModules.impermanence ];

  # Critical: /persist must be mounted in Stage 1 before activation scripts run
  fileSystems."/persist".neededForBoot = true;

  environment.persistence."/persist" = {
    hideMounts = true;
    directories = [
      "/var/log"
      "/var/lib/nixos"            # Preserves dynamic UID/GID allocations
      "/var/lib/systemd/coredump"
      "/var/lib/systemd/timers"   # Preserves persistent timer timestamps
      "/etc/NetworkManager/system-connections"
      { directory = "/var/lib/postgresql"; user = "postgres"; group = "postgres"; mode = "0700"; }
    ];
    files = [
      "/etc/machine-id"
      "/etc/ssh/ssh_host_ed25519_key"
      "/etc/ssh/ssh_host_ed25519_key.pub"
    ];
  };
}
```

## The critical state checklist

Wiping `/` without persisting these five items breaks authentication, secrets decryption, or file ownership:

1. **`/etc/machine-id`:** `systemd-journald` and `systemd-networkd` DUIDs depend on a stable machine ID. Without it, every reboot creates a new journal directory and DHCPv6/DHCPv4 lease identity.
2. **`/var/lib/nixos`:** NixOS tracks dynamically allocated system UIDs and GIDs here. Losing it can shift UIDs between rebuilds, leaving `/persist` service directories owned by the wrong numeric UID.
3. **SSH host keys (`/etc/ssh/ssh_host_ed25519_key*`):** Regenerating host keys on every boot breaks SSH known-hosts verification for administrators and breaks `sops-nix` / `agenix` decryption if secrets are encrypted to the host's public key.
4. **Network and mesh credentials:** `/etc/NetworkManager/system-connections`, `/var/lib/iwd`, `/var/lib/tailscale`, or WireGuard private keys (if not managed by `sops-nix`).
5. **User state (`home-manager`):** Use `home.persistence."/persist/home/<user>"` (or persist `/home` directly on workstations) so browser profiles, SSH keys, and shell history survive without polluting `/`.

> [!CAUTION]
> **The `sops-nix` / `agenix` bootstrap race:** Secret managers decrypt `/run/secrets/*` during Stage 2 activation using `/etc/ssh/ssh_host_ed25519_key`. If `/etc/ssh/ssh_host_ed25519_key` is only symlinked or bind-mounted *after* activation, `sops-nix` fails to find the key on boot. Either set `services.openssh.hostKeys` paths directly inside `/persist/etc/ssh/...` and point `sops.age.sshKeyPaths` to `/persist/etc/ssh/ssh_host_ed25519_key`, or ensure `fileSystems."/persist".neededForBoot = true;` is set so Stage 1 mounts `/persist` before `systemd-tmpfiles` and `impermanence` bind-mounts run.

## Auditing unpersisted writes

On a running Btrfs impermanence host, compare the live root subvolume against an empty reference or list recently created files to catch services writing outside `/persist`:

```bash
# Find files modified on / (excluding /nix, /persist, /var/log, /tmp, /run, /proc, /sys)
sudo find / -xdev \
  -path /nix -prune -o \
  -path /persist -prune -o \
  -path /tmp -prune -o \
  -path /var/log -prune -o \
  -type f -print
```

If a service writes state to `/var/lib/myservice` and disappears on reboot, add `"/var/lib/myservice"` to `environment.persistence."/persist".directories`—or better yet, set `StateDirectory = "myservice";` in its systemd unit and persist `/var/lib/private/myservice` if `DynamicUser = true;` is enabled.

## Failure modes and guardrails

| Failure Mode | Root Cause | Prevention |
| :--- | :--- | :--- |
| Host becomes unreachable over SSH after reboot | SSH host keys regenerated or `tailscaled` state wiped | Persist `/etc/ssh/ssh_host_ed25519_key*` and `/var/lib/tailscale`; test a full `systemctl reboot` in a VM first. |
| `sops-nix` fails decryption on boot | Host key resides under `/persist`, which was not mounted in Stage 1 | Set `fileSystems."/persist".neededForBoot = true;` and point `sops.age.sshKeyPaths` directly at `/persist/etc/ssh/ssh_host_ed25519_key`. |
| `tmpfs` root hits 100% and crashes services | Service writing large temporary artifacts or logs to `/` | Keep `/var/log` on disk, set `size=2G` (or appropriate cap) on `tmpfs`, and route `/tmp` or build dirs to disk if needed. |
| Service fails with `Permission denied` on `/persist/...` | Bind mount target created as `root:root` before service starts | Use the attrset form `{ directory = "..."; user = "..."; group = "..."; mode = "0700"; }` in `environment.persistence`. |
| `sudo` lecture prompt appears on every login | `/var/db/sudo/lectured` wiped on every boot | Set `security.sudo.extraConfig = "Defaults lecture = never";`. |

## Combine encryption with opt-in persistence

An encrypted root protects data at rest when the machine is powered off; an impermanent root limits which mutable state survives reboot. They are complementary controls. A layout using LUKS, LVM, and Btrfs can place the encrypted filesystem under a declarative partition definition, but persistence policy must separately account for host keys, user data, and application state. Passwordless reboot through TPM or network-assisted unlock changes the threat model and should be paired with recovery credentials and tested failure handling. Reference: [encrypted NixOS home server operations](https://log.pfad.fr/2025/fde-nixos-colmena-passwordless-reboot/).

## Btrfs rollback roots with explicit state

An opt-in persistence layout can place the root filesystem on Btrfs subvolumes and restore a known empty root snapshot at boot, while selected state directories live on a persistent subvolume. LUKS protects the underlying disk and LVM can provide a flexible block layer, but neither defines which files survive the rollback. List every persistent path by service and owner, include `/nix` and machine identity where required, and test that a reboot preserves only intended data. Take care not to treat a root rollback snapshot as a backup of persistent user or service data. A concrete LUKS/LVM/Btrfs example is [encrypted NixOS with opt-in state](https://gist.github.com/hadilq/a491ca53076f38201a8aa48a0c6afef5).
