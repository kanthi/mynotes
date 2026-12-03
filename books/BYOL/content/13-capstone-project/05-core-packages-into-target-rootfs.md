---
title: Core Package Installation into Target RootFS
---

# Core Package Installation into Target RootFS

With the cross-toolchain in `$TOOLS` and `musl-libc` installed in `$SYSROOT`, the next stage populates `$SYSROOT` with the runtime filesystem hierarchy, dynamically linked BusyBox utilities, native `zstd`, the `byol-pkg` package manager, and the `init` configuration scripts that bring up the system after `switch_root`.

```text
$SYSROOT/
├── bin/          # Dynamically linked busybox + POSIX applets
├── sbin/         # init, getty, mdev, poweroff, reboot
├── lib/          # ld-musl-x86_64.so.1 -> /usr/lib/libc.so, kernel modules
├── usr/
│   ├── bin/      # zstd, byol-pkg, ldd -> /lib/ld-musl-x86_64.so.1
│   ├── lib/      # libc.so, libzstd.so
│   └── include/  # Linux UAPI + musl headers
├── etc/          # inittab, init.d/{rcS,rcK}, passwd, group, os-release, fstab
└── var/
    ├── lib/byol-pkg/installed/   # Installed package JSON manifests
    └── cache/byol-pkg/           # Local .tar.zst package archives
```

## Creating the Target Directory Hierarchy

Establish standard FHS directories and permissions inside `$SYSROOT` before installing target binaries. Setting sticky permissions (`1777`) on `/tmp` and `/var/tmp` and restricted permissions (`0700`) on `/root` ensures multi-user and daemon hygiene from first boot.

```bash
source "$BYOL_ROOT/env.sh"

mkdir -p "$SYSROOT"/{bin,sbin,etc/init.d,lib,usr/{bin,sbin,lib},var/{log,tmp,lib/byol-pkg/installed,cache/byol-pkg}}
mkdir -p "$SYSROOT"/{proc,sys,dev,tmp,run,root,home,mnt}

chmod 1777 "$SYSROOT/tmp" "$SYSROOT/var/tmp"
chmod 0700 "$SYSROOT/root"

# Provide ldd on the target via musl's dynamic linker
ln -sf /lib/ld-musl-x86_64.so.1 "$SYSROOT/usr/bin/ldd"
```

## Cross-Compiling Dynamic BusyBox (1.36.1)

Unlike the static BusyBox binary inside `initramfs.img`, the rootfs BusyBox must be dynamically linked against `musl-libc` so every core utility resolves `/lib/ld-musl-x86_64.so.1` and shares a single `libc.so` mapping in memory.

```bash
cd "$BYOL_ROOT/build"
tar -xf "$BYOL_ROOT/sources/busybox-1.36.1.tar.bz2"
mv busybox-1.36.1 busybox-rootfs
cd busybox-rootfs

make distclean
make ARCH=x86_64 CROSS_COMPILE="$TARGET-" defconfig

# Ensure dynamic linking and disable glibc-specific features
sed -i 's/^CONFIG_STATIC=y/# CONFIG_STATIC is not set/' .config
sed -i 's/^CONFIG_TC=y/# CONFIG_TC is not set/' .config
sed -i 's/^CONFIG_FEATURE_UTMP=y/# CONFIG_FEATURE_UTMP is not set/' .config
sed -i 's/^CONFIG_FEATURE_WTMP=y/# CONFIG_FEATURE_WTMP is not set/' .config
make ARCH=x86_64 CROSS_COMPILE="$TARGET-" oldconfig

make ARCH=x86_64 CROSS_COMPILE="$TARGET-"
make ARCH=x86_64 CROSS_COMPILE="$TARGET-" CONFIG_PREFIX="$SYSROOT" install
```

Verify the dynamic interpreter of `$SYSROOT/bin/busybox` using `$TARGET-readelf`:

```bash
"$TARGET-readelf" -l "$SYSROOT/bin/busybox" | grep 'program interpreter'
```

Expected output:

```text
      [Requesting program interpreter: /lib/ld-musl-x86_64.so.1]
```

> [!CAUTION]
> Never run the host's `/usr/bin/ldd` directly on cross-compiled `$SYSROOT` binaries. Host `ldd` may refuse foreign dynamic linkers or resolve libraries from `/lib/x86_64-linux-gnu`. Always inspect cross-compiled ELF files with `"$TARGET-readelf" -l` and `"$TARGET-readelf" -d`.

## Cross-Compiling zstd (1.5.6)

