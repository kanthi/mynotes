---
title: 'systemd in Stage 1: the 26.05 Initrd Default'
---

# systemd in Stage 1: the 26.05 Initrd Default

Every Linux boot passes through two user-space stages: **Stage 1** (the initial ramdisk, or initrd, responsible for loading storage/network drivers, decrypting disks, and mounting the real root filesystem) and **Stage 2** (the full OS init). Historically, NixOS Stage 1 was a custom monolithic shell script (`stage-1-init.sh`) backed by BusyBox. With `boot.initrd.systemd.enable = true`—available as an opt-in since 22.11 and the **default in NixOS 26.05**—Stage 1 runs `systemd` itself as PID 1 inside the initramfs before calling `systemctl switch-root` into Stage 2.

## Scripted Stage 1 vs. systemd Stage 1

Replacing the scripted initrd with `systemd` changes Stage 1 from an imperative sequential script into a dependency-driven unit graph:

| Aspect | Scripted Stage 1 (`enable = false`) | systemd Stage 1 (`enable = true`, 26.05 default) |
| :--- | :--- | :--- |
| PID 1 in initrd | `/init` (bash script + BusyBox) | `systemd` (`initrd.target`) |
| Device & disk ordering | Fixed phases (`preLVMCommands`, `postDeviceCommands`) | Event-driven udev + unit dependencies (`sysroot.mount`) |
| LUKS / TPM2 / FIDO2 | Custom `cryptsetup` loops and `clevis` scripts | Native `systemd-cryptsetup@.service` and `systemd-cryptenroll` |
| Initrd networking | `ip=` kernel arg + `udhcpc` | `systemd-networkd` (`boot.initrd.systemd.network`) |
| Logs across `switch-root` | Lost or redirected to `/dev/kmsg` | Preserved seamlessly in Stage 2 `journalctl -b` |
| Emergency shell | Automatic drop to `ash` on mount failure | Controlled by `boot.initrd.systemd.emergencyAccess` |

Because Stage 1 `systemd` uses the same unit semantics as Stage 2, parallel device probing, timeouts, socket activation, and cgroup isolation work identically during early boot.

## Boot Flow in systemd Stage 1

1. The kernel unpacks the initramfs (compressed with `zstd` by default) and executes `/init`, which is `systemd`.
2. `systemd` activates `initrd-udevadm-trigger.service` and `systemd-udevd`, discovering block devices, NVMe namespaces, RAID arrays, and network interfaces.
3. Storage and decryption units (`systemd-cryptsetup@<name>.service`, `lvm2-activation`, ZFS pool imports) run in parallel as their backing devices appear.
4. `sysroot.mount` mounts the real root filesystem at `/sysroot`, and `initrd-root-fs.target` is reached.
5. `initrd-switch-root.service` executes `systemctl switch-root /sysroot /nix/store/...-init`, handing PID 1 over to Stage 2 `systemd` without losing the journal ring buffer.

```bash
# Inspect Stage 1 unit timings from a booted system
systemd-analyze
journalctl -b -u initrd-switch-root.service
```

Look at the `initrd` segment reported by `systemd-analyze` (`Startup finished in 1.2s (kernel) + 2.4s (initrd) + 3.1s (userspace)`). Every Stage 1 service log entry appears in `journalctl -b` before the `Switching root.` marker.

## Configuring systemd Stage 1

In NixOS 26.05, `boot.initrd.systemd.enable` defaults to `true`. On earlier releases, enable it explicitly alongside `systemd-networkd` if you need early-boot networking:

```nix
{ pkgs, ... }:
{
  boot.initrd.systemd = {
    enable = true;

    # Allow root rescue shell on Stage 1 failure without a password
    # In production, set this to a hashed password or false
    emergencyAccess = true;

    # Include extra CLI tools in the initrd PATH for debugging or custom units
    initrdBin = [ pkgs.nvme-cli pkgs.smartmontools ];
  };
}
```

### Custom Stage 1 Units

Legacy scripted hooks such as `boot.initrd.preLVMCommands`, `boot.initrd.postDeviceCommands`, and `boot.initrd.postMountCommands` are incompatible with systemd Stage 1—NixOS fails evaluation if they are non-empty when `boot.initrd.systemd.enable = true`. Replace them with explicit systemd units under `boot.initrd.systemd.services`:

