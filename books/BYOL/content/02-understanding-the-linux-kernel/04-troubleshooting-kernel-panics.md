---
title: 'Troubleshooting: Diagnosing Kernel Panics'
---

# Troubleshooting: Diagnosing Kernel Panics

A kernel panic is the Linux kernel's fail-stop mechanism when it encounters an unrecoverable internal inconsistency, a fatal hardware fault, or the unexpected termination of PID 1. Unlike user-space segmentation faults—where the kernel terminates the offending process and reclaims its address space—a kernel-space fault leaves global data structures, spinlocks, and page tables in an indeterminate state. Continuing execution risks silent filesystem corruption or cascading hardware faults, so `panic()` halts the system, prints diagnostic state to active consoles, and optionally triggers a crash dump or reboot.

## Anatomy of a Kernel Oops vs. a Kernel Panic

Not every kernel fault triggers an immediate panic. When the kernel detects an invalid memory dereference, an unhandled page fault in kernel mode, or an assertion failure (`BUG()`), it first emits an **Oops**.

An Oops kills the currently executing kernel thread or user-space process context. If the system has `kernel.panic_on_oops=0` (common on desktop distributions) and the fault occurred in process context without holding critical locks, the kernel may limp along in a **tainted** state. If the Oops occurs in interrupt context (`in_interrupt()`), inside an NMI, while holding a spinlock that deadlocks another CPU, or with `kernel.panic_on_oops=1` (standard on production servers), the kernel immediately escalates to `panic()`.

```text
[   14.812904] BUG: kernel NULL pointer dereference, address: 0000000000000018
[   14.813512] #PF: supervisor read access in kernel mode
[   14.813980] #PF: error_code(0x0000) - not-present page
[   14.814421] PGD 0 P4D 0 
[   14.814678] Oops: Oops: 0000 [#1] PREEMPT SMP NOPTI
[   14.815132] CPU: 2 UID: 0 PID: 142 Comm: modprobe Tainted: G           OE      6.12.9 #1
[   14.815890] Hardware name: QEMU Standard PC (Q35 + ICH9, 2009), BIOS 1.16.3-2 04/01/2014
[   14.816610] RIP: 0010:faulty_init+0x14/0x30 [faulty_mod]
[   14.817102] Code: 48 89 e5 48 c7 c7 00 20 00 c0 e8 41 12 34 d1 31 c0 48 8b 00 ...
[   14.817811] RSP: 0018:ffffc900004a3d80 EFLAGS: 00010246
[   14.818300] RAX: 0000000000000000 RBX: ffffffffc0004000 RCX: 0000000000000000
...
[   14.821409] Call Trace:
[   14.821660]  <TASK>
[   14.821891]  do_one_initcall+0x58/0x310
[   14.822260]  do_init_module+0x60/0x220
[   14.822619]  init_module_from_file+0x89/0xd0
[   14.823015]  __x64_sys_finit_module+0x18e/0x330
[   14.823440]  do_syscall_64+0x82/0x160
[   14.823791]  entry_SYSCALL_64_after_hwframe+0x76/0x7e
[   14.824250]  </TASK>
[   14.824490] Kernel panic - not syncing: Fatal exception
[   14.824980] Kernel Offset: 0x1e000000 from 0xffffffff81000000 (relocation range: 0xffffffff80000000-0xffffffffbfffffff)
```

### Key Fields to Read First

| Field | Meaning | Diagnostic Value |
| :--- | :--- | :--- |
| `BUG:` / `#PF:` | Fault type and privilege level | Distinguishes NULL dereferences, bad paging requests, and `BUG_ON()` assertions |
| `CPU: ... PID: ... Comm:` | Core, process ID, and task name | Identifies whether the fault happened in a driver load (`modprobe`), `kworker`, or user process |
| `Tainted:` | Bitmask flags (`G`, `P`, `O`, `E`, `W`, `D`) | `O` = out-of-tree module, `E` = unsigned module, `D` = prior Oops; tells you if kernel state was already compromised |
| `RIP:` / `pc :` | Instruction pointer (`symbol+offset/size [module]`) | Exact function and byte offset where execution faulted |
| `Call Trace:` | Stack unwind (`<TASK>` vs `<IRQ>`) | `<IRQ>` or `<NMI>` indicates atomic/interrupt context; `<TASK>` indicates process context |
| `Kernel Offset:` | KASLR slide from compile-time base | Required to translate runtime addresses to `vmlinux` debug symbols when KASLR is active |

> [!TIP]
> On x86_64, `error_code(0x0000)` encodes page fault causes: bit 0 (`0x1`) means protection fault rather than non-present page; bit 1 (`0x2`) means write access rather than read; bit 2 (`0x4`) means user-mode access; bit 4 (`0x10`) means instruction fetch (NX violation or jumping to a bad function pointer).

## Early-Boot Panics and Rootfs Failures

When building a custom Linux distribution, the vast majority of panics happen before user space even starts. Because no syslog daemon, SSH server, or persistent disk log exists yet, the kernel must emit everything to a synchronous console.

### Common Early-Boot Panic Signatures

