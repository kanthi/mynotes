---
title: 'Popular DEs and WMs: GNOME, KDE Plasma, i3, sway'
---

# Popular DEs and WMs: GNOME, KDE Plasma, i3, sway

When curating packages for a Linux distribution, choosing a graphical user interface is an architectural decision about how much infrastructure the project will maintain. A full **Desktop Environment (DE)** ships a cohesive suite of compositor, shell, settings daemon, authentication agent, and portal backend. A standalone **Window Manager (WM)** or **tiling compositor** provides only window placement and input routing, requiring the distribution builder to assemble the surrounding desktop plumbing.

## Architectural Taxonomy: Full DE vs. Standalone Compositor

| Component | Full Desktop Environment (GNOME / Plasma) | Standalone WM / Compositor (i3 / Sway) |
| :--- | :--- | :--- |
| **Window Placement & Compositing** | Integrated (`mutter`, `kwin_wayland`) | Core binary (`i3` + `picom`, or `sway`) |
| **Panel, Dock & App Launcher** | Integrated (`gnome-shell`, `plasmashell`) | External (`waybar`, `polybar`, `fuzzel`, `rofi`) |
| **Settings & Display Configuration** | GUI Control Center + D-Bus daemons | Config files + `wlr-randr` / `kanshi` / `xrandr` |
| **Polkit Authentication Agent** | Integrated into Shell | Must ship standalone (`polkit-gnome`, `lxqt-policykit`) |
| **XDG Portal Backend** | `xdg-desktop-portal-gnome` / `-kde` | `xdg-desktop-portal-wlr` + `xdg-desktop-portal-gtk` |
| **Notifications & Screen Locking** | Integrated | External (`mako`/`dunst`, `swaylock`/`hyprlock`) |

## GNOME

GNOME targets opinionated consistency, accessibility, and strict adherence to Wayland isolation. Its modern architecture centers on **Mutter** (`libmutter`), which acts simultaneously as the Wayland compositor, XWayland manager, and KMS display driver, and **GNOME Shell**, a JavaScript/GJS and Clutter/St layer running inside the Mutter process.

For distribution builders, GNOME requires tight coupling with `systemd` and `udev`:

* **`systemd --user` session management:** `gnome-session` delegates lifecycle control of `gsd-*` (GNOME Settings Daemon) services to `systemd --user` targets (`gnome-session-wayland@.target`).
* **Portals and Flatpak alignment:** `xdg-desktop-portal-gnome` implements screen sharing, file choosers, background app permissions, and global shortcuts.
* **X11 deprecation:** Upstream GNOME has phased out the `gnome-session` X11 backend in favor of Wayland-only sessions, relying on rootless XWayland for legacy apps.
* **Key dependencies:** `mutter`, `gnome-shell`, `gnome-session`, `gnome-settings-daemon`, `gdm`, `xdg-desktop-portal-gnome`, `gvfs`, `pipewire`, and `wireplumber`.

## KDE Plasma

KDE Plasma 6 (built on Qt 6 and KDE Frameworks 6) prioritizes configurability, hardware feature velocity, and gaming/creative-workstation capabilities. Its compositor, **`kwin_wayland`**, separates cleanly from **`plasmashell`** (the desktop, panels, and widgets), meaning `plasmashell` can crash and restart without tearing down open Wayland application windows.

Key characteristics for distribution engineering:

* **Color management and HDR:** `kwin_wayland` led upstream adoption of `wp-color-management-v1`, HDR output mapping, ICC profiles, and `wp_tearing_control_v1` for variable refresh rate (VRR) gaming.
* **Fractional scaling:** Supports native `wp_fractional_scale_v1` alongside configurable XWayland scaling modes (either letting the compositor scale X11 apps or letting X11 apps scale themselves to avoid blur).
* **Portal integration:** `xdg-desktop-portal-kde` provides Qt-native file dialogs, PipeWire screencasting, and global shortcuts.
* **Key dependencies:** `kwin`, `plasma-workspace`, `plasma-desktop`, `sddm`, `xdg-desktop-portal-kde`, `polkit-kde-agent-1`, `pipewire`, and `wireplumber`.

