---
title: 'Calamares: A Distribution-Independent Installer'
---

# Calamares: A Distribution-Independent Installer

Calamares is a distribution-independent system installer framework written in C++ (Qt 6 / KF6) with extensibility in both C++ and Python. Used by Arch-based distributions (EndeavourOS, Manjaro, CachyOS), Debian Live, Fedora/KDE spins, NixOS graphical ISOs, and custom OEM appliances, Calamares decouples **what the installer does** from **the target distribution's package manager and init system**.

Instead of hardcoding `dnf` or `apt` into core logic, Calamares executes a linear pipeline of discrete, YAML-configured **modules** arranged into `show` (interactive UI) and `exec` (privileged system mutation) phases.

## Core Execution Model

When `calamares` launches inside a live session (typically via `pkexec` or a Polkit-authorized wrapper), it reads `/etc/calamares/settings.conf` (or `./settings.conf` during local testing) and constructs a sequential job queue:

```text
calamares (Qt6 GUI / QML)
  └─▶ settings.conf (modules-search, sequence, branding)
        ├─▶ Phase 1: show (ViewModules - collect user choices into GlobalStorage)
        │     ├─▶ welcome ─▶ locale ─▶ keyboard ─▶ partition ─▶ users ─▶ summary
        │
        └─▶ Phase 2: exec (JobModules - read GlobalStorage, mutate target disk)
              ├─▶ partition ─▶ mount ─▶ unpackfs ─▶ machineid ─▶ fstab
              ├─▶ localecfg ─▶ users ─▶ bootloader ─▶ umount
              └─▶ (optional custom Python/C++ shellprocess jobs)
```

Every module communicates exclusively through **GlobalStorage** (`libcalamares::GlobalStorage`), an in-memory key-value map (`QVariantMap` / Python `dict`) populated by `show` modules and consumed by `exec` modules.

> [!IMPORTANT]
> Calamares makes **zero destructive changes** to target disks during the `show` phase. All partitioning, formatting, and package extraction happen sequentially only after the user confirms the `summary` page and enters the `exec` phase.

## Anatomy of `settings.conf`

`settings.conf` defines module search paths, execution order, branding, and behavior flags (`dont-chroot`, `oem-setup`, `disable-cancel`).

```yaml
# /etc/calamares/settings.conf
---
modules-search: [ local, /usr/lib/calamares/modules ]

instances:
  - id:       rootfs
    module:   unpackfs
    config:   unpackfs.conf
  - id:       pre_cleanup
    module:   shellprocess
    config:   shellprocess_pre.conf

sequence:
  - show:
      - welcome
      - locale
      - keyboard
      - partition
      - users
      - summary
  - exec:
      - partition
      - mount
      - unpackfs@rootfs
      - machineid
      - fstab
      - locale
      - keyboard
      - localecfg
      - users
      - networkcfg
      - initcpiocfg
      - initramfscfg
      - grubcfg
      - bootloader
      - shellprocess@pre_cleanup
      - umount
  - show:
      - finished

branding: mydistro
prompt-install: true
dont-chroot: false
oem-setup: false
disable-cancel: false
disable-cancel-during-exec: true
```

Notice the `instances:` block (`unpackfs@rootfs`, `shellprocess@pre_cleanup`). This allows the same module binary or script to run multiple times at different points in the pipeline with distinct configuration files.

## Storage and `unpackfs`: How the Target System Is Built

Unlike network installers that resolve thousands of individual packages during installation, Calamares typically deploys a **pre-built SquashFS or EROFS image** from the live medium:

1. **`partition` (`KPMCore`)**: Uses KDE Partition Manager Core (`kpmcore`) to compute and apply GPT/MBR layouts, EFI System Partitions (`/boot/efi`), LUKS2 encryption, LVM, or Btrfs subvolumes (`@`, `@home`, `@log`, `@cache`).
2. **`mount`**: Mounts the newly formatted partitions under a temporary root (such as `/tmp/calamares-root-<uuid>`), writing the mount table into `GlobalStorage["partitions"]`.
3. **`unpackfs`**: Unpacks the live filesystem image into the mounted target using `unsquashfs` or `rsync` from a mounted loop device.

```yaml
# /etc/calamares/modules/unpackfs.conf
---
unpack:
  - source: "/run/archiso/bootmnt/arch/x86_64/airootfs.sfs"
    sourcefs: "squashfs"
    destination: ""
```

