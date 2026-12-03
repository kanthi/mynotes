---
title: Bootloader Configuration
---

# Bootloader Configuration

A modern x86_64 live ISO must boot reliably on both legacy BIOS (SeaBIOS, CSM) and UEFI (OVMF, bare-metal EFI) firmware without requiring manual firmware toggles. GRUB 2.12 achieves this via two independent boot artifacts placed inside `$BYOL_ROOT/iso-staging`: an El Torito `i386-pc` stage (`boot/grub/bios.img`) and a FAT16 EFI System Partition image (`EFI/boot/efiboot.img`) containing `/EFI/BOOT/BOOTX64.EFI`.

```text
Firmware Boot Path
  ├──► Legacy BIOS (SeaBIOS) ──► El Torito boot/grub/bios.img (i386-pc)
  │                                  │
  │                                  ▼
  └──► UEFI (OVMF) ────────────► EFI/boot/efiboot.img ──► /EFI/BOOT/BOOTX64.EFI (x86_64-efi)
                                     │
                                     ▼
                         Embedded early config locates /boot/grub/grub.cfg
                                     │
                                     ▼
                         Loads /boot/vmlinuz + /boot/initramfs.img
```

## Writing the Master `grub.cfg`

Both firmware paths converge on `$BYOL_ROOT/iso-staging/boot/grub/grub.cfg`. Enabling both `console` and `serial` terminals ensures the GRUB menu is interactive over QEMU's `-nographic` serial stdio as well as graphical VGA displays.

```bash
source "$BYOL_ROOT/env.sh"
mkdir -p "$BYOL_ROOT/iso-staging/boot/grub" "$BYOL_ROOT/iso-staging/EFI/boot"

cat <<'EOF' > "$BYOL_ROOT/iso-staging/boot/grub/grub.cfg"
serial --unit=0 --speed=115200 --word=8 --parity=no --stop=1
terminal_input console serial
terminal_output console serial

set timeout=3
set default=0

menuentry "BYOL Linux 1.0 (Live)" {
    linux /boot/vmlinuz console=tty0 console=ttyS0,115200 quiet
    initrd /boot/initramfs.img
}

menuentry "BYOL Linux 1.0 (Rescue Shell)" {
    linux /boot/vmlinuz console=tty0 console=ttyS0,115200 byol.rescue=1
    initrd /boot/initramfs.img
}
EOF
```

> [!TIP]
> Placing `console=ttyS0,115200` **after** `console=tty0` directs `/dev/console` (and therefore `/init` and `/sbin/init` output) to the serial port while still displaying kernel messages on VGA.

## Building the UEFI Boot Image (`efiboot.img`)

Use `grub-mkstandalone` to bundle all required `x86_64-efi` modules and an embedded bootstrap `grub.cfg` directly into `BOOTX64.EFI`. Because the standalone binary uses an internal `memdisk`, it can locate the ISO9660 volume by probing for `/boot/grub/grub.cfg` before handing control to the master menu.

First, create the embedded early configuration file:

```bash
cat <<'EOF' > "$BYOL_ROOT/build/grub-early.cfg"
search --no-floppy --set=root --file /boot/grub/grub.cfg
set prefix=($root)/boot/grub
configfile /boot/grub/grub.cfg
EOF
```

Generate `BOOTX64.EFI` and package it inside a 10 MB FAT16 ESP image using `mtools` (`mmd` and `mcopy`) so the entire step runs unprivileged without `mount -o loop`:

```bash
grub-mkstandalone \
  --format=x86_64-efi \
  --output="$BYOL_ROOT/build/BOOTX64.EFI" \
  --locales="" \
  --fonts="" \
  --modules="part_gpt part_msdos iso9660 fat ext2 normal boot linux configfile search search_fs_file search_label serial terminal" \
  "boot/grub/grub.cfg=$BYOL_ROOT/build/grub-early.cfg"

dd if=/dev/zero of="$BYOL_ROOT/iso-staging/EFI/boot/efiboot.img" bs=1M count=10
mkfs.vfat -F 16 -n "BYOL_EFI" "$BYOL_ROOT/iso-staging/EFI/boot/efiboot.img"

mmd -i "$BYOL_ROOT/iso-staging/EFI/boot/efiboot.img" ::/EFI ::/EFI/BOOT
mcopy -i "$BYOL_ROOT/iso-staging/EFI/boot/efiboot.img" "$BYOL_ROOT/build/BOOTX64.EFI" ::/EFI/BOOT/BOOTX64.EFI
```

