---
title: Building a Minimal Desktop from Source Components
---

# Building a Minimal Desktop from Source Components

Building a graphical environment from source on a custom Linux distribution exposes every boundary between the kernel, GPU drivers, input stack, and Wayland compositor. Instead of compiling hundreds of GNOME or KDE packages, a minimal Wayland desktop built around `wlroots`, `seatd`, `labwc` (stacking) or `sway` (tiling), and `foot` (terminal) requires roughly a dozen core Meson builds on top of Mesa and `libinput`.

## Dependency Stack and Kernel Prerequisites

Before compiling user-space graphics libraries, verify that the target kernel configuration (see [Kernel Configuration and `.config`](../02-understanding-the-linux-kernel/03-kernel-configuration-and-dotconfig.md)) enables DRM, KMS, and `evdev`:

```text
Kernel (.config)
├── CONFIG_DRM=y
├── CONFIG_DRM_FBDEV_EMULATION=y
├── CONFIG_DRM_SIMPLEDRM=y         # Early framebuffer / UEFI GOP fallback
├── CONFIG_DRM_AMDGPU / I915 / XE  # Hardware GPU driver
├── CONFIG_INPUT_EVDEV=y
└── CONFIG_TMPFS_POSIX_ACL=y       # Required for /run/user/<uid> ACLs
```

User-space components build in strict bottom-up order:

1. **System & Graphics Primitives:** `udev` (`systemd-udev` or `eudev`), `libdrm`, `mesa` (providing `gbm`, `egl`, `glesv2`, and Vulkan ICDs), `pixman`, `libxkbcommon`, `xkeyboard-config`, `libinput`.
2. **Wayland Core:** `wayland` (client/server libraries and `wayland-scanner`), `wayland-protocols`.
3. **Seat Mediation:** `seatd` (provides `libseat` and the `seatd` daemon).
4. **Compositor Library & Shell:** `wlroots` (0.18/0.19), `labwc` (or `sway` + `json-c` + `pcre2`), `foot` (terminal emulator) + `fcft` + `tllist`.
5. **Runtime Plumbing:** `dbus` (or `dbus-broker`), `fontconfig`, `freetype`, `dejavu-fonts` or `noto-fonts`.

> [!NOTE]
> `xkeyboard-config` is a runtime-critical data package even without an X11 server. `libxkbcommon` reads XKB keymap definitions from `/usr/share/X11/xkb` (or `/usr/share/xkeyboard-config-2`); if missing, every Wayland compositor fails at startup with `xkb_keymap_new_from_names failed`.

## Building the Core Stack with Meson and Ninja

Assume a clean staging prefix (`/usr`) or isolated sysroot (`DESTDIR=/mnt/target`) and standard `PKG_CONFIG_PATH` configuration (see [Build Systems: Autotools, Meson, and CMake](../07-package-build-pipeline/02-build-systems-autotools-meson-cmake.md)).

### 1. Wayland and Wayland Protocols

`wayland` provides both the C libraries and `wayland-scanner`, which generates C header/glue code from XML protocol definitions during downstream builds.

```bash
# Build wayland
meson setup build-wayland wayland-1.23.0 \
  --prefix=/usr \
  --buildtype=release \
  -Ddocumentation=false \
  -Dtests=false
ninja -C build-wayland
DESTDIR=/mnt/target ninja -C build-wayland install

# Build wayland-protocols (architecture-independent XML)
meson setup build-protocols wayland-protocols-1.41 \
  --prefix=/usr \
  -Dtests=false
ninja -C build-protocols
DESTDIR=/mnt/target ninja -C build-protocols install
```

### 2. Seat Mediation with `seatd`

Compiling `seatd` with both `libseat-builtin=enabled` and `libseat-seatd=enabled` allows the compositor to talk to `seatd` (or fall back to `systemd-logind` if `libseat-logind=systemd` is enabled).

```bash
meson setup build-seatd seatd-0.9.1 \
  --prefix=/usr \
  --buildtype=release \
  -Dlibseat-seatd=enabled \
  -Dlibseat-builtin=enabled \
  -Dserver=enabled \
  -Dman-pages=disabled
ninja -C build-seatd
DESTDIR=/mnt/target ninja -C build-seatd install
```

### 3. `wlroots` (Compositor Framework)