1. **`VFS: Cannot open root device "UUID=..." or unknown-block(0,0)`**
   - **Cause**: The kernel cannot locate or mount the block device specified by `root=`. Either the storage controller driver (`nvme`, `ahci`, `virtio_blk`, `mmc_block`) or the root filesystem driver (`ext4`, `xfs`, `btrfs`) was compiled as a loadable module (`=m`) instead of built-in (`=y`) and is missing from the initramfs, or the `initramfs` was not passed by the bootloader.
   - **Fix**: Verify `CONFIG_BLK_DEV_NVME=y` / `CONFIG_VIRTIO_BLK=y` and `CONFIG_EXT4_FS=y` in `.config` (see [Kernel Configuration and `.config`](03-kernel-configuration-and-dotconfig.md)), or ensure the initramfs contains the `.ko` modules and `udev`/`mdev` loads them before `switch_root`. Note that `UUID=` and `PARTUUID=` require either an initramfs (`UUID=`) or GPT partition table support (`PARTUUID=` works without initramfs if `CONFIG_EFI_PARTITION=y` and the block driver is built-in).

2. **`Kernel panic - not syncing: Attempted to kill init! exitcode=0x00007f00`**
   - **Cause**: The kernel mounted the root filesystem and executed `/sbin/init` (or the path in `init=`), but PID 1 exited immediately. An exit code of `0x00007f00` (`127 << 8`) means the dynamic linker (`ld-linux-x86-64.so.2` or `ld-musl-x86_64.so.1`) or a shared library needed by `init` could not be found, or `/sbin/init` has the wrong architecture/ELF interpreter. `0x0000000b` (`SIGSEGV`) or `0x00000004` (`SIGILL`) indicates incompatible CPU instruction sets (e.g., x86-64-v3 binaries running on a baseline QEMU CPU) or a broken C library.
   - **Fix**: Inspect the binary's ELF interpreter with `readelf -l rootfs/sbin/init | grep interpreter` and verify that path exists inside the rootfs, not just on the host.

3. **`Kernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(1,0)`**
   - **Cause**: Often seen when booting an initramfs without `CONFIG_BLK_DEV_INITRD=y` or when the initramfs uses a compression format (`zstd`, `xz`, `lz4`) whose kernel decompressor (`CONFIG_RD_ZSTD=y`, `CONFIG_RD_XZ=y`) was disabled.

### Capturing Early-Boot Output in QEMU

When testing a newly compiled kernel and rootfs, configure the bootloader or QEMU command line so output is never buffered or lost behind a splash screen:

```bash
qemu-system-x86_64 \
  -kernel arch/x86/boot/bzImage \
  -initrd initramfs.cpio.zst \
  -nographic \
  -no-reboot \
  -append "console=ttyS0,115200 earlycon=uart,io,0x3f8 nokaslr ignore_loglevel panic=-1"
```

- `earlycon=uart,io,0x3f8`: Initializes serial output before the full `ttyS0` driver probes, catching panics during early ACPI, PCI, or memory initialization.
- `nokaslr`: Disables Kernel Address Space Layout Randomization during debugging so `RIP` addresses match `vmlinux` directly without subtracting `Kernel Offset`.
- `-no-reboot` with `panic=-1`: Prevents QEMU from rebooting on panic, keeping the trace visible on screen; in production servers, set `panic=10` (reboot after 10 seconds) so unattended hosts recover after `pstore` or `kdump` captures the crash.

## Symbolizing Stack Traces with `vmlinux`

Stripped kernel traces with hex offsets (`faulty_init+0x14/0x30`) only tell you the function. To map an address back to an exact C source file and line number, you need the uncompressed `vmlinux` ELF binary built with `CONFIG_DEBUG_INFO_DWARF_TOOLCHAIN_DEFAULT=y` (or `CONFIG_DEBUG_INFO_DWARF5=y`).

### Using `scripts/decode_stacktrace.sh`

The kernel source tree includes `scripts/decode_stacktrace.sh`, which resolves every symbol, offset, and `Code:` instruction line in a captured panic log:

```bash
./scripts/decode_stacktrace.sh vmlinux /path/to/modules < panic.log
```

For single addresses, `scripts/faddr2line` resolves function-plus-offset directly without requiring `nokaslr`:

```bash
./scripts/faddr2line vmlinux do_one_initcall+0x58/0x310
```

> [!WARNING]
> `vmlinux` must come from the exact same build (same `.config`, compiler version, and `LOCALVERSION`) that produced the panicking `bzImage`. Even a single changed `CONFIG_` option shifts struct offsets and function addresses, producing misleading line numbers.

## Production Crash Capture: `pstore` and `kdump`

In production, serial consoles are rarely attached to every machine, and an Oops/panic leaves the primary kernel unable to write to mounted filesystems safely. Two complementary mechanisms solve this: **`pstore`** for lightweight console/dmesg retention across warm reboots, and **`kdump`** for full memory dumps (`vmcore`).

### Lightweight Retention with `pstore` / `ramoops`