> [!IMPORTANT]
> If `mmd` or `mcopy` is not installed on your host, install the `mtools` package (`dosfstools` + `mtools`) before continuing. Unprivileged `mtools` avoids `sudo` and prevents root-owned artifacts inside `$BYOL_ROOT`.

## Building the BIOS El Torito Boot Image (`bios.img`)

For legacy BIOS booting, `grub-mkstandalone` builds an `i386-pc` core image, which must be prepended with GRUB's `cdboot.img` El Torito bootstrap sector. Locate your host's GRUB `i386-pc` directory (`/usr/lib/grub/i386-pc` on Debian/Ubuntu/Arch, `/usr/share/grub2/i386-pc` on Fedora/openSUSE):

```bash
GRUB_PC_DIR=""
for d in /usr/lib/grub/i386-pc /usr/share/grub/i386-pc /usr/share/grub2/i386-pc; do
  if [ -d "$d" ]; then
    GRUB_PC_DIR="$d"
    break
  fi
done
[ -n "$GRUB_PC_DIR" ] || { echo "ERROR: GRUB i386-pc modules not found. Install grub-pc-bin / grub2-pc-modules."; exit 1; }

grub-mkstandalone \
  --format=i386-pc \
  --output="$BYOL_ROOT/build/core.img" \
  --install-modules="linux normal iso9660 biosdisk memdisk search search_fs_file tar ls configfile serial terminal part_msdos part_gpt" \
  --modules="linux normal iso9660 biosdisk search search_fs_file configfile serial terminal" \
  --locales="" \
  --fonts="" \
  "boot/grub/grub.cfg=$BYOL_ROOT/build/grub-early.cfg"

cat "$GRUB_PC_DIR/cdboot.img" "$BYOL_ROOT/build/core.img" > "$BYOL_ROOT/iso-staging/boot/grub/bios.img"
```

## Verifying Boot Artifacts

Confirm both boot images are non-empty and properly structured before mastering the ISO:

```bash
file "$BYOL_ROOT/build/BOOTX64.EFI"
mdir -i "$BYOL_ROOT/iso-staging/EFI/boot/efiboot.img" ::/EFI/BOOT
ls -lh "$BYOL_ROOT/iso-staging/boot/grub/bios.img" "$BYOL_ROOT/iso-staging/EFI/boot/efiboot.img"
```

`file "$BYOL_ROOT/build/BOOTX64.EFI"` must report `PE32+ executable (EFI application) x86-64`, and `mdir` must list `BOOTX64.EFI` inside `::/EFI/BOOT`.

## Failure-Mode Analysis

| Symptom | Root Cause | Remediation |
| :--- | :--- | :--- |
| UEFI drops to `grub>` prompt without showing menu | `search_fs_file` or `iso9660` module missing from `BOOTX64.EFI`, or `/boot/grub/grub.cfg` path typo | Verify `--modules` includes `iso9660 search search_fs_file configfile` and `grub-early.cfg` points to `/boot/grub/grub.cfg` |
| OVMF skips ISO and falls into UEFI Interactive Shell | `efiboot.img` lacks `/EFI/BOOT/BOOTX64.EFI` or was formatted without FAT16/FAT32 | Check `mdir -i efiboot.img ::/EFI/BOOT` and ensure `mkfs.vfat -F 16` succeeded |
| BIOS boot fails with `No bootable device` or hangs | `cdboot.img` was not prepended to `core.img` | Rebuild `bios.img` with `cat "$GRUB_PC_DIR/cdboot.img" core.img > bios.img` |
| GRUB menu invisible in `qemu-system-x86_64 -nographic` | Missing `serial` / `terminal_output serial` directives in `grub.cfg` | Add `serial --unit=0 --speed=115200` and `terminal_output console serial` at the top of `grub.cfg` |

Proceed to [ISO Creation and Testing](./07-iso-creation-and-testing.md) to compress `$SYSROOT`, master `byol-1.0-x86_64.iso`, and execute the automated QEMU verification suite.
