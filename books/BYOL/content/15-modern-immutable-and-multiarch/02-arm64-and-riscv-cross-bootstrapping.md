---
title: 'ARM64 and RISC-V Cross-Bootstrapping'
---

# ARM64 and RISC-V Cross-Bootstrapping

Building a Linux distribution for ARM64 (`aarch64`) or 64-bit RISC-V (`riscv64`) on an `x86_64` workstation or CI runner requires bridging three distinct layers: the cross-compiler and sysroot toolchain, the target ISA ABI baseline, and the platform firmware contract. While userland ELF binaries only care about the CPU instruction set and C library ABI, a bootable disk image depends on whether the board speaks Device Tree with U-Boot and OpenSBI or UEFI with ACPI.

![Cross-bootstrapping pipeline from x86_64 host toolchain to ARM64 and RISC-V target images, comparing Device Tree and U-Boot against UEFI and ACPI, validated with QEMU user-mode and full-system emulation](../../images/diagram-multiarch-cross-qemu.svg)

## Cross-Compilation Toolchains and Sysroots

In a Canadian or standard cross-build, the **build** machine (`x86_64-pc-linux-gnu`) executes the compiler to emit binaries for the **host/target** architecture (`aarch64-unknown-linux-gnu` or `riscv64-unknown-linux-gnu`). A cross-compiler alone is insufficient; it must be paired with a **sysroot** containing the target's C library (`glibc` or `musl`), kernel headers (`linux-headers`), and target-compiled shared libraries.

Passing `--sysroot=/opt/sysroot/riscv64` redirects the compiler and linker away from `/usr/include` and `/usr/lib` on the `x86_64` build machine. Build systems such as Meson and CMake require explicit cross-definition files so they do not execute compiled test binaries on the build host or invoke the host's `pkg-config` database.

```ini
# meson-riscv64.ini
[binaries]
c = 'riscv64-linux-gnu-gcc'
cpp = 'riscv64-linux-gnu-g++'
ar = 'riscv64-linux-gnu-ar'
strip = 'riscv64-linux-gnu-strip'
pkg-config = 'riscv64-linux-gnu-pkg-config'

[built-in options]
c_args = ['--sysroot=/opt/sysroot/riscv64', '-march=rv64gc', '-mabi=lp64d']
c_link_args = ['--sysroot=/opt/sysroot/riscv64']

[host_machine]
system = 'linux'
cpu_family = 'riscv64'
cpu = 'riscv64'
endian = 'little'
```

Invoke Meson using the cross-file and isolated `pkg-config` environment:

```bash
export PKG_CONFIG_SYSROOT_DIR=/opt/sysroot/riscv64
export PKG_CONFIG_LIBDIR=/opt/sysroot/riscv64/usr/lib/pkgconfig:/opt/sysroot/riscv64/usr/share/pkgconfig
unset PKG_CONFIG_PATH

meson setup build-riscv64 --cross-file meson-riscv64.ini --prefix=/usr
meson compile -C build-riscv64
DESTDIR=/opt/sysroot/riscv64 meson install -C build-riscv64
```

## Target ISA Baselines: ARM64 and RISC-V Profiles

Choosing the minimum CPU baseline is an irreversible ABI decision for binary package repositories. Targeting too old a baseline forfeits critical hardware instructions; targeting too new a baseline breaks older boards with `SIGILL`.

| Architecture | Baseline Profile | Key Extensions | Practical 2025–2026 Target |
| :--- | :--- | :--- | :--- |
| **ARM64** | `armv8-a` | NEON, FP, CRC32 (optional in 8.0) | Universal compatibility across Pi 3/4/5, cloud VMs |
| **ARM64** | `armv8.2-a` | LSE atomics, FP16, dot-product | Cloud servers (Graviton, Ampere Altra) |
| **RISC-V** | `rv64gc` (`RVA20`) | IMAFD + C compressed instructions, `lp64d` | Legacy SBCs (StarFive VisionFive 2) |
| **RISC-V** | `RVA23U64` | Vector 1.0 (`V`), `Zba`/`Zbb`/`Zbs`, crypto | Modern Linux distro baseline (2025+) |

> [!NOTE]
> On ARM64, Large System Extensions (LSE) atomics introduced in ARMv8.1-A provide single-instruction atomic compare-and-swap (`cas`, `ldadd`) instead of `ldxr`/`stxr` load-linked/store-conditional loops. Compiling with `-moutline-atomics` (default in modern GCC and Clang) emits runtime feature-detection stubs that use LSE on capable silicon while remaining compatible with ARMv8.0-A CPUs.

## Firmware Contracts: Device Tree vs. UEFI and ACPI

Unlike `x86_64`, where BIOS/UEFI and ACPI tables standardize hardware discovery across virtually every motherboard, ARM64 and RISC-V split into two firmware ecosystems:

### Embedded SoCs: U-Boot, OpenSBI, and Device Tree

Single-board computers and embedded SoCs lack standardized hardware probing for I2C, SPI, clock trees, and pin-muxing. Instead, the bootloader passes a compiled **Flattened Device Tree Blob (`.dtb`)** to the kernel at boot:

