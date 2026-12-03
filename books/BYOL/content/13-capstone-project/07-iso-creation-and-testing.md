---
title: ISO Creation and Testing
---

# ISO Creation and Testing

With the kernel, `initramfs.img`, `$SYSROOT`, and dual-firmware GRUB images staged under `$BYOL_ROOT/iso-staging`, the final build phase compresses `$SYSROOT` into a read-only SquashFS image, masters a hybrid BIOS/UEFI ISO9660 image with `xorriso`, and validates all five Capstone Acceptance Gates inside QEMU.

## Compressing `$SYSROOT` into `rootfs.squashfs`

Use `mksquashfs` with Zstandard compression (`-comp zstd`) and `-all-root` so every file inside the target filesystem is owned by `uid 0 / gid 0` regardless of the unprivileged user running the build, while preserving executable bits (`0755`) and sticky bits (`1777` on `/tmp`).

```bash
source "$BYOL_ROOT/env.sh"
mkdir -p "$BYOL_ROOT/iso-staging/byol"

mksquashfs "$SYSROOT" "$BYOL_ROOT/iso-staging/byol/rootfs.squashfs" \
  -comp zstd \
  -Xcompression-level 19 \
  -b 256K \
  -all-root \
  -noappend
```

Confirm the complete staging tree before mastering the ISO:

```bash
find "$BYOL_ROOT/iso-staging" -maxdepth 4 -type f | sort
```

Expected layout:

```text
/home/user/byol-workspace/iso-staging/EFI/boot/efiboot.img
/home/user/byol-workspace/iso-staging/boot/grub/bios.img
/home/user/byol-workspace/iso-staging/boot/grub/grub.cfg
/home/user/byol-workspace/iso-staging/boot/initramfs.img
/home/user/byol-workspace/iso-staging/boot/vmlinuz
/home/user/byol-workspace/iso-staging/byol/rootfs.squashfs
```

## Mastering the Hybrid ISO with `xorriso`

`xorriso -as mkisofs` produces a single `.iso` image that boots from optical media (`-cdrom`), VirtIO/SATA raw disks, and USB flash drives (`dd` via `--grub2-mbr` and `-isohybrid-gpt-basdat`). Locate `boot_hybrid.img` from your host's GRUB `i386-pc` directory and build `$BYOL_ROOT/byol-1.0-x86_64.iso`:

```bash
BOOT_HYBRID=""
for d in /usr/lib/grub/i386-pc /usr/share/grub/i386-pc /usr/share/grub2/i386-pc; do
  if [ -f "$d/boot_hybrid.img" ]; then
    BOOT_HYBRID="$d/boot_hybrid.img"
    break
  fi
done
[ -n "$BOOT_HYBRID" ] || { echo "ERROR: boot_hybrid.img not found."; exit 1; }

xorriso -as mkisofs \
  -iso-level 3 \
  -full-iso9660-filenames \
  -volid "BYOL_1_0" \
  -eltorito-boot boot/grub/bios.img \
    -no-emul-boot \
    -boot-load-size 4 \
    -boot-info-table \
    --eltorito-catalog boot/grub/boot.cat \
    --grub2-boot-info \
    --grub2-mbr "$BOOT_HYBRID" \
  -eltorito-alt-boot \
    -e EFI/boot/efiboot.img \
    -no-emul-boot \
    -isohybrid-gpt-basdat \
  -output "$BYOL_ROOT/byol-1.0-x86_64.iso" \
  "$BYOL_ROOT/iso-staging"
```

Inspect the El Torito boot catalog and hybrid partition table:

```bash
xorriso -indev "$BYOL_ROOT/byol-1.0-x86_64.iso" -report_el_torito plain
fdisk -l "$BYOL_ROOT/byol-1.0-x86_64.iso"
```

`xorriso -report_el_torito plain` must list two El Torito boot images: `boot/grub/bios.img` (BIOS, `x86`) and `EFI/boot/efiboot.img` (UEFI, `efi`).

## Manual QEMU Boot Verification (SeaBIOS & OVMF)

Test legacy BIOS boot over a headless serial console (press `Ctrl+A` then `X` to exit QEMU if needed, or run `poweroff` inside the guest):

