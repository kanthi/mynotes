---
title: Display Managers and Session Management
---

# Display Managers and Session Management

A graphical Linux system must transition cleanly from kernel initialization and multi-user text consoles to an authenticated, hardware-accelerated user session without leaving root privileges attached to the compositor. Display managers, seat managers, PAM modules, and user-level service supervisors coordinate this handoff.

## From Boot Target to Seat Assignment

Under `systemd`, boot reaches `graphical.target`, which pulls in `display-manager.service` (typically a symlink to `gdm.service`, `sddm.service`, or `greetd.service`). Because `display-manager.service` conflicts with `getty@tty1.service` on the initial virtual terminal (or claims a dedicated VT such as `tty1` or `tty2`), the display manager launches a greeter interface rather than a login prompt.

Modern compositors do not run as `root` to open `/dev/dri/card0` or `/dev/input/event*`. Instead, a **seat manager** mediates device access:

* **`systemd-logind`:** Built into `systemd` (with `elogind` serving as its standalone equivalent on OpenRC/runit distributions). It tracks seats (`seat0`), sessions, and virtual terminals. When an authenticated user starts a compositor, the compositor calls `logind` over D-Bus (`TakeDevice` / `ReleaseDevice`) to obtain file descriptors for GPU and input devices. `logind` revokes those file descriptors automatically when switching VTs (`Ctrl+Alt+F3`).
* **`seatd`:** A minimal, D-Bus-free seat daemon (`libseat`) popular on Alpine, Void, and custom embedded or tiling distributions. Compositors built against `libseat` transparently support `seatd`, `systemd-logind`, and `elogind` without code changes.

> [!IMPORTANT]
> If a compositor fails to start from a TTY or display manager with `Permission denied` on `/dev/dri/card0`, verify that `systemd-logind` or `seatd` is running and that `libseat` is compiled into your compositor or `wlroots` build. Adding the user to `video` and `input` groups is a legacy workaround that bypasses VT-switching revocation and breaks multi-session isolation.

## PAM Authentication and Session Environment

Display managers delegate credential verification and environment setup to Pluggable Authentication Modules (`/etc/pam.d/<dm>`). A minimal PAM configuration for a Wayland display manager (`greetd`) looks like this:

```text
# /etc/pam.d/greetd
auth       required     pam_securetty.so
auth       substack     system-auth
auth       optional     pam_gnome_keyring.so
account    include      system-auth
password   include      system-auth
session    required     pam_loginuid.so
session    include      system-auth
session    optional     pam_systemd.so
session    optional     pam_gnome_keyring.so auto_start
```

Two modules are critical for desktop sessions:

1. **`pam_systemd.so` (or `pam_elogind.so`):** Registers the login session with `logind`, creates `$XDG_RUNTIME_DIR` (`/run/user/<uid>` with `0700` permissions), and starts the user's `systemd --user` instance.
2. **Keyring modules (`pam_gnome_keyring.so` / `pam_kwallet5.so`):** Unlock the user's secret store using the login password so browsers and SSH agents do not prompt twice.

## Session Discovery: `.desktop` Specifications

Display managers discover available desktop environments and window managers by scanning standardized directories:

* `/usr/share/wayland-sessions/*.desktop` for Wayland compositors
* `/usr/share/xsessions/*.desktop` for X11 sessions

Each file follows the FreeDesktop Desktop Entry specification:

```ini
# /usr/share/wayland-sessions/custom-sway.desktop
[Desktop Entry]
Name=Sway (Managed)
Comment=Tiling Wayland compositor managed by uwsm
Exec=uwsm start -- sway
TryExec=sway
Type=Application
DesktopNames=sway
```

`DesktopNames` populates `XDG_CURRENT_DESKTOP`, which `xdg-desktop-portal` later reads to select the matching portal backend (such as `xdg-desktop-portal-wlr` or `xdg-desktop-portal-gtk`). `TryExec` instructs the display manager to hide the entry if the binary is not installed in `$PATH`.

## Comparing Display Managers

Distributions choose a display manager based on toolkit footprint, Wayland maturity, and integration with the target desktop environment:

