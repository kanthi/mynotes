---
title: 'Troubleshooting: Desktop Environment Issues'
---

# Troubleshooting: Desktop Environment Issues

A Linux desktop session sits on top of four tightly coupled subsystems: kernel graphics (`drm`/`kms`), seat and session management (`systemd-logind` or `seatd`), a display server or compositor (Wayland or X11), and user-space IPC (`dbus-broker`, PipeWire, and XDG Desktop Portals). When a desktop fails to start, freezes for 25 seconds on application launch, or drops frames, the root cause almost always lives at the boundary between two of those layers rather than inside the desktop shell itself.

This chapter establishes a systematic triage workflow from a text TTY (`Ctrl+Alt+F3`) or SSH session, isolating hardware/kernel failures from PAM, D-Bus, portal, and compositor regressions.

## Triage from a Text TTY or SSH

When the graphical session hangs or loops back to the login prompt, switch to a virtual terminal (`Ctrl+Alt+F3`) or connect over SSH. Never troubleshoot a broken session by guessing at configuration files; inspect the live session state and journal first.

```bash
# 1. Check active seats, sessions, and whether the session is graphical
loginctl list-sessions
loginctl show-session "$XDG_SESSION_ID" -p Type -p State -p Active -p Desktop

# 2. Inspect display manager and user-session logs from the current boot
journalctl -b -u display-manager.service -n 100 --no-pager
journalctl -b --user -p warning..emerg --no-pager

# 3. Check for recent compositor, Xwayland, or portal crashes
coredumpctl list --since "-15m"
```

Verify that `XDG_RUNTIME_DIR` exists, points to `/run/user/<uid>`, and is owned by the user with mode `0700`. A missing or misowned `XDG_RUNTIME_DIR` prevents Wayland sockets (`wayland-0`), D-Bus user buses, and PipeWire sockets from being created.

```bash
id -u
ls -ld "/run/user/$(id -u)"
# Expected: drwx------ 12 alice alice 280 ... /run/user/1000
```

> [!IMPORTANT]
> If `/run/user/<uid>` does not exist after login, `pam_systemd.so` (or `pam_rundir`) failed to run in the PAM session stack. Check `/etc/pam.d/` for the active display manager (`gdm`, `sddm`, `greetd`, or `login`).

## Seat, Login Loop, and Display Manager Failures

A login loop—entering valid credentials, seeing the screen flash black, and returning to the greeter—indicates that the PAM authentication succeeded, the display manager spawned the session command, and the session exited immediately with a non-zero status.

### Seat Ownership and Device Access

Unprivileged compositors cannot open `/dev/dri/card*` or `/dev/input/event*` directly unless granted access by `systemd-logind` (via `libseat` or D-Bus `TakeDevice`) or `seatd`. If `udev` rules fail to tag the GPU or input nodes with `seat`, or if the user lacks a `logind` seat session, the compositor aborts on startup.

```bash
# Verify the seat has both graphics and input devices attached
loginctl seat-status seat0

# Inspect udev tags and ACLs on the primary DRM node
udevadm info -q property -n /dev/dri/card0 | grep -E 'ID_SEAT|TAGS'
getfacl /dev/dri/card0
```

Healthy `logind` sessions apply a POSIX ACL (`user:<username>:rw-`) to `/dev/dri/card0` when the session becomes active. If `getfacl` shows no user ACL and `seatd` is not running, the session is not bound to an active seat—commonly caused by launching a compositor from a non-login shell, a broken `pam_systemd.so` line, or a missing `CONFIG_DRM` / `uaccess` udev rule in custom distributions (see [Display Managers and Session Management](02-display-managers-and-session-management.md)).

### Isolating Greeter vs. Session Crashes

Bypass the display manager completely by starting the compositor or window manager directly from a clean TTY. This separates display-manager bugs (`gdm`, `sddm`, `greetd`) from compositor bugs.

```bash
# Test a Wayland compositor directly from TTY3 with protocol tracing
export XDG_SESSION_TYPE=wayland
export WAYLAND_DEBUG=1
sway -d 2> /tmp/sway-debug.log
```

If launching from the TTY succeeds while the display manager loops, inspect the `.desktop` session entry under `/usr/share/wayland-sessions/` or `/usr/share/xsessions/`. Common failures include:

- **Missing binary or non-executable wrapper**: The `Exec=` path in the `.desktop` file points to a wrapper script without `+x` or references a binary outside the greeter's `PATH`.
- **Stale lock or socket**: A crashed previous session left `/tmp/.X11-unix/X0` or stale environment variables in `~/.profile`.
- **Shell syntax error**: Display managers source `~/.profile` or `/etc/profile` before executing the session; an `exit` or syntax error in a shell startup script aborts the login before the compositor starts.

## DRM, KMS, and GPU Driver Failures