## i3 (X11) and Sway (Wayland)

**i3** and **Sway** share an identical user-facing model: keyboard-driven, tree-based tiling window management with plain-text configuration (`~/.config/i3/config` or `~/.config/sway/config`) and a JSON IPC socket.

* **i3:** Runs strictly on X11. It manages window geometry via X11 SubstructureRedirect while delegating rendering and tear-free compositing to an external compositor such as `picom`, multi-monitor layout to `xrandr`, and screen locking to `i3lock` + `xss-lock`. Because it relies on Xorg, i3 remains useful on legacy hardware or minimal X11 appliances, though mixed-DPI scaling and screen-sharing security remain constrained by X11.
* **Sway:** Built on `wlroots`, Sway is a drop-in Wayland replacement for i3's configuration and IPC syntax. Because Wayland combines display server, WM, and compositor, Sway handles output configuration (`output eDP-1 scale 1.5`), input settings (`input type:touchpad tap enabled`), and idle/lock protocols (`swayidle`, `swaylock` via `ext-session-lock-v1`) directly.

In the broader 2025–2026 Wayland tiling ecosystem, `wlroots` and newer Rust/C++ frameworks also power compositors such as **Hyprland** (dynamic tiling with animations and plugins), **niri** (scrollable-tiling), and **labwc** (an Openbox-inspired stacking compositor). All of these standalone compositors share the same distribution packaging requirement: they do not provide a complete desktop on their own.

> [!NOTE]
> Shipping Sway or Hyprland without `xdg-desktop-portal-gtk` alongside `xdg-desktop-portal-wlr` is a common packaging mistake. `xdg-desktop-portal-wlr` only implements the `Screenshot` and `ScreenCast` interfaces; `xdg-desktop-portal-gtk` is still required for file pickers, URI opening, and dark-mode preference reporting (`org.freedesktop.appearance.color-scheme`).

## Distribution Integration Checklist for Standalone Compositors

When packaging a standalone compositor like Sway as a first-class desktop option, include these supporting components in the meta-package or profile:

1. **Audio & Screen Share:** `pipewire`, `wireplumber`, `xdg-desktop-portal`, `xdg-desktop-portal-wlr`, `xdg-desktop-portal-gtk`.
2. **Privilege Escalation:** A standalone Polkit agent (`polkit-gnome` or `lxqt-policykit`) started at login so tools like `gparted` or `virt-manager` can prompt for passwords.
3. **Session & Idle Management:** `uwsm` (or `systemd --user` environment import scripts), `swayidle`, `swaylock`, and a notification daemon (`mako` or `dunst`).
4. **Network & Bluetooth Applets:** `networkmanager` + `nm-applet` (or `impala`/`nmtui`), `bluez` + `blueman`.

## Inspecting Compositor State and Portals

You can inspect Sway's live window tree, verify active portal backends, and check compositor IPC health from a terminal:

```bash
# Query Sway outputs, modes, and fractional scale factors
swaymsg -t get_outputs | jq '.[] | {name, current_mode, scale}'

# Inspect the live window tree (app_id = native Wayland, window_properties = XWayland)
swaymsg -t get_tree | jq '.. | select(.type? == "con" and .name? != null) | {name, app_id, pid, xwayland: (.window_properties != null)}'

# Verify which xdg-desktop-portal backends are registered on the user D-Bus
busctl --user list | grep -E 'org\.freedesktop\.(impl\.)?portal'
```

## Common Failure Modes

* **Missing Polkit agent:** Without a running Polkit agent, administrative GUI applications fail silently with `Authorization failed` instead of displaying a password dialog.
* **Broken Electron/Chromium scaling:** On Sway or Plasma with fractional scaling, Electron apps running via XWayland render blurry unless launched with `--ozone-platform=wayland` (or `ELECTRON_OZONE_PLATFORM_HINT=auto`).
* **Clipboard loss on window close:** On X11 and Wayland, clipboard ownership belongs to the source application. Closing an app clears the clipboard unless a clipboard manager (`wl-clipboard` + `cliphist` on Wayland, or `parcellite` on X11) persists the selection.
