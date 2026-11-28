---
title: 'ARM64 and RISC-V Cross-Bootstrapping'
---

# ARM64 and RISC-V Cross-Bootstrapping

An operating system built only for `x86_64` misses cloud ARM servers, edge single-board computers (SBCs), laptops, and the rapidly growing `riscv64` ecosystem. Moving from `x86_64` to **`aarch64`** and **`riscv64`** changes three things at once: your compiler target triples and ABI flags, how firmware discovers hardware (**Device Tree** vs. **UEFI + ACPI**), and how you validate images using **QEMU** user-mode and full-system emulation.

![Cross-bootstrapping pipeline from x86_64 host toolchain to ARM64 and RISC-V target images, comparing Device Tree and U-Boot against UEFI and ACPI, validated with QEMU user-mode and full-system emulation](../../images/diagram-multiarch-cross-qemu.svg)

## Architecture Triples, ISAs, and ABIs

Every cross-toolchain encodes CPU architecture, vendor, OS, and C library ABI in its target triple (extending the pattern established in [Chapter 3](../03-the-toolchain/01-what-a-toolchain-is.md) and [Chapter 7.3](../07-package-build-pipeline/03-cross-compilation-of-packages.md)):

| Architecture | Target Triple (`musl` / `glibc`) | Kernel `ARCH` | Standard ABI / ISA Baseline | Dynamic Linker Path |
| :--- | :--- | :--- | :--- | :--- |
| **`x86_64`** | `x86_64-byol-linux-musl` / `-gnu` | `x86_64` | `LP64`, SSE2 baseline | `/lib/ld-musl-x86_64.so.1` |
| **`aarch64` (ARM64)** | `aarch64-byol-linux-musl` / `-gnu` | `arm64` | `LP64` (ARMv8.0-A + NEON/FP) | `/lib/ld-musl-aarch64.so.1` |
| **`riscv64` (RISC-V 64)** | `riscv64-byol-linux-musl` / `-gnu` | `riscv` | `rv64gc` (`IMAFDC`) + `lp64d` (hardware double-float) | `/lib/ld-musl-riscv64.so.1` |

> [!WARNING]
> Note the naming mismatch in kernel builds: `aarch64` userspace triples map to `ARCH=arm64` in the Linux kernel Makefile, while `riscv64` triples map to `ARCH=riscv`. Passing `ARCH=aarch64` or `ARCH=riscv64` to `make` will fail immediately.

When configuring GCC for RISC-V, pass explicit ISA and ABI flags so every library (`musl`, `glibc`, OpenSSL) agrees on floating-point calling conventions:

```bash
# Example configure flags for a RISC-V 64-bit general-purpose cross-GCC
../gcc-14.1.0/configure \
    --target=riscv64-byol-linux-musl \
    --with-arch=rv64gc \
    --with-abi=lp64d \
    --with-sysroot="$SYSROOT" \
    --enable-languages=c,c++ \
    --disable-multilib
```

## Hardware Discovery: Device Tree vs. ACPI/UEFI

On `x86_64` PCs, BIOS/UEFI hands the kernel **ACPI** tables and a PCIe bus that enumerates devices dynamically. Embedded `aarch64` and `riscv64` boards lack standardized hardware probing for on-SoC buses (I2C, SPI, GPIO, UART, clock controllers). They use a **Device Tree (`.dtb`)** instead.

### Device Tree Source (`.dts`) and Blobs (`.dtb`)

A Device Tree is a static hierarchical hardware description compiled by `dtc` (Device Tree Compiler) from human-readable `.dts` / `.dtsi` source files into a compact binary `.dtb`:

```dts
/* Minimal board UART and memory description in a .dts file */
/dts-v1/;

/ {
    compatible = "byol,virt-board";
    #address-cells = <2>;
    #size-cells = <2>;

    memory@80000000 {
        device_type = "memory";
        reg = <0x0 0x80000000 0x0 0x40000000>; /* 1 GiB at 0x80000000 */
    };

    soc {
        serial@10000000 {
            compatible = "ns16550a";
            reg = <0x0 0x10000000 0x0 0x100>;
            clock-frequency = <3686400>;
        };
    };
};
```

```bash
# Compile .dts -> .dtb and decompile an existing .dtb back to readable source
dtc -I dts -O dtb -o board.dtb board.dts
dtc -I dtb -O dts -o inspected.dts /boot/dtbs/board.dtb
```

### Firmware Standards Compared: U-Boot vs. EBBR / SBBR

| Boot Ecosystem | Bootloader / Firmware | Hardware Description | Typical Target Hardware |
| :--- | :--- | :--- | :--- |
| **Classic Embedded** | **U-Boot** (`SPL` -> `u-boot.bin`) + `extlinux.conf` or FIT image | `.dtb` loaded from `/boot/dtbs/` | Raspberry Pi, StarFive VisionFive 2, custom SoC boards |
| **Arm EBBR (Embedded Base Boot)** | U-Boot or EDK2 implementing UEFI Boot Services | `.dtb` passed via UEFI Configuration Table | Modern SBCs running standard `systemd-boot` / GRUB |
| **Arm SBBR / RISC-V Server** | **EDK2 UEFI** (+ TF-A / OpenSBI) | **ACPI** tables (vendor-neutral) | AWS Graviton, Ampere Altra, generic server VMs |

