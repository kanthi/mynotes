---
title: 'Wayland, PipeWire, and XDG Portals: The Modern Minimal Desktop Stack'
---

# Wayland, PipeWire, and XDG Portals: The Modern Minimal Desktop Stack

The legacy X11 display architecture places a monolithic, often root-privileged `Xorg` server between applications and hardware, exposing every client to global keylogging, unrestricted screen scraping, and synthetic input injection. A modern minimal Linux desktop replaces that shared bus with three cleanly separated layers: a **Wayland compositor** that isolates clients and drives DRM/KMS directly, a **session hardware broker** (`seatd` or `systemd-logind`) that grants unprivileged access to GPUs and input devices, and **PipeWire with `xdg-desktop-portal`** to mediate audio, video, and cross-sandbox permissions.

![Modern Wayland-native desktop stack connecting unprivileged clients to a Wayland compositor, seatd or logind hardware broker, PipeWire with WirePlumber media graph, and xdg-desktop-portal permissions](../../images/diagram-wayland-pipewire-portals.svg)

## Wayland Compositor Architecture

In Wayland, the display server, window manager, and compositor are unified into a single process (such as Sway, Hyprland, Labwc, GNOME Mutter, or KDE KWin). Clients render into private shared-memory (`wl_shm`) or GPU DMA-BUF (`zwp_linux_dmabuf_v1`) buffers and notify the compositor over a Unix domain socket at `${XDG_RUNTIME_DIR}/${WAYLAND_DISPLAY}`.

Because the compositor owns the scene graph:
- **Client Isolation**: Applications cannot read other windows' pixel buffers or intercept global keystrokes unless explicitly permitted.
- **Tearing-Free Presentation**: Frame presentation synchronizes directly with kernel DRM/KMS vertical blanking (`vblank`) and explicit sync (`linux-drm-syncobj-v1`).
- **Zero-Copy Buffer Sharing**: Hardware-accelerated clients pass DMA-BUF file descriptors directly to the compositor, which scans them out to the display controller without copying pixels through system RAM.

## Hardware Privilege Brokering: `seatd` vs. `systemd-logind`

A Wayland compositor needs open file descriptors to `/dev/dri/card0` (DRM master for modesetting) and `/dev/input/event*` (`libinput` keyboard/pointer events). Running the compositor as `root` or `setuid` is unnecessary when a **seat manager** brokers those descriptors over D-Bus or a Unix socket:

| Seat Broker | Init Dependency | Socket / Transport | Best Fit |
| :--- | :--- | :--- | :--- |
| **`systemd-logind`** | `systemd` (or `elogind` on OpenRC) | D-Bus (`org.freedesktop.login1`) | Standard desktop and `systemd`-based distros |
| **`seatd`** | Init-agnostic (runit, s6, OpenRC, systemd) | `/run/seatd.sock` via `libseat` | Minimalist, Alpine/musl, embedded kiosks |

Both brokers implement `libseat` (`wlroots`-based compositors link `libseat` directly), allowing the compositor to drop root privileges completely while still switching virtual terminals (`VT1`–`VT7`) and revoking device access when switching sessions.

```bash
# Minimal seatd setup on an init-agnostic distribution
sudo groupadd -r seat
sudo usermod -aG seat,video,input alice

# Start seatd daemon (or enable via systemd/OpenRC/runit)
sudo seatd -g seat &
```

## PipeWire and WirePlumber: The Unified Media Graph

PipeWire replaces both PulseAudio (desktop audio) and JACK (pro-audio low-latency routing) while also serving as the transport for Wayland screen casting and `libcamera` video streams. It operates as an unprivileged user daemon communicating over `${XDG_RUNTIME_DIR}/pipewire-0`.

**WirePlumber** runs alongside PipeWire as the session and policy manager. While PipeWire moves audio/video buffers through a real-time lock-free ringbuffer graph, WirePlumber decides *which* nodes connect to *which* sinks, handles Bluetooth A2DP/HFP profile switching, and restores per-application volume levels.

For screen sharing, the compositor exports its frame buffer as a DMA-BUF stream into PipeWire; the receiving browser or recording tool consumes that PipeWire node without ever gaining direct access to the display server.

```bash
# Inspect active PipeWire nodes, streams, and WirePlumber routing state
wpctl status

# Verify PipeWire compatibility layers (PulseAudio and JACK sockets)
pactl info | grep "Server Name"
```

