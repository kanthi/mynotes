---
title: 'From Power-On to Shell: The Full Boot Chain'
---

# From Power-On to Shell: The Full Boot Chain

Every Linux distribution shares the same fundamental startup problem: when power is applied, the CPU knows nothing about filesystems, partitions, ELF binaries, or `/sbin/init`. It only knows how to fetch instructions from a fixed hardware address in read-only flash. Transforming that initial instruction fetch into an interactive login shell requires a strictly ordered sequence of handoffs, each establishing just enough hardware state and abstraction to load the next stage.

![UEFI boot chain showing transitions from firmware PEI and DXE phases through the EFI System Partition bootloader, Linux kernel, initramfs, and PID 1 to an interactive login shell](../../images/diagram-uefi-boot-chain.svg)

## Phase 1: Silicon Reset and UEFI Firmware Initialization

On x86_64 systems, asserting the CPU's `RESET` line sets the instruction pointer to the reset vector at `0xFFFFFFF0`, mapped to the motherboard's SPI NOR flash. Before the main CPU cores even execute UEFI code, platform security coprocessors—the Intel Management Engine (ME) or AMD Platform Security Processor (PSP)—initialize power rails, clock generators, and verified boot anchors.

UEFI firmware executes in four sequential phases defined by the Platform Initialization (PI) specification:

1. **SEC (Security Phase):** Transitions the CPU from 16-bit real mode into 32-bit flat mode (or 64-bit long mode) and configures the CPU L1/L2 cache as temporary RAM (Cache-as-RAM, or CAR), because main DRAM is not yet initialized.
2. **PEI (Pre-EFI Initialization):** Performs memory reference code (MRC) DRAM training, discovers basic system topology, and hands off a memory map via Hand-Off Blocks (HOBs).
3. **DXE (Driver Execution Environment):** With main DRAM online, DXE loads architecture-independent drivers (PE32+ binaries) to enumerate PCIe buses, initialize NVMe/AHCI/USB controllers, mount FAT32 filesystems, and populate ACPI and SMBIOS hardware tables.
4. **BDS (Boot Device Selection):** Reads UEFI NVRAM variables (`BootOrder`, `Boot0000`..`BootFFFF`, `BootNext`) to locate an EFI executable on an EFI System Partition (ESP), or falls back to `\EFI\BOOT\BOOTX64.EFI` (`BOOTAA64.EFI` on ARM64).

> [!NOTE]
> On ARM64 servers and embedded boards, the equivalent early silicon bring-up is handled by BootROM -> ARM Trusted Firmware (TF-A BL1/BL2/BL31) -> U-Boot or EDK2 UEFI, before converging on the same UEFI boot services or Linux EFI stub handoff.

## Phase 2: Bootloader and Kernel Handoff

Once BDS locates the target EFI binary—either a standalone bootloader (`systemd-boot`, `GRUB`) or a Unified Kernel Image (UKI) bundling kernel, initramfs, and command line—the firmware calls `LoadImage()` and `StartImage()`.

If Secure Boot is enabled, firmware verifies the PE32+ Authenticode signature against keys in the `db` NVRAM database (and checks revocation against `dbx`) before executing a single instruction.

### The Linux EFI Stub and `ExitBootServices()`

Modern Linux kernels compile with `CONFIG_EFI_STUB=y`, making the kernel image (`bzImage` on x86_64, `Image` on ARM64) itself a valid PE32+ UEFI application. Whether invoked directly by firmware or chainloaded by `systemd-boot`:

1. The EFI stub queries UEFI Boot Services for the system memory map (`GetMemoryMap()`), GOP framebuffer geometry, ACPI RSDP pointer, and any RNG entropy seed (`EFI_RNG_PROTOCOL`).
2. It loads the initramfs (either via the UEFI `LoadFile2` protocol using the standardized Linux initrd device path GUID, or from an embedded `.initrd` section in a UKI).
3. It calls `ExitBootServices()`, passing the latest memory map key. From this instant, UEFI Boot Services memory is reclaimed, firmware disk and network drivers are gone, and the kernel owns the hardware exclusively. Only UEFI Runtime Services (for NVRAM variables and RTC) remain mapped.

> [!WARNING]
> Calling `ExitBootServices()` fails with `EFI_INVALID_PARAMETER` if *any* memory allocation or print statement occurs between `GetMemoryMap()` and `ExitBootServices()`, because that changes the memory map key. Bootloaders and EFI stubs must retry the `GetMemoryMap()` -> `ExitBootServices()` sequence in a tight loop.

## Phase 3: Kernel Initialization and Rootfs Setup

The kernel decompressor unpacks the kernel payload (`zstd`, `xz`, `lz4`, or `gzip`), sets up initial page tables and exception vectors, and jumps to `start_kernel()` in `init/main.c`.

Key milestones inside `start_kernel()`:

- **Subsystems:** Initializes the scheduler, `mm` slab/page allocators, interrupts (APIC/GIC), timers, and parses the kernel command line (`root=`, `rootflags=`, `rd.luks.uuid=`, `console=`).
- **VFS and `rootfs`:** Mounts an in-memory `tmpfs` (or `ramfs`) as the initial root filesystem (`rootfs`).
- **`initramfs` unpacking:** Extracts the cpio archive provided by the bootloader into `rootfs`. On modern systems, this archive often contains an uncompressed early microcode cpio prepended to a `zstd`-compressed main cpio.
- **`kernel_init()`:** Spawns PID 1 (`init`) in userspace by executing `/init` from the unpacked `initramfs` (or, if no initramfs is used, directly mounting `root=` and executing `/sbin/init`).

## Phase 4: Early Userspace (`initramfs`) to Real Root