After `unpackfs` finishes, subsequent `exec` modules run **inside a `chroot`** of `/tmp/calamares-root-<uuid>` (via `libcalamares.utils.target_env_call`) to generate `/etc/fstab`, `/etc/machine-id`, locale files, user accounts, `initramfs` (`mkinitcpio`, `dracut`, or `update-initramfs`), and the bootloader (`grub-install` or `systemd-boot`).

> [!WARNING]
> If your live ISO uses `overlayfs` on top of SquashFS (the standard pattern described in [Embedding Bootloader, Kernel, and SquashFS](02-embedding-bootloader-kernel-squashfs.md)), ensure `unpackfs` points to the **raw read-only SquashFS file** on the boot medium rather than `/`—otherwise `unpackfs` will copy live runtime artifacts (`/proc`, `/run`, live-user autologin configs) onto the installed disk.

## Writing Custom Modules

Calamares supports three extension mechanisms, ordered from simplest to most capable:

1. **`shellprocess` module**: Runs shell commands in the host or target chroot with `GlobalStorage` variable substitution (`${ROOT}`, `${USER}`).
2. **Python `JobModule`**: A directory containing `module.desc` and `main.py` for programmatic logic using `libcalamares`.
3. **C++ `ViewModule` / `JobModule`**: Compiled Qt 6 plugins for custom GUI pages or hardware-level integration.

### Example: Custom Python `JobModule`

To create a custom module named `oem_hardware` that writes a hardware-specific `sysctl` profile into the installed target, place two files in `/etc/calamares/modules/oem_hardware/`:

```yaml
# /etc/calamares/modules/oem_hardware/module.desc
---
type:       "job"
name:       "oem_hardware"
interface:  "python"
script:     "main.py"
```

```python
# /etc/calamares/modules/oem_hardware/main.py
import os
import libcalamares


def pretty_name():
    return "Applying OEM hardware tuning"


def run():
    root_mount = libcalamares.globalstorage.value("rootMountPoint")
    if not root_mount or not os.path.isdir(root_mount):
        return ("Missing rootMountPoint", "Target root filesystem is not mounted.")

    conf_dir = os.path.join(root_mount, "etc", "sysctl.d")
    os.makedirs(conf_dir, exist_ok=True)
    conf_path = os.path.join(conf_dir, "99-oem-tuning.conf")

    with open(conf_path, "w", encoding="utf-8") as fh:
        fh.write("vm.swappiness = 10\n")
        fh.write("kernel.sysrq = 1\n")

    # Execute a command inside the target chroot
    ret = libcalamares.utils.target_env_call(["sysctl", "--version"])
    if ret != 0:
        return ("sysctl check failed", f"target_env_call returned {ret}")

    return None
```

Returning `None` signals success; returning a `(short_message, long_details)` tuple halts the pipeline, rolls back or preserves logs, and displays the error dialog to the user.

## Branding and OEM Mode

Visual customization lives in `/etc/calamares/branding/<name>/branding.desc` alongside SVG logos, QML slideshow pages, and stylesheet colors. For hardware vendors shipping pre-imaged devices, `oem-setup: true` in `settings.conf` skips disk partitioning and `unpackfs` entirely, running only `locale`, `keyboard`, `users`, and `finished` on first boot.

## Testing and Debugging Without Installing

Never test Calamares configuration changes by rebuilding an entire ISO on every edit. Run Calamares in **debug mode** (`-d` or `-D6`) inside a live VM or container to inspect `GlobalStorage` dumps and module load order:

```bash
# Run Calamares with verbose debug logging and local config override
sudo calamares -d -c /path/to/test-calamares-config 2>&1 | tee calamares-debug.log
```

Calamares writes its full session log to `~/.cache/calamares/session.log` (or `/root/.cache/calamares/session.log` when elevated). Common failure modes include:

- **Missing `rootMountPoint`**: Happens when `mount` is omitted or fails silently before a chroot-dependent module (`fstab`, `users`, `bootloader`).
- **UEFI `efibootmgr` failure**: Occurs inside VMs booted in legacy BIOS mode when `bootloader.conf` forces `efiBootLoader: "grub"` without an `/sys/firmware/efi` mount, or when `efivarfs` is not mounted in the chroot.
- **Unbootable initramfs**: Caused by forgetting distro-specific `initcpiocfg` (Arch) or `dracut` (Fedora/Debian) modules before `bootloader`, leaving the target kernel without root-UUID or LUKS hooks.