`wlroots` abstracts DRM/KMS modesetting, `libinput` event handling, `pixman`/GLES2/Vulkan rendering, and `wayland-protocols` implementations. Disable `xwayland` initially if targeting a pure Wayland appliance, or set `-Dxwayland=enabled` once `xorg-server` (`-Dxwayland=true`) and `libxcb` are built.

```bash
meson setup build-wlroots wlroots-0.18.2 \
  --prefix=/usr \
  --buildtype=release \
  -Dbackends=drm,libinput \
  -Drenderers=gles2,vulkan \
  -Dxwayland=disabled \
  -Dexamples=false
ninja -C build-wlroots
DESTDIR=/mnt/target ninja -C build-wlroots install
```

### 4. Compositor (`labwc`) and Terminal (`foot`)

`labwc` provides a lightweight Openbox-style stacking compositor on `wlroots` with minimal extra dependencies (`cairo`, `pango`, `libxml2`, `glib`), while `foot` provides a fast, zero-toolkit Wayland terminal emulator.

```bash
# Build labwc
meson setup build-labwc labwc-0.8.3 \
  --prefix=/usr \
  --buildtype=release \
  -Dxwayland=disabled
ninja -C build-labwc
DESTDIR=/mnt/target ninja -C build-labwc install

# Build foot (after tllist and fcft)
meson setup build-foot foot-1.20.2 \
  --prefix=/usr \
  --buildtype=release \
  -Dterminfo=enabled \
  -Ddocs=disabled
ninja -C build-foot
DESTDIR=/mnt/target ninja -C build-foot install
```

## Assembling and Launching the Runtime Environment

On a freshly booted minimal root filesystem without a display manager, prepare the seat daemon, `XDG_RUNTIME_DIR`, and font cache before invoking the compositor:

```bash
# 1. Populate fontconfig cache (as root, once after install)
fc-cache -fv

# 2. Create the seat group and start seatd (if not using systemd-logind)
groupadd -f seat
usermod -aG seat builder
seatd -g seat &

# 3. As the unprivileged user on tty1, initialize XDG_RUNTIME_DIR and launch labwc
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
mkdir -p "$XDG_RUNTIME_DIR"
chmod 0700 "$XDG_RUNTIME_DIR"

# Configure a minimal menu/keybind so Super+Return opens foot
mkdir -p ~/.config/labwc
cat <<'EOF' > ~/.config/labwc/rc.xml
<?xml version="1.0"?>
<labwc_config>
  <keyboard>
    <default />
    <keybind key="W-Return">
      <action name="Execute" command="foot" />
    </keybind>
  </keyboard>
</labwc_config>
EOF

exec dbus-run-session labwc
```

Once `labwc` renders, press `Super+Enter` (`W-Return`) to launch `foot`, then verify hardware acceleration and active outputs:

```bash
# Confirm Mesa hardware driver (not llvmpipe software fallback)
eglinfo -B | grep -E 'OpenGL renderer|EGL vendor'

# Check active Wayland display and compositor process
echo "WAYLAND_DISPLAY=$WAYLAND_DISPLAY"
ps -eo pid,uid,comm | grep -E 'labwc|seatd|foot'
```

## Common Failure Modes

* **Software rendering fallback (`llvmpipe`):** If `eglinfo` reports `llvmpipe`, Mesa could not load the hardware DRI driver (`radeonsi_dri.so`, `iris_dri.so`) or kernel firmware is missing (`/lib/firmware/amdgpu/*` or `/lib/firmware/i915/*`). Check `dmesg | grep -iE 'drm|firmware|amdgpu|i915'`.
* **`libseat` failed to open seat:** Occurs when `seatd` is not running, the user is not in the `seat` group, or `systemd-logind` is masked while `libseat` tries the `logind` backend first. Force the backend during debugging with `LIBSEAT_BACKEND=seatd labwc -d`.
* **Blank terminal or missing glyphs:** `foot` and `pango` rely on `fontconfig` having at least one installed monospace font and a populated `/var/cache/fontconfig`. Run `fc-match monospace` to verify a real `.ttf`/`.otf` path resolves.
* **No keyboard or pointer input:** `udev` must be running and `/dev/input/event*` nodes must exist before `libinput` enumerates devices. In initramfs-only or minimal `devtmpfs` setups without `udevd`, `libinput` ignores devices lacking `ID_INPUT=1` udev tags.