- **ARM64 SoCs**: Boot ROM loads **ARM Trusted Firmware (TF-A)** (EL3) and **U-Boot** (EL2), which initializes DRAM, reads `extlinux.conf` or a FIT image, and jumps to the Linux kernel with the `.dtb` address in register `x0`.
- **RISC-V SoCs**: Boot ROM loads **OpenSBI** in Machine mode (`M-mode`) to provide standardized Supervisor Binary Interface (SBI) ecalls (console, IPI, timer, HSM), then chains into U-Boot (`S-mode`), which loads the kernel and `.dtb`.

### Server and Workstation Platforms: SystemReady, UEFI, and ACPI

Server-class ARM64 (Ampere, AWS Graviton) and standardized RISC-V server platforms implement **UEFI** (`EDK2`) and **ACPI** tables. A single generic kernel image and `systemd-boot` or GRUB EFI binary boots across vendors without per-board `.dtb` files.

```bash
# Inspect whether a running ARM64/RISC-V system booted via Device Tree or ACPI
if [ -d /sys/firmware/devicetree/base ]; then
    tr '\0' '\n' < /sys/firmware/devicetree/base/compatible
elif [ -d /sys/firmware/acpi/tables ]; then
    ls /sys/firmware/acpi/tables
fi
```

## Validating with QEMU User-Mode and Full-System Emulation

Cross-bootstrapped artifacts require two tiers of validation before touching physical hardware: fast user-mode chroot execution for package builds, and full-system emulation for kernel, bootloader, and `initramfs` testing.

### QEMU User-Mode with `binfmt_misc`

The Linux kernel's `binfmt_misc` handler intercepts foreign ELF magic headers and transparently invokes `qemu-aarch64-static` or `qemu-riscv64-static`. Register the interpreter with the **`F` (fix-binary)** flag so the kernel opens the emulator binary *at registration time* from the host namespace; without `F`, entering a target `chroot` fails unless the emulator binary is copied inside the target rootfs.

```bash
# Check binfmt_misc registration flags (look for 'F' in flags)
cat /proc/sys/fs/binfmt_misc/qemu-riscv64

# Enter a cross-bootstrapped RISC-V rootfs directly from x86_64
sudo chroot /opt/sysroot/riscv64 /bin/sh -c "uname -m && ldconfig"
```

### Full-System Emulation (`qemu-system-*`)

User-mode emulation shares the host `x86_64` kernel and cannot test kernel modules, `systemd` device units, U-Boot, OpenSBI, or `initramfs` pivot-root scripts. Boot the complete target image under `qemu-system-aarch64` or `qemu-system-riscv64`:

```bash
# Boot a RISC-V 64-bit disk image with OpenSBI + U-Boot or direct kernel
qemu-system-riscv64 \
  -machine virt \
  -cpu rv64 \
  -m 2G \
  -smp 4 \
  -nographic \
  -bios /usr/share/opensbi/lp64/generic/firmware/fw_dynamic.bin \
  -kernel /opt/images/riscv64/Image \
  -initrd /opt/images/riscv64/initramfs.img \
  -append "console=ttyS0 root=/dev/vda2 rw" \
  -drive file=/opt/images/riscv64/rootfs.raw,format=raw,if=virtio \
  -netdev user,id=net0,hostfwd=tcp::2222-:22 \
  -device virtio-net-pci,netdev=net0
```

```bash
# Boot an ARM64 UEFI image using EDK2 AAVMF firmware
qemu-system-aarch64 \
  -machine virt \
  -cpu cortex-a72 \
  -m 2G \
  -smp 4 \
  -nographic \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/AAVMF/AAVMF_CODE.fd \
  -drive if=pflash,format=raw,file=/tmp/aavmf_vars.fd \
  -drive file=/opt/images/arm64/rootfs.raw,format=raw,if=virtio
```

## Failure-Mode Analysis

- **Host Header and Library Leakage**: If `PKG_CONFIG_PATH` remains set or `--sysroot` is omitted from linker flags, the build silently links against `/usr/lib/x86_64-linux-gnu` and fails late with `file in wrong format` or embeds host paths into `RPATH`. Always verify built ELF binaries with `readelf -h` (checking `Machine: AArch64` or `RISC-V`) and `readelf -d` (checking `NEEDED` and `RUNPATH`).
- **Missing `binfmt_misc` `F` Flag in Containers**: CI runners executing `chroot` or `systemd-nspawn` inside a container fail with `exec format error` when `qemu-*-static` was registered on the host without `F`. Ensure `systemd-binfmt` or container setup registers `flags: F` (or `FP` to preserve `argv[0]`).
- **Silent Boot Hang After `Starting kernel ...`**: On Device Tree boards, a mismatched serial console (`ttyAMA0` on PL011 vs `ttyS0` on 8250/16550 vs `ttySIF0`) or an unaligned `.dtb` load address produces zero serial output. Enable `earlycon` in the kernel command line during bring-up so console output appears before driver probing.
- **`qemu-user` Multithreading Deadlocks**: Certain user-space runtimes (Go, Java, Rust `tokio` under heavy futex contention) can deadlock or trigger false `SIGSEGV` under `qemu-user` due to host-to-guest signal and memory-model translation differences. Never treat `qemu-user` test failures as definitive without reproducing on `qemu-system-*` or native silicon.

## Related Chapters

- [What a Toolchain Is](../03-the-toolchain/01-what-a-toolchain-is.md)
- [The Bootstrap Process](../03-the-toolchain/02-the-bootstrap-process.md)
- [Troubleshooting Toolchain Builds](../03-the-toolchain/05-troubleshooting-toolchain-builds.md)