## `xdg-desktop-portal`: Mediated Permissions over D-Bus

Because Wayland clients cannot open arbitrary screen captures or bypass sandbox boundaries (`Flatpak`, `bubblewrap`), privileged desktop interactions are routed through **`xdg-desktop-portal`** over the D-Bus session bus:

1. An application invokes `org.freedesktop.portal.ScreenCast` or `org.freedesktop.portal.FileChooser` on D-Bus.
2. `xdg-desktop-portal` delegates the request to a compositor-specific backend (`xdg-desktop-portal-wlr`, `xdg-desktop-portal-hyprland`, `xdg-desktop-portal-gtk`, or `xdg-desktop-portal-kde`).
3. The backend displays a native, trusted UI prompt asking the user to select a monitor, window, or file.
4. Only after user consent does the portal return a scoped PipeWire node ID or an open file descriptor to the requesting application.

### Minimal Working Session Startup

When assembling a minimal Wayland desktop without a heavy display manager, the compositor must export `WAYLAND_DISPLAY` and `XDG_CURRENT_DESKTOP` into the D-Bus and `systemd --user` activation environments *before* `xdg-desktop-portal` or PipeWire starts:

```bash
#!/bin/sh
# ~/.config/wayland/start-session.sh

export XDG_SESSION_TYPE=wayland
export XDG_CURRENT_DESKTOP=sway

# Ensure a D-Bus session bus exists if not launched by systemd/PAM
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ]; then
    exec dbus-run-session -- "$0" "$@"
fi

exec sway
```

Inside the compositor configuration (for example, `~/.config/sway/config`), propagate environment variables to user services and restart portals so they bind to the active Wayland socket:

```text
exec systemctl --user import-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP
exec dbus-update-activation-environment --systemd WAYLAND_DISPLAY XDG_CURRENT_DESKTOP
exec systemctl --user restart xdg-desktop-portal.service xdg-desktop-portal-wlr.service
```

> [!TIP]
> On distributions using `xdg-desktop-portal` 1.18+, configure `/etc/xdg/xdg-desktop-portal/portals.conf` (or `~/.config/xdg-desktop-portal/portals.conf`) to explicitly map each interface to the intended backend:
> ```ini
> [preferred]
> default=gtk
> org.freedesktop.impl.portal.ScreenCast=wlr
> org.freedesktop.impl.portal.Screenshot=wlr
> ```
> Without an explicit `portals.conf`, having multiple backends installed causes non-deterministic portal selection or silent failures.

## Failure-Mode Analysis

- **`EACCES` on `/dev/dri/card0` or `/dev/input/event*`**: If the compositor fails at startup with `Failed to open any DRM device` or `libseat: No backend was able to open a seat`, check that either `systemd-logind` (`pam_systemd.so` in PAM) is active for the login TTY or `seatd` is running and the user belongs to the `seat` group.
- **Black Screen or Hanging Screen Share in Browsers**: Almost always caused by `xdg-desktop-portal` starting via D-Bus activation *before* `WAYLAND_DISPLAY` was imported into `dbus-update-activation-environment`, or by missing `pipewire` / `wireplumber` user services. Check `systemctl --user status xdg-desktop-portal xdg-desktop-portal-wlr pipewire wireplumber`.
- **Audio Crackling and PipeWire XRUNs**: PipeWire threads require real-time scheduling priority (`SCHED_FIFO` / `SCHED_RR`) to meet low-latency audio deadlines. If `rtkit-daemon` is not installed or PAM `limits.conf` lacks `@audio - rtprio 95` and `@audio - memlock unlimited`, PipeWire falls back to normal CFS scheduling and drops frames under CPU load.
- **Legacy X11 Applications Failing to Launch**: Applications that have not migrated to native Wayland require `Xwayland` (`xwayland` binary) enabled in the compositor. When `Xwayland` is omitted for a pure Wayland build, set `GDK_BACKEND=wayland`, `QT_QPA_PLATFORM=wayland`, and `MOZ_ENABLE_WAYLAND=1` globally so dual-backend toolkits do not probe for an X11 `DISPLAY` socket.

## Related Chapters

- [Essential Components](../01-anatomy-of-a-linux-system/03-essential-components.md)
- [Deep Dive: systemd](../05-system-initialization/02-deep-dive-systemd.md)
- [s6 and runit Minimalist Init](../05-system-initialization/04-s6-and-runit-minimalist-init.md)