Modern Wayland compositors require Kernel Mode Setting (KMS) and GBM (Generic Buffer Management) or EGLStreams-free DMA-BUF support. When the kernel falls back to `efifb`, `vesafb`, or `simpledrm` without hardware acceleration, compositors either refuse to launch or render at single-digit frame rates via `llvmpipe`.

```bash
# Confirm which DRM driver is bound to each PCI display device
lspci -k -d ::03xx

# List DRM nodes and check active kernel drivers
ls -l /dev/dri/
for card in /sys/class/drm/card[0-9]; do
  echo "$card -> $(basename "$(readlink -f "$card/device/driver")")"
done

# Check renderer string (look for llvmpipe / softpipe fallback)
glxinfo -B 2>/dev/null || eglinfo -B 2>/dev/null | grep -E 'Device|Renderer|Vendor'
```

### Common GPU Failure Modes

| Symptom | Root Cause | Verification & Fix |
| :--- | :--- | :--- |
| Black screen after boot, `drm` errors in `dmesg` | Missing GPU firmware blobs (`/lib/firmware/amdgpu`, `i915`, `xe`) in rootfs or initramfs | `dmesg \| grep -iE 'firmware\|drm\|amdgpu\|i915'`; embed firmware in initramfs when using early KMS |
| Wayland compositor refuses to start on NVIDIA | `nvidia-drm.modeset=1` kernel parameter omitted | Check `/sys/module/nvidia_drm/parameters/modeset`; add `nvidia-drm.modeset=1 nvidia_drm.fbdev=1` to kernel cmdline |
| Severe flickering or out-of-order frames on NVIDIA/Wayland | Missing explicit synchronization (`linux-drm-syncobj-v1`) in older compositor or driver | Upgrade to NVIDIA 555+ and a compositor supporting explicit sync (wlroots 0.18+, Mutter 46.1+, KWin 6.1+) |
| `simpledrm` (`card0`) steals primary node from discrete GPU | `simpledrm` initializes before vendor module | Ensure vendor DRM module loads early in initramfs or compositor selects the hardware DRM device |

> [!WARNING]
> Adding `nomodeset` to the kernel command line disables Kernel Mode Setting globally. It is useful only for recovering a text console; every modern Wayland compositor and hardware-accelerated X11 driver will fail to start while `nomodeset` is active.

## Wayland, Xwayland, and Environment Propagation

Unlike X11, where applications read `$DISPLAY` and query the X server directly, Wayland sessions rely on environment variables (`WAYLAND_DISPLAY`, `XDG_CURRENT_DESKTOP`, `XDG_SESSION_TYPE`) synchronized into the `systemd --user` and `dbus` activation environments. If the compositor starts before exporting those variables to D-Bus, any service launched via D-Bus activation (file pickers, notification daemons, portals) starts without `WAYLAND_DISPLAY` and fails.

```bash
# Inspect what systemd --user and D-Bus currently see
systemctl --user show-environment | grep -E 'WAYLAND|DISPLAY|XDG_CURRENT_DESKTOP|XDG_SESSION_TYPE'

# Verify Wayland and Xwayland sockets exist in XDG_RUNTIME_DIR
ls -l "$XDG_RUNTIME_DIR"/wayland-* /tmp/.X11-unix/
```

Every minimal Wayland compositor configuration must propagate its environment immediately after startup:

```bash
dbus-update-activation-environment --systemd WAYLAND_DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_TYPE
```

### Xwayland and HiDPI Scaling Issues

Legacy X11 applications running inside a Wayland session require `Xwayland`. When X11 apps fail to open, render blurry at fractional scales (such as `1.5x`), or ignore keyboard input:

1. Confirm `DISPLAY` is set inside the Wayland session and `Xwayland` is running (`pgrep -a Xwayland`).
2. Check whether the compositor uses rootless Xwayland with native scaling or downscales X11 clients. On wlroots-based compositors, legacy X11 apps scale cleanly only when `xwayland` force-scale support or `xwayland-satellite` is configured; otherwise GTK/Qt apps should be forced onto native Wayland (`QT_QPA_PLATFORM=wayland`, `MOZ_ENABLE_WAYLAND=1`, `ELECTRON_OZONE_PLATFORM_HINT=wayland`).
3. Verify `xauth` or abstract socket permissions if `Cannot open display` appears after running `sudo` or `pkexec`; Wayland restricts X11/Wayland socket access to the owning UID unless explicitly forwarded.

## XDG Desktop Portals and PipeWire Failures

A 25-second freeze when launching Firefox, Chromium, VS Code, or GTK4 applications—followed by missing file dialogs or broken screen sharing—is the signature symptom of a D-Bus activation timeout (`org.freedesktop.portal.Desktop`).

### Diagnosing the 25-Second Freeze

D-Bus calls block for 25 seconds when a portal backend fails to register or crashes during activation.

