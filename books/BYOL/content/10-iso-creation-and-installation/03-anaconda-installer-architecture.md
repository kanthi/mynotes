---
title: 'Anaconda: The Fedora/RHEL Installer Architecture'
---

# Anaconda: The Fedora/RHEL Installer Architecture

Anaconda is the system installer for Fedora, Red Hat Enterprise Linux (RHEL), AlmaLinux, Rocky Linux, and CentOS Stream. Unlike single-process installers that tightly couple UI widgets to disk partitioning and package extraction, modern Anaconda (Fedora 40–42+, RHEL 9/10) operates as a distributed **D-Bus microservice architecture** running inside a minimal `dracut`-booted live environment.

Understanding Anaconda requires tracing three layers: the early-boot `dracut` stage that mounts the installer runtime, the modular D-Bus backend services that own system state, and the Kickstart/WebUI frontends that drive them.

## Bootstrapping the Anaconda Runtime

When a Fedora or RHEL installation ISO boots, the kernel and `initramfs` (`initrd.img`) do not contain the full Python installer. Instead, `dracut` executes the `anaconda` and `dmsquash-live` modules to locate `images/install.img` (a SquashFS image containing the installer root filesystem), mount it, and `switch_root` into it.

```text
BIOS / UEFI Firmware
  └─▶ GRUB2 / isolinux (kernel args: inst.stage2=..., inst.ks=...)
        └─▶ dracut initramfs
              ├─▶ anaconda-netroot / dmsquash-live-root
              ├─▶ mounts SquashFS (install.img) + overlayfs
              └─▶ switch_root ─▶ systemd (anaconda.target)
                                   ├─▶ anaconda-dbus.service (private D-Bus daemon)
                                   ├─▶ anaconda.service (core orchestrator)
                                   └─▶ anaconda-webui.service / tmux + GUI
```

The kernel command line controls how stage 2 is fetched and whether the installation is interactive or unattended:

- `inst.stage2=hd:LABEL=Fedora-S-dvd-x86_64-42` instructs `dracut` to mount `images/install.img` from the block device matching that filesystem label.
- `inst.repo=https://mirror.example.org/fedora/42/BaseOS/x86_64/os/` points the payload module to the DNF repository metadata (and can also supply `install.img` if `inst.stage2` is omitted).
- `inst.ks=hd:LABEL=OEMDRV:/ks.cfg` or `inst.ks=https://pxe.internal/ks/node01.cfg` triggers unattended Kickstart execution.
- `inst.cmdline` disables interactive prompts entirely; if a required Kickstart directive is missing, Anaconda aborts rather than waiting on a TTY.

> [!IMPORTANT]
> Volume label mismatches are the single most common cause of `dracut-initqueue` timeouts when repacking Fedora or RHEL ISOs. If `xorriso -V` does not match the `LABEL=` or `CDLABEL=` in `grub.cfg` and `isolinux.cfg`, `dracut` never finds `install.img`.

## The Modular D-Bus Architecture

Since RHEL 8 and Fedora 29—and completely solidified in the Fedora 42+ Cockpit-based Web UI era—Anaconda isolates every subsystem behind a private D-Bus bus (`org.fedoraproject.Anaconda.*`), started by `anaconda-dbus.service` rather than the system bus.

| D-Bus Service | Responsibility | Underlying Engine |
| :--- | :--- | :--- |
| `org.fedoraproject.Anaconda.Boss` | Lifecycle orchestration, module discovery, task scheduling | `pyanaconda.modules.boss` |
| `org.fedoraproject.Anaconda.Modules.Storage` | Disk probing, partitioning, LVM, LUKS2, Btrfs, `fstab` | `blivet` |
| `org.fedoraproject.Anaconda.Modules.Payloads` | Package/image deployment (DNF, OSTree, `bootc` container) | `libdnf5` / `rpm-ostree` / `bootc` |
| `org.fedoraproject.Anaconda.Modules.Network` | Interface config, VLANs, bonds, hostname | `NetworkManager` (via `libnm`) |
| `org.fedoraproject.Anaconda.Modules.Timezone` | Clock, NTP (`chrony`), timezone symlinks | `timedatectl` / `chrony` |
| `org.fedoraproject.Anaconda.Modules.Users` | Root account, wheel users, SSH keys | `useradd` / `/etc/shadow` |
| `org.fedoraproject.Anaconda.Modules.Security` | SELinux mode, OpenSCAP profiles, FIPS | `oscap` / `/etc/selinux/config` |

