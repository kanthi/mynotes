---
title: 'Wayland, PipeWire, and XDG Portals: The Modern Minimal Desktop Stack'
---

# Wayland, PipeWire, and XDG Portals: The Modern Minimal Desktop Stack

In [Chapter 8.1](../08-desktop-environments/01-x11-vs-wayland.md) and [Chapter 8.4](../08-desktop-environments/04-building-minimal-desktop-from-source.md), we saw how **Wayland** replaces the monolithic `Xorg` server with a compositor speaking directly to kernel DRM/KMS. Turning a bare Wayland compositor into a fully functional, secure desktop—with unprivileged GPU/input access, unified low-latency audio/video routing, screen sharing, and sandboxed file pickers—requires three supporting subsystems: **seat management (`seatd` or `systemd-logind`)**, **PipeWire + WirePlumber**, and **`xdg-desktop-portal`**.

![Modern Wayland-native desktop stack connecting unprivileged clients to a Wayland compositor, seatd or logind hardware broker, PipeWire with WirePlumber media graph, and xdg-desktop-portal permissions](../../images/diagram-wayland-pipewire-portals.svg)

## Layer 1: Seat Management (`seatd` vs. `systemd-logind`)

A Wayland compositor does not—and should not—run as `root`. Yet opening `/dev/dri/card0` (to set display modes via KMS) and `/dev/input/event*` (to read keyboard/mouse events via `libinput`) requires privileged file descriptors, plus a coordinator that revokes access when the user switches virtual terminals (`Ctrl+Alt+F2`).

That coordinator is the **seat daemon**, accessed uniformly by compositors through **`libseat`**:

| Seat Backend | Init Compatibility | Footprint & Dependencies | Best Fit |
| :--- | :--- | :--- | :--- |
| **`seatd`** | Any (`OpenRC`, `runit`, `s6`, `systemd`) | Tiny single-purpose C daemon (~150 KB) | Minimal/musl distributions (Alpine, Void, BYOL Capstone) |
| **`systemd-logind`** | `systemd` (or `elogind` shim) | Part of `systemd`, integrated with D-Bus & PAM | Full-featured desktop distros (Debian, Fedora, Arch) |

### Configuring `seatd` on a Minimal Distribution

```bash
# 1. Create the 'seat' group and add the desktop user
sudo groupadd -f seat
sudo usermod -aG seat byoluser

# 2. Start seatd daemon (via OpenRC/runit/systemd, or directly for testing)
sudo seatd -g seat &

# 3. Launch a wlroots compositor (e.g., sway or cage) using libseat
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
mkdir -p "$XDG_RUNTIME_DIR" && chmod 0700 "$XDG_RUNTIME_DIR"
seatd-launch sway
```

> [!NOTE]
> `seatd-launch` spawns a temporary private `seatd` instance for a single session if no system-wide `seatd` service is running—invaluable for rescue images or testing a freshly built desktop stack from a TTY.

## Layer 2: D-Bus User Session, PipeWire, and WirePlumber

Legacy Linux audio fragmented across **ALSA** (hardware), **PulseAudio** (desktop mixing), **JACK** (pro-audio low-latency routing), and **V4L2** (webcams). **PipeWire** unifies all four into a single zero-copy multimedia graph using shared memory (`memfd`) and GPU `DMA-BUF` descriptors, while **WirePlumber** acts as its Lua-scriptable policy and session manager.

### Why PipeWire Is Mandatory on Wayland

Under X11, OBS Studio or a browser could scrape pixels straight from the X server. Under Wayland, clients cannot read each other's surfaces. Instead, the compositor hands the screen frame as a `DMA-BUF` stream into **PipeWire**, and PipeWire streams it directly to the authorized client without copying pixels through CPU memory.

### Minimal Session Startup Script (No `systemd --user` Required)

On `systemd` distributions, `pipewire.socket`, `wireplumber.service`, and `xdg-desktop-portal.service` start as user units. On minimal `OpenRC`, `runit`, or BusyBox systems, start a **`dbus-run-session`** wrapper from your compositor's startup script (`~/.config/sway/config` or `/usr/local/bin/start-byol-desktop`):

```bash
#!/bin/sh
# /usr/local/bin/start-byol-desktop — Wayland + PipeWire + Portals without systemd --user
set -eu

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
mkdir -p "$XDG_RUNTIME_DIR" && chmod 0700 "$XDG_RUNTIME_DIR"

export XDG_CURRENT_DESKTOP=sway
export XDG_SESSION_TYPE=wayland
export MOZ_ENABLE_WAYLAND=1

exec dbus-run-session -- sh -c '
    pipewire &
    pipewire-pulse &
    wireplumber &
    exec sway
'
```