| Display Manager | Toolkit / Stack | Greeter Architecture | Best-Fit Distribution Role |
| :--- | :--- | :--- | :--- |
| **`greetd`** | Rust daemon + pluggable greeter (`tuigreet`, `regreet`, `gtkgreet`) | Runs graphical greeters inside an ephemeral Wayland compositor (`cage` or `sway`) | Minimal, tiling, or custom Wayland-first distributions |
| **`GDM`** | C / GTK / GNOME Shell | Launches a restricted `gnome-shell` Wayland session as the `gdm` user | GNOME distributions requiring tight `systemd --user` and lock-screen integration |
| **`SDDM`** | C++ / Qt6 | Supports native Wayland greeter mode via `kwin_wayland` or `weston` | KDE Plasma 6 distributions |
| **`LightDM`** | C / GObject + modular greeters | Historically X11-centric; Wayland greeter support depends on third-party greeters | Legacy X11 desktops (XFCE, MATE, i3) |

### Configuring `greetd` for a Wayland Distribution

`greetd` separates authentication from rendering. The daemon drops privileges to a dedicated `greeter` user, launches a minimal compositor (`cage`) hosting a GTK greeter (`regreet`) or terminal greeter (`tuigreet`), and replaces it with the user's chosen session upon authentication:

```toml
# /etc/greetd/config.toml
[terminal]
vt = 1

[default_session]
command = "tuigreet --time --remember --remember-session --sessions /usr/share/wayland-sessions:/usr/share/xsessions"
user = "greeter"
```

Running `tuigreet` avoids pulling GTK, Qt, or Mesa into the greeter environment, keeping minimal or server-derived images small while still discovering every `.desktop` session file.

## `systemd --user` and `uwsm` Session Supervision

Full desktop environments like GNOME and KDE Plasma launch their background daemons (`xdg-desktop-portal`, `pipewire`, `wireplumber`, notification daemons) as `systemd --user` units bound to `graphical-session.target`. Standalone compositors like Sway, Hyprland, or `labwc` historically spawned everything from a flat config file, creating three failure modes:

1. **Missing environment variables:** `WAYLAND_DISPLAY` and `XDG_CURRENT_DESKTOP` are created *after* the compositor starts, so `systemd --user` services (including D-Bus-activated portals) lack them unless explicitly imported.
2. **Zombie processes on logout:** Background daemons spawned by the compositor survive after the compositor exits or crashes, breaking subsequent logins.
3. **Uncontrolled cgroups:** Applications run in a single flat scope rather than isolated `app-*.scope` cgroups, preventing OOM killers (`systemd-oomd`) from targeting a runaway browser tab instead of the compositor.

In 2025–2026 distributions, **Universal Wayland Session Manager (`uwsm`)** solves this for standalone compositors. Wrapping the compositor launch with `uwsm start -- sway` splits initialization into `wayland-wm-env@sway.service`, exports `WAYLAND_DISPLAY` and `DISPLAY` into `systemd --user` and D-Bus (`dbus-update-activation-environment`), activates `graphical-session.target`, and tears down every child unit cleanly when the compositor exits.

## Verifying Session Health

Inspect a running graphical session to confirm proper `logind` registration, D-Bus activation, and `systemd --user` isolation:

```bash
# Check active graphical sessions and their seat/type
loginctl list-sessions

# Inspect environment propagated to systemd --user services
systemctl --user show-environment | grep -E 'WAYLAND_DISPLAY|DISPLAY|XDG_CURRENT_DESKTOP|XDG_RUNTIME_DIR'

# Verify graphical-session.target and portal/audio services are active
systemctl --user status graphical-session.target pipewire.service xdg-desktop-portal.service

# View cgroup hierarchy separating the compositor from launched applications
systemd-cgls /user.slice/user-"$(id -u)".slice/user@"$(id -u)".service
```

> [!TIP]
> If applications take 25 seconds to launch after logging in, check whether `DBUS_SESSION_BUS_ADDRESS` and `WAYLAND_DISPLAY` are present in `systemctl --user show-environment`. A missing `WAYLAND_DISPLAY` causes GTK and Qt apps to block waiting for `xdg-desktop-portal` D-Bus activation to time out.