Each module exposes **Tasks**—asynchronous D-Bus objects (`org.fedoraproject.Anaconda.Task`) that emit progress signals (`ProgressChanged`) and run in worker threads without blocking the UI or other modules.

### Inspecting Live Anaconda D-Bus Modules

During an installation (or inside an interactive `tmux` shell on `Ctrl+Alt+F2`), you can query the private Anaconda bus directly using `busctl` by pointing `DBUS_SESSION_BUS_ADDRESS` to the address stored in `/run/anaconda/bus.address`:

```bash
# Attach to Anaconda's private D-Bus inside the installer environment
export DBUS_SESSION_BUS_ADDRESS=$(cat /run/anaconda/bus.address)

# List all registered Anaconda D-Bus services
busctl --address="$DBUS_SESSION_BUS_ADDRESS" list | grep Anaconda

# Query discovered disks from the Storage module
busctl --address="$DBUS_SESSION_BUS_ADDRESS" call \
  org.fedoraproject.Anaconda.Modules.Storage \
  /org/fedoraproject/Anaconda/Modules/Storage/DeviceTree \
  org.fedoraproject.Anaconda.Modules.Storage.DeviceTree \
  GetDisks

# Inspect the current Boss installation step
busctl --address="$DBUS_SESSION_BUS_ADDRESS" get-property \
  org.fedoraproject.Anaconda.Boss \
  /org/fedoraproject/Anaconda/Boss \
  org.fedoraproject.Anaconda.Boss \
  ActiveModules
```

This separation is why the modern **Anaconda Web UI** (built on Cockpit and PatternFly) can run in a browser over an SSH tunnel or local WebKit frame without touching `blivet` or `libdnf5` directly: the frontend is purely a D-Bus client of `Boss` and the modules.

## Storage Management with Blivet

Anaconda delegates all block device discovery, dependency resolution, and formatting to `blivet`. Instead of mutating disks immediately when a user clicks or when Kickstart parses `part` commands, `blivet` builds an in-memory `DeviceTree` and queues `Action` objects (`ActionCreateDevice`, `ActionCreateFormat`, `ActionDestroyFormat`).

Only during the **Storage Installation Task** (`InstallWithTasks`) does `blivet` sort actions topologically (for example, `wipefs` -> `parted` -> `cryptsetup luksFormat` -> `pvcreate` -> `vgcreate` -> `lvcreate` -> `mkfs.xfs`) and execute them against `/dev/sd*` or `/dev/nvme*`.

> [!WARNING]
> Because `blivet` queues destructive actions in memory until the final install phase, an invalid Kickstart storage layout (such as insufficientVG space or conflicting mount points) may pass early parsing and fail only when `Storage.Apply` validates the action graph. Always validate Kickstart storage logic in a disposable VM or with `ksvalidator`.

## Payloads: DNF5, Live Images, and `bootc`

Anaconda's `Payloads` module abstracts *what* gets written to `/mnt/sysroot`:

1. **DNF5 Payload (`DNF`)**: Reads `repomd.xml`, resolves RPM dependencies via `libdnf5`, and installs packages directly into `/mnt/sysroot` using `rpm`. Used by standard DVD/Netinstall ISOs.
2. **Live OS Payload (`LIVE_OS`)**: Copies the running SquashFS/EROFS block image (`LiveOS/rootfs.img`) directly to the target root filesystem via `rsync` or block-level copy, then runs post-install machine-id/bootloader cleanup. Used by Workstation Live ISOs.
3. **Image / `bootc` Payload (`OSTREE` / `OCI`)**: Pulls an OCI container image (`ostreecontainer` or `bootc` Kickstart directive) and deploys an immutable, atomically upgradable root filesystem. This is the standard deployment path for RHEL Image Mode and Fedora Atomic Desktops in 2025–2026.

## Automating Deployments with Kickstart

Kickstart is Anaconda's declarative configuration language. When `inst.ks=` is passed, `Boss` distributes sections of the Kickstart file to the corresponding D-Bus modules before any UI is shown.

Below is a production-grade Kickstart configuration for a headless server using UEFI, LUKS2-free automated LVM/XFS partitioning, a `bootc`-compatible or minimal RPM payload, and post-install hardening:

```text
#version=RHEL9
# Headless text-mode installation with zero interactive prompts
text
cmdline
reboot --eject

# Localization and keyboard
lang en_US.UTF-8
keyboard --vckeymap=us --xlayouts='us'
timezone UTC --utc

# Network configuration (DHCP on primary link, static hostname)
network --bootproto=dhcp --device=link --activate --hostname=node01.internal

# Security and authentication
rootpw --lock
user --name=ops --groups=wheel --iscrypted --password=$6$rounds=65536$salt$hashedpasswordhere
sshkey --username=ops "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleKeyForOps ops@bastion"
selinux --enforcing
firewall --enabled --service=ssh

# Storage: wipe existing tables, create EFI + /boot + LVM root/var
zerombr
clearpart --all --initlabel
ignoredisk --only-use=nvme0n1
part /boot/efi --fstype="efi" --size=600 --fsoptions="umask=0077,shortname=winnt"
part /boot --fstype="xfs" --size=1024
part pv.01 --size=1 --grow
volgroup vg_sys pv.01
logvol / --fstype="xfs" --name=lv_root --vgname=vg_sys --size=20480
logvol /var --fstype="xfs" --name=lv_var --vgname=vg_sys --size=10240 --grow

# Payload: minimal base environment without docs/weak deps
%packages --excludedocs --excludeWeakdeps
@^minimal-environment
chrony
qemu-guest-agent
%end

# Pre-install script: verify NVMe presence before partitioning
%pre --erroronfail
if [ ! -b /dev/nvme0n1 ]; then
  echo "FATAL: /dev/nvme0n1 not detected" > /dev/tty1
  exit 1
fi
%end

# Post-install script: runs chrooted inside /mnt/sysroot
%post --erroronfail --log=/root/ks-post.log
cat <<'EOF' > /etc/sudoers.d/ops
ops ALL=(ALL) NOPASSWD: ALL
EOF
chmod 0440 /etc/sudoers.d/ops
systemctl enable chronyd
%end
```

### Validating and Injecting Kickstart into an ISO

Never wait for a 10-minute VM boot to discover a syntax typo in a Kickstart file. Validate the syntax locally with `ksvalidator` (from `pykickstart`), and embed the Kickstart directly into an existing ISO with `mkksiso` (from `lorax`):

```bash
# 1. Validate Kickstart syntax against the target distro version
ksvalidator -v RHEL9 ./ks.cfg

# 2. Inject ks.cfg into a boot ISO and update GRUB/isolinux kernel args automatically
mkksiso --ks ./ks.cfg \
  ./AlmaLinux-9.5-x86_64-boot.iso \
  ./AlmaLinux-9.5-unattended.iso
```

`mkksiso` mounts or extracts the ISO metadata, copies `ks.cfg` to the root of the ISO, appends `inst.ks=hd:LABEL=<VOLID>:/ks.cfg` to every bootloader entry, and rebuilds the hybrid ISO using `xorriso` (covered in [Bootable ISOs with xorriso](01-bootable-isos-with-xorriso.md)).

## Extending Anaconda with Custom Addons

For enterprise workflows that Kickstart `%post` cannot cleanly express—such as hardware attestation or custom UI panels before storage formatting—Anaconda supports D-Bus addons installed under `/usr/share/anaconda/addons/`.

An addon consists of:
1. A D-Bus service registered under `org.fedoraproject.Anaconda.Addons.<Name>` implementing `KickstartData` parsing (`ProcessKickstart`) and `ConfigureWithTasks`.
2. A systemd service or `.service` D-Bus activation file packaged into an RPM or injected into an `updates.img` (`inst.updates=https://.../updates.img`).

> [!TIP]
> You can test Anaconda code changes or custom addons without rebuilding `install.img`. Pack your modified Python files into a compressed `cpio` archive (`updates.img`) and pass `inst.updates=http://10.0.0.2/updates.img` on the kernel command line; `dracut` overlays it directly onto `/run/install/updates` before `anaconda-dbus.service` starts.

## Failure Modes and Debugging

Anaconda writes detailed, structured logs to `/tmp/` during installation and copies them to `/var/log/anaconda/` on the target system upon success:

- `/tmp/anaconda.log`: High-level orchestrator and `Boss` task transitions.
- `/tmp/storage.log`: Full `blivet` device tree dumps, `udev` events, and exact `parted`/`lvm`/`mkfs` commands.
- `/tmp/packaging.log`: `libdnf5` transaction resolution, mirror errors, and RPM scriptlet output.
- `/tmp/syslog` / `journalctl`: Kernel block errors, `NetworkManager` DHCP leases, and D-Bus crashes.

If a Kickstart `%pre` or `%post` script fails with `--erroronfail`, Anaconda halts immediately and logs the exit code in `/tmp/anaconda.log` rather than producing a half-configured host.