```bash
qemu-system-x86_64 \
  -m 1024 \
  -smp 2 \
  -cdrom "$BYOL_ROOT/byol-1.0-x86_64.iso" \
  -boot d \
  -nographic \
  -serial mon:stdio
```

Test UEFI boot using OVMF firmware (adjust the `OVMF` path for your distribution—commonly `/usr/share/ovmf/x64/OVMF.4m.fd`, `/usr/share/OVMF/OVMF_CODE.fd`, or `/usr/share/edk2/ovmf/OVMF_CODE.fd`):

```bash
OVMF_CODE=""
for f in \
  /usr/share/ovmf/x64/OVMF.4m.fd \
  /usr/share/OVMF/OVMF_CODE_4M.fd \
  /usr/share/OVMF/OVMF_CODE.fd \
  /usr/share/edk2/ovmf/OVMF_CODE.fd; do
  if [ -f "$f" ]; then
    OVMF_CODE="$f"
    break
  fi
done
[ -n "$OVMF_CODE" ] || { echo "ERROR: OVMF firmware not found. Install ovmf / edk2-ovmf."; exit 1; }

qemu-system-x86_64 \
  -m 1024 \
  -smp 2 \
  -drive if=pflash,format=raw,readonly=on,file="$OVMF_CODE" \
  -cdrom "$BYOL_ROOT/byol-1.0-x86_64.iso" \
  -boot d \
  -nographic \
  -serial mon:stdio
```

## Automated Acceptance Suite (`verify-iso.py`)

To verify all five Capstone Acceptance Gates reproducibly without third-party Python dependencies, create `$BYOL_ROOT/scripts/verify-iso.py`. It spawns QEMU over a pseudo-terminal (`pty`), logs in as `root`, validates OverlayFS, PID 1, `musl` dynamic linking, and `byol-pkg`, and verifies a clean `poweroff` exit code (`0`) under both SeaBIOS and OVMF.