Why does a general-purpose distribution need an `initramfs` at all? Because the kernel compiled by a distribution keeps storage, filesystem, encryption, and network drivers as loadable `.ko` modules rather than compiling every driver statically into `vmlinuz`. Furthermore, resolving `root=UUID=...`, assembling LVM/mdraid arrays, or prompting for a LUKS2 passphrase requires userspace tools (`udev`, `cryptsetup`, `lvm`).

Inside `initramfs`, `/init` (either a shell script, `busybox`, or `systemd` itself):

1. Mounts kernel virtual filesystems: `/proc` (`proc`), `/sys` (`sysfs`), `/dev` (`devtmpfs`), and `/run` (`tmpfs`).
2. Starts `udevd` (or `mdev`) to process kernel uevents, load required block/storage `.ko` modules, and populate `/dev/disk/by-uuid/` symlinks.
3. Unlocks encrypted volumes (`systemd-cryptsetup` / `cryptsetup`) and activates volume groups.
4. Mounts the real root filesystem read-only (or with configured `rootflags=`) at `/sysroot` (or `/newroot`).
5. Executes `switch_root` (in `systemd` or `util-linux`), which recursively deletes all files in the `rootfs` `tmpfs` to free RAM, `chroot`s into `/sysroot`, and `execve()`s `/sbin/init`—preserving PID 1.

```bash
# Inspect the active initramfs contents and early-boot udev/kernel timings
lsinitrd /boot/initramfs-$(uname -r).img | head -n 30   # Dracut / Fedora / RHEL
# Or on Debian/Ubuntu: lsinitramfs /boot/initrd.img-$(uname -r) | head -n 30
```

> [!CAUTION]
> Never use `pivot_root` on `rootfs` (`initramfs`). The kernel's initial `rootfs` cannot be unmounted with `pivot_root` because it has no parent mount; `switch_root` is specifically designed to `chroot` and unlink the `rootfs` contents before `exec`ing the real `/sbin/init`.

## Phase 5: PID 1, Service Targets, and Login Shell

Once `/sbin/init` takes over as PID 1 on the real root filesystem, it brings up the rest of the operating system:

- **Remounting & Local Filesystems:** Remounts `/` read-write (if configured), runs `fsck` if needed, and mounts `/etc/fstab` entries (or GPT-discovered partitions via `systemd-gpt-auto-generator`).
- **System Daemons & Targets:** On `systemd`-based distributions, initialization progresses through `sysinit.target` (journald, udev, tmpfiles, sysctl), `basic.target` (sockets, timers, paths), and `multi-user.target` (networking, SSH, logging, containers).
- **Virtual Terminals & Shell:** `systemd-getty-generator` (or `/etc/inittab` on SysV/BusyBox/OpenRC) spawns `agetty` on `/dev/tty1` and serial consoles (`ttyS0`). `agetty` prompts for a username, invokes `/bin/login`, authenticates via PAM (`/etc/pam.d/login`), sets up the user session (`systemd-logind`, `XDG_RUNTIME_DIR`), and `exec`s the user's login shell (`/bin/bash`, `/bin/zsh`) from `/etc/passwd`.

## Measuring and Inspecting the Live Boot Chain

On any running Linux system, you can audit every stage of the last boot without rebooting:

```bash
# 1. Inspect UEFI NVRAM boot entries and active BootCurrent
efibootmgr -v

# 2. Inspect bootloader status (when using systemd-boot)
bootctl status

# 3. Break down firmware, loader, kernel, initrd, and userspace boot times
systemd-analyze time
systemd-analyze critical-chain

# 4. Inspect kernel boot messages and early errors
journalctl -k -b 0 -p warning
```

Example `systemd-analyze time` output on a modern NVMe system using a UKI and `systemd-boot`:

```text
Startup finished in 3.412s (firmware) + 412ms (loader) + 1.108s (kernel) + 845ms (initrd) + 1.623s (userspace) = 7.400s
graphical.target reached after 1.610s in userspace.
```

## Boot Chain Boundary Failure Matrix

When a boot hangs or panics, the exact symptom maps cleanly to which handoff boundary failed:

| Symptom on Console / Screen | Failing Boundary | Primary Diagnostic Check |
| :--- | :--- | :--- |
| Black screen, fans spin, no POST | Firmware SEC / PEI (DRAM training or SPI flash) | Motherboard POST codes / BMC serial log |
| Drops into UEFI Shell or BIOS setup | Firmware BDS (missing ESP or NVRAM `BootOrder`) | Check `efibootmgr -v`, ESP FAT32 format, `\EFI\BOOT\BOOTX64.EFI` |
| Secure Boot violation dialog | Firmware BDS / Shim verification | Check MOK / `db` keys with `mokutil --sb-state` |
| Immediate reboot or freeze after loader menu | Kernel EFI stub / `ExitBootServices()` | Boot with `earlyprintk=efi` or `efi=debug` on serial console |
| `VFS: Cannot open root device ...` or `Kernel panic - not syncing: VFS` | Kernel -> Rootfs (missing initramfs or wrong `root=`) | Verify `initrd` line in bootloader config and `root=UUID=...` |
| Drops to `initramfs` / `dracut:/#` emergency shell | `initramfs` `/init` -> Real root | Inspect `/run/initramfs/rdsosreport.txt` or `blkid` inside shell |
| `Failed to execute /sbin/init` | `switch_root` -> PID 1 | Check `/sbin/init` permissions, symlink target, and `PT_INTERP` ELF loader |
| Hangs before login prompt | PID 1 -> `getty` / `multi-user.target` | Boot with `systemd.unit=rescue.target` or `systemd.debug-shell=1` |