`pstore` (Persistent Storage) writes the final ring-buffer `dmesg` lines into either UEFI NVRAM (`CONFIG_EFI_PSTORE=y`) or a reserved contiguous physical RAM region (`CONFIG_PSTORE_RAM=y` / `ramoops`) that survives a warm reboot. After the system comes back up, `/sys/fs/pstore/` exposes `dmesg-efi-*` or `dmesg-ramoops-*` files.

```bash
# Inspect captured panic logs after a warm reboot
ls -la /sys/fs/pstore/
cat /sys/fs/pstore/dmesg-efi-0
```

> [!CAUTION]
> UEFI NVRAM (`efi-pstore`) has limited flash capacity (often 64 KiB–128 KiB) and finite erase cycles. Always configure a systemd service or cron job to archive and `rm` files from `/sys/fs/pstore/` after reading them, or subsequent panics will fail to record and the firmware NVRAM can fill up.

### Full Memory Dumps with `kexec` and `kdump`

When `dmesg` alone cannot explain a deadlock, memory corruption, or slab leak, `kdump` boots a secondary **capture kernel** inside a pre-reserved memory region using `kexec`, leaving the crashed kernel's physical RAM untouched so it can be written out as `/proc/vmcore`.

1. Reserve memory on the primary kernel command line (for example, `crashkernel=256M` or `crashkernel=2G-64G:256M,64G-:512M` on modern kernels).
2. Load the capture kernel early in boot via `kexec -p`:

```bash
kexec -p /boot/vmlinuz-crash \
  --initrd=/boot/initramfs-crash.img \
  --append="root=/dev/nvme0n1p2 ro irqpoll nr_cpus=1 reset_devices"
```

- `nr_cpus=1`: Keeps the capture kernel single-core to minimize memory footprint inside the `256M` reservation.
- `irqpoll` and `reset_devices`: Prevents stuck interrupts or active DMA engines from the crashed kernel from corrupting the capture kernel's storage controller.

3. Filter and save `/proc/vmcore` inside the capture environment using `makedumpfile` (stripping zero pages and user-space anonymous pages with `-d 31`):

```bash
makedumpfile -c -d 31 /proc/vmcore /var/crash/vmcore-$(date +%F-%H%M)
```

### Analyzing `vmcore` with `drgn` and `crash`

While the classic `crash` utility remains widely used, **`drgn`** (pronounced "dragon") is the standard modern tool in 2025–2026 for programmatic `vmcore` and live-kernel inspection. Built on `libdw` and `BTF` (BPF Type Format), `drgn` exposes kernel C types and global variables directly as Python objects:

```python
#!/usr/bin/env drgn
# Inspect tasks stuck in uninterruptible sleep (D state) in a vmcore
from drgn.helpers.linux.pid import find_task
from drgn.helpers.linux.sched import task_state_to_char
import drgn

prog = drgn.program_from_core_dump("/var/crash/vmcore-2026-12-03")
prog.load_debug_info(["/usr/lib/debug/boot/vmlinux-6.12.9"])

for task in drgn.helpers.linux.list.list_for_each_entry(
    "struct task_struct", prog["init_task"].tasks.address_of_(), "tasks"
):
    if task_state_to_char(task) == "D":
        print(f"PID {task.pid.value_()} ({task.comm.string_().decode()}):")
        print(prog.stack_trace(task))
```

## Diagnosing Deadlocks, Memory Corruption, and Hardware Faults

Panics triggered by watchdogs or hardware exceptions follow distinct patterns from simple NULL dereferences:

| Symptom in Log | Root Mechanism | Typical Cause & Mitigation |
| :--- | :--- | :--- |
| `watchdog: BUG: soft lockup - CPU#3 stuck for 22s!` | Kernel thread failed to yield or reschedule for `watchdog_thresh * 2` | Infinite loop in kernel space without `cond_resched()`; spinlock contention. Enable `kernel.softlockup_panic=1` to force a `vmcore` |
| `NMI watchdog: Watchdog detected hard LOCKUP on cpu 1` | CPU stopped servicing timer interrupts | Interrupts disabled (`spin_lock_irqsave`) while waiting on another CPU or deadlocked hardware register |
| `rcu: INFO: rcu_preempt detected stalls on CPUs/tasks` | RCU read-side critical section (`rcu_read_lock()`) failed to complete | Blocking operation inside RCU read lock, or CPU starvation under RT throttling |
| `BUG: KASAN: slab-use-after-free` / `KFENCE: use-after-free` | Kernel Address Sanitizer or low-overhead `KFENCE` caught invalid heap access | Reproduce under a `CONFIG_KASAN=y` debug kernel; in production, enable `CONFIG_KFENCE=y` (~0% overhead) to catch UAFs probabilistically |
| `mce: [Hardware Error]: Machine check events logged` | CPU/memory controller reported uncorrectable ECC error, bus timeout, or thermal trip | Failing DIMM, PCIe AER error, or unstable CPU voltage/clock; check `rasdaemon` or `mcelog` rather than debugging kernel code |

For reproducible deadlocks during kernel or driver development, enable **Lockdep** (`CONFIG_PROVE_LOCKING=y`) in a staging kernel. Lockdep tracks lock acquisition order graphs at runtime and reports potential AB-BA deadlocks *before* they actually hang the system.