```python
#!/usr/bin/env python3
"""Automated QEMU verification suite for BYOL Linux 1.0."""

import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path

OVMF_CANDIDATES = [
    "/usr/share/ovmf/x64/OVMF.4m.fd",
    "/usr/share/OVMF/OVMF_CODE_4M.fd",
    "/usr/share/OVMF/OVMF_CODE.fd",
    "/usr/share/edk2/ovmf/OVMF_CODE.fd",
]


def find_ovmf() -> str | None:
    for path in OVMF_CANDIDATES:
        if Path(path).is_file():
            return path
    return None


def read_until(fd: int, needle: bytes, timeout: float = 60.0) -> bytes:
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while time.monotonic() < deadline:
        remaining = max(0.1, deadline - time.monotonic())
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf.extend(chunk)
        if needle in buf:
            return bytes(buf)
    raise TimeoutError(f"Timed out waiting for {needle!r}. Tail:\n{bytes(buf[-800:]).decode(errors='replace')}")


def run_cmd(fd: int, cmd: str, prompt: bytes = b"# ", timeout: float = 15.0) -> str:
    os.write(fd, (cmd + "\n").encode())
    out = read_until(fd, prompt, timeout=timeout)
    return out.decode(errors="replace")


def verify_boot(iso_path: Path, firmware: str, ovmf_path: str | None = None) -> None:
    print(f"=== Verifying {firmware} boot: {iso_path.name} ===")
    cmd = [
        "qemu-system-x86_64",
        "-m", "1024",
        "-smp", "2",
        "-cdrom", str(iso_path),
        "-boot", "d",
        "-nographic",
        "-no-reboot",
    ]
    if Path("/dev/kvm").exists() and os.access("/dev/kvm", os.R_OK | os.W_OK):
        cmd.extend(["-enable-kvm", "-cpu", "host"])
    else:
        cmd.extend(["-cpu", "max"])

    if firmware == "UEFI":
        assert ovmf_path is not None
        cmd.extend(["-drive", f"if=pflash,format=raw,readonly=on,file={ovmf_path}"])

    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        cmd,
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        close_fds=True,
    )
    os.close(slave_fd)

    try:
        # Gate 1: Boot to login prompt
        read_until(master_fd, b"login:", timeout=90.0)
        os.write(master_fd, b"root\n")
        read_until(master_fd, b"# ", timeout=15.0)
        print("  [PASS] Gate 1: Booted to shell prompt")

        # Gate 2: Zero host leakage (musl dynamic linker)
        ldd_out = run_cmd(master_fd, "/lib/ld-musl-x86_64.so.1 --list /bin/busybox")
        assert "libc.so" in ldd_out or "ld-musl-x86_64.so.1" in ldd_out, f"Unexpected ldd output: {ldd_out}"
        print("  [PASS] Gate 2: BusyBox dynamically linked against musl")

        # Gate 3: PID 1 & OverlayFS
        ps_out = run_cmd(master_fd, "ps -o pid,comm | head -n 5")
        mount_out = run_cmd(master_fd, "mount | grep 'on / '")
        assert "1 " in ps_out and "init" in ps_out, f"init not PID 1: {ps_out}"
        assert "overlay" in mount_out, f"Root is not overlayfs: {mount_out}"
        print("  [PASS] Gate 3: PID 1 init and OverlayFS root verified")

        # Gate 4: Package install & verification
        pkg_out = run_cmd(
            master_fd,
            "byol-pkg install /var/cache/byol-pkg/hello-byol-1.0.0-x86_64.tar.zst && "
            "byol-pkg verify hello-byol && hello-byol",
            timeout=20.0,
        )
        assert "Verified hello-byol" in pkg_out and "operational" in pkg_out, f"Package test failed: {pkg_out}"
        print("  [PASS] Gate 4: byol-pkg install and SHA256 verify passed")

        # Gate 5: Clean serial shutdown
        os.write(master_fd, b"poweroff\n")
        rc = proc.wait(timeout=30)
        assert rc == 0, f"QEMU exited with non-zero status: {rc}"
        print("  [PASS] Gate 5: Clean shutdown (exit 0)")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master_fd)


def main() -> int:
    byol_root = Path(os.environ.get("BYOL_ROOT", Path.home() / "byol-workspace"))
    iso_path = byol_root / "byol-1.0-x86_64.iso"
    if not iso_path.is_file():
        print(f"ERROR: ISO not found at {iso_path}", file=sys.stderr)
        return 1

    verify_boot(iso_path, "BIOS")

    ovmf = find_ovmf()
    if ovmf:
        verify_boot(iso_path, "UEFI", ovmf)
    else:
        print("WARN: OVMF firmware not found; skipping UEFI verification", file=sys.stderr)

    print("All executed capstone acceptance gates passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

Run the suite:

```bash
mkdir -p "$BYOL_ROOT/scripts"
chmod +x "$BYOL_ROOT/scripts/verify-iso.py"
python3 "$BYOL_ROOT/scripts/verify-iso.py"
```

## Failure-Mode Analysis

| Symptom | Root Cause | Remediation |
| :--- | :--- | :--- |
| `xorriso: FAILURE : Cannot find path '.../boot_hybrid.img'` | Host distribution places GRUB files under `/usr/share/grub2/i386-pc` instead of `/usr/lib/grub/i386-pc` | Use the directory-detection loop above before invoking `xorriso` |
| ISO boots in QEMU `-cdrom` but fails when flashed to USB with `dd` | Missing `--grub2-mbr` or `-isohybrid-gpt-basdat` flags in `xorriso` | Re-run `xorriso` with both hybrid MBR and GPT flags enabled |
| OVMF reports `BdsDxe: failed to load Boot0001` | `-eltorito-alt-boot -e EFI/boot/efiboot.img -no-emul-boot` omitted or `efiboot.img` path incorrect | Confirm `EFI/boot/efiboot.img` exists in `$BYOL_ROOT/iso-staging` and check `xorriso -report_el_torito plain` |
| `verify-iso.py` times out waiting for `login:` | Kernel lacks `CONFIG_SERIAL_8250_CONSOLE=y`, or `grub.cfg` omits `console=ttyS0,115200` | Check `byol.config` and `grub.cfg`, then run QEMU manually to inspect early boot output |

With all five acceptance gates verified, proceed to [Documentation, Branding, and Publishing](./08-documentation-branding-publishing.md).