> [!TIP]
> Supporting **EBBR** (U-Boot providing a UEFI environment + `.dtb`) lets your BYOL distribution use the exact same `grub-mkimage -O arm64-efi` or `systemd-boot` EFI flow across laptops, VMs, and SBCs while still honoring board-specific Device Trees.

## Cross-Compiling the Linux Kernel for ARM64 and RISC-V

Unlike `x86_64` (`bzImage`), `arm64` and `riscv` kernels build an uncompressed or EFI-stub **`Image`** alongside board `.dtb` files:

```bash
# 1. Cross-compile an ARM64 kernel + Device Tree blobs
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- defconfig
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- -j"$(nproc)" Image dtbs modules
make ARCH=arm64 INSTALL_MOD_PATH="$SYSROOT_ARM64" modules_install

# 2. Cross-compile a RISC-V 64 kernel + Device Tree blobs
make ARCH=riscv CROSS_COMPILE=riscv64-linux-gnu- defconfig
make ARCH=riscv CROSS_COMPILE=riscv64-linux-gnu- -j"$(nproc)" Image dtbs modules
make ARCH=riscv INSTALL_MOD_PATH="$SYSROOT_RISCV" modules_install
```

## Testing Cross-Built Binaries with QEMU User-Mode & `binfmt_misc`

Before booting a full VM, **`qemu-user-static`** combined with the kernel's **`binfmt_misc`** handler lets your `x86_64` build host transparently execute `aarch64` or `riscv64` ELF binaries inside a target sysroot chroot—ideal for running `ldconfig`, `apk`, or package unit tests during cross-builds.

```bash
# 1. Verify kernel binfmt_misc registration for aarch64 and riscv64
ls /proc/sys/fs/binfmt_misc/ | grep -E 'qemu-(aarch64|riscv64)'

# 2. Compile a static test binary for aarch64 and inspect its ELF machine header
cat <<'EOF' > /tmp/arch_check.c
#include <stdio.h>
#include <sys/utsname.h>
int main(void) {
    struct utsname u;
    uname(&u);
    printf("Hello from machine=%s\n", u.machine);
    return 0;
}
EOF

aarch64-linux-gnu-gcc -static /tmp/arch_check.c -o /tmp/arch_check_arm64
file /tmp/arch_check_arm64
# Expected: ELF 64-bit LSB executable, ARM aarch64, statically linked

# 3. Execute directly under qemu-aarch64-static (works even without binfmt_misc)
qemu-aarch64-static /tmp/arch_check_arm64
```

For dynamically linked sysroots, bind-mount `/dev`, `/proc`, and `/sys`, copy `qemu-aarch64-static` into `$SYSROOT/usr/bin/` (when not using kernel `F`-flag `binfmt_misc`), and run `chroot "$SYSROOT" /bin/sh`.

## Hands-On Lab: Boot `aarch64` and `riscv64` Targets in Full-System QEMU

Full-system emulation tests the entire boot firmware, Device Tree/ACPI handoff, kernel `Image`, and early initramfs.

### Lab A: Boot an ARM64 System with EFI Firmware (`AAVMF`)

```bash
# Boot an ARM64 kernel + initramfs using QEMU's Cortex-A72 virt machine + UEFI
qemu-system-aarch64 \
    -machine virt \
    -cpu cortex-a72 \
    -m 1024 \
    -smp 2 \
    -bios /usr/share/AAVMF/AAVMF_CODE.fd \
    -kernel "$BYOL_ARM64/boot/Image" \
    -initrd "$BYOL_ARM64/boot/initramfs.img" \
    -append "console=ttyAMA0 root=/dev/ram0 rw" \
    -nographic
```

### Lab B: Boot a RISC-V 64 System with OpenSBI + Kernel `Image`

RISC-V QEMU (`-machine virt`) bundles **OpenSBI** (Supervisor Binary Interface) as its default first-stage firmware (`-bios default`), which initializes M-mode traps and passes QEMU's auto-generated Device Tree in register `a1` directly to the Linux kernel in S-mode:

```bash
# Boot a RISC-V 64 kernel + initramfs using OpenSBI and virtio serial console
qemu-system-riscv64 \
    -machine virt \
    -cpu rv64 \
    -m 1024 \
    -smp 2 \
    -bios default \
    -kernel "$BYOL_RISCV/boot/Image" \
    -initrd "$BYOL_RISCV/boot/initramfs.img" \
    -append "console=ttyS0 root=/dev/ram0 rw" \
    -nographic
```

### Debugging Cross-Boot Failures Checklist

- **Silent serial console (`-nographic` prints nothing):** Verify `console=ttyAMA0` on ARM64 `virt` (PL011 UART) vs. `console=ttyS0` on RISC-V `virt` (NS16550 UART), and add `earlycon` to the kernel command line.
- **`Exec format error` inside chroot:** Either `qemu-<arch>-static` is missing inside the chroot or the dynamic linker `/lib/ld-musl-<arch>.so.1` does not exist inside `$SYSROOT`.
- **Kernel panics before mounting root:** Inspect QEMU's virtual Device Tree by passing `-machine virt,dumpdtb=/tmp/virt.dtb` and running `dtc -I dtb -O dts /tmp/virt.dtb` to verify memory ranges, UART addresses, and `chosen/bootargs`.