```nix
{ pkgs, ... }:
{
  boot.initrd.systemd.services.initrd-nvme-tune = {
    description = "Set NVMe I/O scheduler before mounting sysroot";
    wantedBy = [ "initrd.target" ];
    before = [ "sysroot.mount" ];
    after = [ "systemd-udevd.service" ];
    unitConfig.DefaultDependencies = false;
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
    };
    script = ''
      for q in /sys/block/nvme*/queue/scheduler; do
        [ -w "$q" ] && echo none > "$q"
      done
    '';
  };
}
```

Setting `unitConfig.DefaultDependencies = false` is critical for early-boot units; otherwise `systemd` orders the unit after `basic.target`, creating a dependency cycle with `sysroot.mount`.

### Remote LUKS Unlocking with SSH and `systemd-networkd`

With systemd Stage 1, remote unlocking over SSH uses `systemd-networkd` and a minimal `sshd` (or `tinyssh`) inside `initrd-net.target`:

```nix
{
  boot.initrd.network = {
    enable = true;
    ssh = {
      enable = true;
      port = 2222;
      authorizedKeys = [ "ssh-ed25519 AAAA... ops@workstation" ];
      hostKeys = [ "/etc/secrets/initrd/ssh_host_ed25519_key" ];
    };
  };

  boot.initrd.systemd.network.networks."10-uplink" = {
    matchConfig.Name = "en*";
    networkConfig.DHCP = "ipv4";
  };
}
```

When the machine waits for a LUKS passphrase, `systemd-tty-ask-password-agent` accepts the passphrase over the initrd SSH session and immediately tears down the initrd network interface before `switch-root` so Stage 2 starts cleanly.

> [!IMPORTANT]
> Never store unencrypted Stage 1 SSH host keys inside `/nix/store`—everything in the store and initramfs is world-readable. Keep `hostKeys` in a root-only path such as `/etc/secrets/initrd/` so `nixos-rebuild` copies them into the initrd with `0600` permissions at build time.

## Migrating Existing Hosts to 26.05

Before upgrading an existing host from an earlier NixOS release to 26.05:

1. **Audit legacy initrd hooks:** Search your configuration for `preLVMCommands`, `preDeviceCommands`, `postDeviceCommands`, `postMountCommands`, `extraUtilsCommands`, and `luks.devices.*.preOpenCommands`. Rewrite each as a `boot.initrd.systemd.services.*` unit or `systemd-cryptsetup` option.
2. **Check `emergencyAccess`:** By default, `boot.initrd.systemd.emergencyAccess` is `false` (or locked if root has no password), which prevents an unauthenticated physical attacker from dropping into a Stage 1 root shell by passing `rd.systemd.unit=emergency.target`. On headless servers with out-of-band serial consoles, set `emergencyAccess` to a hashed password (`"!"` locks it; a `$6$`/`$y$` hash allows password-protected rescue).
3. **Verify `switch-root` in a VM or test generation:** Run `nixos-rebuild build-vm` or keep the previous generation in the bootloader menu when switching an encrypted production host for the first time.

## Failure Modes and Debugging

- **Dependency cycle on `sysroot.mount`:** A custom `boot.initrd.systemd.services` unit without `unitConfig.DefaultDependencies = false` pulls in `sysinit.target`, deadlocking Stage 1. Inspect cycles with `journalctl -b | grep -i "ordering cycle"`.
- **Missing binaries in custom Stage 1 scripts:** Unlike Stage 2, Stage 1 does not mount `/run/current-system/sw`. Add required tools to `boot.initrd.systemd.initrdBin` or reference `${pkgs.pkg}/bin/tool` directly so Nix copies their closures into the initramfs.
- **Locked emergency shell during local debugging:** Pass `rd.systemd.debug_shell=1` on the kernel command line at boot (press `e` in `systemd-boot` or GRUB) to spawn an interactive root debug shell on TTY9 (`Ctrl+Alt+F9`) without modifying the configuration.

For encrypted root setups and Clevis/Tang integration, see [Clevis, LUKS, and Askpass](13-clevis-luks-askpass.md) and [Filesystems](11-filesystems.md).