`byol-pkg` uses Zstandard (`.tar.zst`) archives for fast decompression on the live system. Download and cross-compile `zstd` 1.5.6 into `$SYSROOT/usr`:

```bash
cd "$BYOL_ROOT/sources"
wget -nc https://github.com/facebook/zstd/releases/download/v1.5.6/zstd-1.5.6.tar.gz

cd "$BYOL_ROOT/build"
tar -xf "$BYOL_ROOT/sources/zstd-1.5.6.tar.gz"
cd zstd-1.5.6

make \
  CC="$TARGET-gcc" \
  AR="$TARGET-ar" \
  RANLIB="$TARGET-ranlib" \
  PREFIX=/usr \
  -C lib libzstd.a libzstd.so

make \
  CC="$TARGET-gcc" \
  PREFIX=/usr \
  -C programs zstd

make PREFIX=/usr DESTDIR="$SYSROOT" -C lib install
make PREFIX=/usr DESTDIR="$SYSROOT" -C programs install
```

Verify `$SYSROOT/usr/bin/zstd` links exclusively against `libc.so`:

```bash
"$TARGET-readelf" -d "$SYSROOT/usr/bin/zstd" | grep NEEDED
```

## Implementing `byol-pkg`

`byol-pkg` is a lightweight POSIX shell package manager backed by `.tar.zst` archives and JSON metadata manifests stored in `/var/lib/byol-pkg/installed/<name>.json`. Every archive embeds a `.BYOL-MANIFEST.json` file containing the package name, version, architecture, and a `sha256` payload checksum or file list so `byol-pkg verify` can validate installed files on disk.

Install `byol-pkg` into `$SYSROOT/usr/bin/byol-pkg`:

```bash
cat <<'EOF' > "$SYSROOT/usr/bin/byol-pkg"
#!/bin/sh
set -eu

DB_DIR="${BYOL_PKG_DB:-/var/lib/byol-pkg/installed}"
ROOT_DIR="${BYOL_PKG_ROOT:-/}"

usage() {
  echo "Usage: byol-pkg {build <pkg_dir> <out_dir>|install <pkg.tar.zst>|verify <name>|list}" >&2
  exit 1
}

cmd_build() {
  src_dir="$1"
  out_dir="$2"
  [ -f "$src_dir/.BYOL-MANIFEST.json" ] || { echo "Missing .BYOL-MANIFEST.json in $src_dir" >&2; exit 1; }

  name="$(awk -F'"' '/"name"/{print $4; exit}' "$src_dir/.BYOL-MANIFEST.json")"
  ver="$(awk -F'"' '/"version"/{print $4; exit}' "$src_dir/.BYOL-MANIFEST.json")"
  arch="$(awk -F'"' '/"arch"/{print $4; exit}' "$src_dir/.BYOL-MANIFEST.json")"

  mkdir -p "$out_dir"
  (cd "$src_dir" && find . -type f ! -name '.BYOL-MANIFEST.json' ! -name '.BYOL-FILES.sha256' \
    | sed 's|^\./||' | sort | xargs -r sha256sum > .BYOL-FILES.sha256)

  out_file="$out_dir/${name}-${ver}-${arch}.tar.zst"
  tar -C "$src_dir" -cf - . | zstd -19 -q -o "$out_file"
  sha256sum "$out_file" > "${out_file}.sha256"
  echo "Built $out_file"
}

cmd_install() {
  pkg="$1"
  [ -f "$pkg" ] || { echo "Package not found: $pkg" >&2; exit 1; }

  if [ -f "${pkg}.sha256" ]; then
    (cd "$(dirname "$pkg")" && sha256sum -c "$(basename "${pkg}.sha256")")
  fi

  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  zstd -dc "$pkg" | tar -C "$tmp" -xf -

  [ -f "$tmp/.BYOL-MANIFEST.json" ] || { echo "Invalid package: missing .BYOL-MANIFEST.json" >&2; exit 1; }
  name="$(awk -F'"' '/"name"/{print $4; exit}' "$tmp/.BYOL-MANIFEST.json")"

  mkdir -p "$ROOT_DIR$DB_DIR"
  cp "$tmp/.BYOL-MANIFEST.json" "$ROOT_DIR$DB_DIR/${name}.json"
  if [ -f "$tmp/.BYOL-FILES.sha256" ]; then
    cp "$tmp/.BYOL-FILES.sha256" "$ROOT_DIR$DB_DIR/${name}.sha256"
  fi

  tar -C "$tmp" --exclude='./.BYOL-MANIFEST.json' --exclude='./.BYOL-FILES.sha256' -cf - . \
    | tar -C "$ROOT_DIR" -xpf -
  echo "Installed $name"
}

cmd_verify() {
  name="$1"
  manifest="$ROOT_DIR$DB_DIR/${name}.json"
  sums="$ROOT_DIR$DB_DIR/${name}.sha256"
  [ -f "$manifest" ] || { echo "Package not installed: $name" >&2; exit 1; }
  [ -f "$sums" ] || { echo "No checksum file for $name" >&2; exit 1; }
  (cd "$ROOT_DIR" && sha256sum -c "$sums")
  echo "Verified $name"
}

cmd_list() {
  mkdir -p "$ROOT_DIR$DB_DIR"
  for f in "$ROOT_DIR$DB_DIR"/*.json; do
    [ -f "$f" ] || continue
    name="$(awk -F'"' '/"name"/{print $4; exit}' "$f")"
    ver="$(awk -F'"' '/"version"/{print $4; exit}' "$f")"
    printf "%-20s %s\n" "$name" "$ver"
  done
}

[ $# -ge 1 ] || usage
case "$1" in
  build)   [ $# -eq 3 ] || usage; cmd_build "$2" "$3" ;;
  install) [ $# -eq 2 ] || usage; cmd_install "$2" ;;
  verify)  [ $# -eq 2 ] || usage; cmd_verify "$2" ;;
  list)    cmd_list ;;
  *)       usage ;;
esac
EOF

chmod 0755 "$SYSROOT/usr/bin/byol-pkg"
```