## Layer 3: `xdg-desktop-portal` Permission Mediation

**`xdg-desktop-portal`** sits on the user D-Bus session (`org.freedesktop.portal.Desktop`) and exposes safe, user-prompted APIs to both native Wayland apps and Flatpak/containerized sandboxes:

- **`ScreenCast` & `Screenshot`:** Delegated to a compositor-specific backend (`xdg-desktop-portal-wlr` for `wlroots`/Sway, `xdg-desktop-portal-gnome` for Mutter, `xdg-desktop-portal-kde` for KWin).
- **`FileChooser` & `Settings`:** Delegated to a toolkit backend (`xdg-desktop-portal-gtk` or `xdg-desktop-portal-termfilechooser`).

Modern `xdg-desktop-portal` (>= 1.17) requires explicit backend routing in `/etc/xdg/xdg-desktop-portal/portals.conf` or `~/.config/xdg-desktop-portal/portals.conf`:

```ini
# /etc/xdg/xdg-desktop-portal/sway-portals.conf
[preferred]
default=gtk
org.freedesktop.impl.portal.ScreenCast=wlr
org.freedesktop.impl.portal.Screenshot=wlr
```

> [!WARNING]
> If `XDG_CURRENT_DESKTOP` is unset or `dbus-update-activation-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP` is omitted after the compositor starts, `xdg-desktop-portal-wlr` will fail to find `$WAYLAND_DISPLAY` and screen sharing in browsers (Firefox/Chromium) will silently hang.

Ensure your Sway config pushes the Wayland environment into D-Bus right at startup:

```ini
# Inside /etc/sway/config
exec dbus-update-activation-environment --systemd WAYLAND_DISPLAY XDG_CURRENT_DESKTOP
exec /usr/libexec/xdg-desktop-portal -r &
exec /usr/libexec/xdg-desktop-portal-wlr -r &
```

## Hands-On Lab: Inspect and Debug the Wayland, PipeWire, and Portal Stack

Run these commands inside an active Wayland session (or adapt them in a nested `sway`/`weston` test session) to verify every layer of the stack:

```bash
# 1. Verify Wayland socket and libseat / seatd status
echo "WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-unset} XDG_SESSION_TYPE=${XDG_SESSION_TYPE:-unset}"
ls -la "${XDG_RUNTIME_DIR}/${WAYLAND_DISPLAY:-wayland-0}"
pgrep -a 'seatd|sway|dbus' || true

# 2. Inspect PipeWire audio/video graph, sample rates, and active streams
wpctl status
pw-top -b -n 1 | head -n 20

# 3. Verify PipeWire JSON graph nodes (audio sinks + video/screencast nodes)
pw-dump | python3 -c '
import json, sys
nodes = [o for o in json.load(sys.stdin) if o.get("type") == "PipeWire:Interface:Node"]
for n in nodes:
    p = n.get("info", {}).get("props", {})
    print(f"{n[\"id\"]:>4}  {p.get(\"media.class\", \"-\"):<24} {p.get(\"node.name\", \"-\")}")
'

# 4. Verify xdg-desktop-portal D-Bus registration and active ScreenCast interface
busctl --user list | grep -E 'freedesktop\.portal|pipewire'
busctl --user introspect org.freedesktop.portal.Desktop \
    /org/freedesktop/portal/desktop org.freedesktop.portal.ScreenCast | head -n 15
```

### Rapid Troubleshooting Reference

| Symptom | Most Likely Culprit | Fix |
| :--- | :--- | :--- |
| Compositor exits with `failed to open /dev/dri/card0` | User not in `seat` group or `seatd` not running | `usermod -aG seat $USER` and start `seatd` |
| No audio in legacy apps (`aplay` / Firefox) | `pipewire-pulse` or `wireplumber` not running | Start `pipewire-pulse` + `wireplumber` in session script |
| Browser screen-share shows blank list or hangs | Missing `portals.conf` or `WAYLAND_DISPLAY` missing in D-Bus env | Run `dbus-update-activation-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP` and restart `xdg-desktop-portal-wlr` |
| Screencast captures black frames | Wrong `xdg-desktop-portal` backend picked first | Pin `org.freedesktop.impl.portal.ScreenCast=wlr` in `portals.conf` |