```bash
# Check portal service status and recent errors
systemctl --user status xdg-desktop-portal.service
journalctl --user -u 'xdg-desktop-portal*' -n 50 --no-pager

# List available portal backends and verify XDG_CURRENT_DESKTOP matches a .portal file
ls -l /usr/share/xdg-desktop-portal/portals/
cat /usr/share/xdg-desktop-portal/portals.conf 2>/dev/null || true
```

In `xdg-desktop-portal` 1.18+, backend selection is governed by `/usr/share/xdg-desktop-portal/portals.conf` or `~/.config/xdg-desktop-portal/portals.conf` rather than arbitrary alphabetical fallback. If `XDG_CURRENT_DESKTOP` does not match an entry in `portals.conf` (common in custom window-manager spins), `xdg-desktop-portal` either loads no backend for `org.freedesktop.impl.portal.Screenshot` / `ScreenCast` or picks the wrong toolkit backend.

```ini
# Example: ~/.config/xdg-desktop-portal/portals.conf for a wlroots compositor
[preferred]
default=gtk
org.freedesktop.impl.portal.Screencast=wlr
org.freedesktop.impl.portal.Screenshot=wlr
```

### Screen Sharing and Audio Routing (PipeWire)

Wayland screen sharing depends on `xdg-desktop-portal-<backend>` negotiating DMA-BUF streams with `pipewire` and `wireplumber`.

```bash
# Verify PipeWire and WirePlumber user services are active
systemctl --user is-active pipewire.service pipewire-pulse.service wireplumber.service

# Inspect audio/video nodes and active streams
wpctl status
pw-top -b -n 1
```

If `wpctl status` hangs or returns `Could not connect to PipeWire`, confirm that `pipewire.socket` is active and `$XDG_RUNTIME_DIR/pipewire-0` exists. In minimal distributions without `systemd --user`, a session supervisor must start `dbus-daemon`, `pipewire`, `pipewire-pulse`, and `wireplumber` in order before launching portals.

## Input Devices, Fonts, and Locale Regressions

When keyboards, touchpads, or glyph rendering misbehave inside a running session, isolate kernel/libinput events from compositor keymaps and Fontconfig caches.

### Input and Keyboard Layout

```bash
# Test raw kernel/libinput events (run as root or member of input group from TTY)
libinput list-devices
libinput debug-events --show-keycodes

# Inside Wayland, verify XKB rules and active layout
localectl status
```

If `libinput debug-events` registers touches and keystrokes but the compositor ignores them, the compositor lacks seat access to `/dev/input/event*` or has an invalid `XKB_DEFAULT_LAYOUT` / missing `xkeyboard-config` data under `/usr/share/X11/xkb/`.

### Missing Glyphs, Broken Icons, and Locale Errors

Applications rendering tofu boxes (`□`), missing SVG icons, or crashing on non-ASCII filenames indicate incomplete Fontconfig, icon cache, or locale generation in the distribution rootfs (see [Theming, Fonts, and Localization](05-theming-fonts-and-localization.md)).

```bash
# Check which font resolves for generic families and emoji
fc-match sans-serif
fc-match monospace
fc-match emoji

# Rebuild font and GTK icon caches if packages installed files without triggers
fc-cache -rfv
gtk-update-icon-cache -f /usr/share/icons/hicolor

# Verify UTF-8 locale availability
locale
locale -a | grep -i utf
```

> [!TIP]
> In minimal distributions built from source, ensure `C.UTF-8` (or `en_US.UTF-8`) is generated and `LANG=C.UTF-8` is exported globally in `/etc/locale.conf`. Launching a modern GTK4 or Qt6 application under the legacy `C` (`POSIX`) locale frequently breaks Unicode path handling and clipboard serialization.

## Systematic Desktop Recovery Checklist

When building or debugging a desktop spin, verify the stack strictly bottom-up:

1. **Kernel & DRM**: `lspci -k -d ::03xx` shows the hardware driver (`amdgpu`, `i915`, `xe`, `nvidia`), not `simpledrm` or `efifb` alone, and `/dev/dri/card0` exists.
2. **Seat & PAM**: `loginctl show-session "$XDG_SESSION_ID"` reports `Active=yes` and `getfacl /dev/dri/card0` includes the user's ACL.
3. **Runtime & D-Bus**: `$XDG_RUNTIME_DIR` is `0700` owned by the user, and `systemctl --user show-environment` contains `WAYLAND_DISPLAY` and `XDG_CURRENT_DESKTOP`.
4. **Audio & Portals**: `wpctl status` lists sinks/sources without hanging, and `journalctl --user -u 'xdg-desktop-portal*'` shows clean backend initialization.
5. **Toolkit & Assets**: `fc-match sans-serif` resolves a real font, `locale` reports a UTF-8 locale, and `glxinfo -B` / `eglinfo -B` confirms hardware-accelerated rendering.