Stage a sample package (`hello-byol`) into `$SYSROOT/var/cache/byol-pkg/` using host `tar` and `zstd` so you can verify `byol-pkg install` and `byol-pkg verify` immediately inside the booted QEMU image:

```bash
PKG_STAGE="$BYOL_ROOT/build/hello-byol-stage"
rm -rf "$PKG_STAGE"
mkdir -p "$PKG_STAGE/usr/bin"

cat <<'EOF' > "$PKG_STAGE/usr/bin/hello-byol"
#!/bin/sh
echo "BYOL Linux 1.0 package runtime operational."
EOF
chmod 0755 "$PKG_STAGE/usr/bin/hello-byol"

cat <<'EOF' > "$PKG_STAGE/.BYOL-MANIFEST.json"
{
  "name": "hello-byol",
  "version": "1.0.0",
  "arch": "x86_64",
  "description": "Verification package for byol-pkg"
}
EOF

(cd "$PKG_STAGE" && find . -type f ! -name '.BYOL-MANIFEST.json' | sed 's|^\./||' | sort | xargs sha256sum > .BYOL-FILES.sha256)
tar -C "$PKG_STAGE" -cf - . | zstd -19 -q -o "$SYSROOT/var/cache/byol-pkg/hello-byol-1.0.0-x86_64.tar.zst"
(cd "$SYSROOT/var/cache/byol-pkg" && sha256sum hello-byol-1.0.0-x86_64.tar.zst > hello-byol-1.0.0-x86_64.tar.zst.sha256)
```

## Configuring Init, Accounts, and System Identity

BusyBox `init` reads `/etc/inittab` at boot. Configure `ttyS0` at `115200` baud for QEMU serial testing alongside `tty1` for VGA consoles, and provide clean startup (`rcS`) and shutdown (`rcK`) scripts.

```bash
cat <<'EOF' > "$SYSROOT/etc/inittab"
::sysinit:/etc/init.d/rcS
ttyS0::respawn:/sbin/getty -L ttyS0 115200 vt100
tty1::respawn:/sbin/getty 38400 tty1
::ctrlaltdel:/sbin/reboot
::shutdown:/etc/init.d/rcK
EOF

cat <<'EOF' > "$SYSROOT/etc/init.d/rcS"
#!/bin/sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin

mount -t proc proc /proc 2>/dev/null || true
mount -t sysfs sysfs /sys 2>/dev/null || true
mkdir -p /dev/pts /dev/shm /run
mount -t devpts devpts /dev/pts 2>/dev/null || true
mount -t tmpfs tmpfs /run 2>/dev/null || true

hostname -F /etc/hostname 2>/dev/null || hostname byol
ip link set lo up 2>/dev/null || ifconfig lo 127.0.0.1 up

# Populate dynamic device nodes via BusyBox mdev
echo /sbin/mdev > /proc/sys/kernel/hotplug 2>/dev/null || true
mdev -s

echo "Welcome to BYOL Linux 1.0 (x86_64-byol-linux-musl)"
EOF

cat <<'EOF' > "$SYSROOT/etc/init.d/rcK"
#!/bin/sh
echo "Syncing disks and unmounting filesystems..."
sync
umount -a -r 2>/dev/null || true
EOF

chmod 0755 "$SYSROOT/etc/init.d/rcS" "$SYSROOT/etc/init.d/rcK"
```

Create `/etc/hostname`, `/etc/hosts`, `/etc/os-release`, `/etc/fstab`, and minimal user/group databases (passwordless `root` for live ISO testing, or set a hashed password in `/etc/shadow`):

```bash
echo "byol" > "$SYSROOT/etc/hostname"

cat <<'EOF' > "$SYSROOT/etc/hosts"
127.0.0.1   localhost byol
::1         localhost byol
EOF

cat <<'EOF' > "$SYSROOT/etc/os-release"
NAME="BYOL Linux"
VERSION="1.0"
ID=byol
PRETTY_NAME="BYOL Linux 1.0 (x86_64-byol-linux-musl)"
HOME_URL="https://example.org/byol"
EOF

cat <<'EOF' > "$SYSROOT/etc/fstab"
proc     /proc     proc     defaults        0 0
sysfs    /sys      sysfs    defaults        0 0
devpts   /dev/pts  devpts   gid=5,mode=620  0 0
tmpfs    /run      tmpfs    defaults        0 0
EOF

cat <<'EOF' > "$SYSROOT/etc/passwd"
root:x:0:0:root:/root:/bin/sh
nobody:x:65534:65534:nobody:/nonexistent:/sbin/nologin
EOF

cat <<'EOF' > "$SYSROOT/etc/group"
root:x:0:
tty:x:5:
nogroup:x:65534:
EOF

cat <<'EOF' > "$SYSROOT/etc/shadow"
root::19800:0:99999:7:::
nobody:*:19800:0:99999:7:::
EOF
chmod 0640 "$SYSROOT/etc/shadow"
```

## Stripping Debug Symbols and Auditing `$SYSROOT`

Before compressing `$SYSROOT` into `rootfs.squashfs`, strip debug sections from userland binaries and shared libraries to reduce image size while preserving symbol tables needed by `musl`'s dynamic linker:

```bash
find "$SYSROOT"/{bin,sbin,usr/bin,usr/sbin} -type f -exec "$TARGET-strip" --strip-unneeded {} + 2>/dev/null || true
find "$SYSROOT"/usr/lib -name '*.so*' -type f -exec "$TARGET-strip" --strip-unneeded {} + 2>/dev/null || true

# Audit every dynamically linked ELF in $SYSROOT for zero host leakage
find "$SYSROOT"/{bin,sbin,usr/bin,usr/sbin} -type f -executable | while read -r bin; do
  interp="$("$TARGET-readelf" -l "$bin" 2>/dev/null | awk '/program interpreter/{print $NF}' | tr -d ']')"
  [ -z "$interp" ] || printf "%-45s %s\n" "$bin" "$interp"
done
```

Every dynamically linked executable must report `/lib/ld-musl-x86_64.so.1`.

## Failure-Mode Analysis

| Symptom | Root Cause | Remediation |
| :--- | :--- | :--- |
| Boot hangs silently after `switch_root` | `/etc/inittab` missing `ttyS0::respawn:/sbin/getty -L ttyS0 115200 vt100` | Add `ttyS0` entry to `$SYSROOT/etc/inittab` and verify kernel cmdline includes `console=ttyS0,115200` |
| `can't run '/etc/init.d/rcS': Permission denied` | `rcS` or `rcK` lacks executable bit | Run `chmod 0755 "$SYSROOT/etc/init.d/rcS" "$SYSROOT/etc/init.d/rcK"` |
| `sh: /usr/bin/zstd: not found` despite file existing | Binary linked against host `ld-linux-x86-64.so.2` instead of `/lib/ld-musl-x86_64.so.1` | Rebuild `zstd` with `CC="$TARGET-gcc"` and verify with `"$TARGET-readelf" -l` |
| `su` or `login` rejects `root` | Missing `/etc/passwd`, `/etc/group`, or mismatched `/etc/shadow` permissions | Verify `/etc/passwd` and `/etc/shadow` exist with valid `root` entries |

Proceed to [Bootloader Configuration](./06-bootloader-configuration.md) to configure GRUB 2.12 for both BIOS and UEFI firmware.
