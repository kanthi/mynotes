---
title: 'X11 vs. Wayland: Architecture and Trade-offs'
---

# X11 vs. Wayland: Architecture and Trade-offs

A Linux graphical stack translates application draw calls and hardware input events into scanout buffers on a physical display. For nearly four decades, the X Window System (X11) mediated that pipeline through a central network-transparent server. Modern Linux distributions have shifted to Wayland, a protocol family that collapses the display server, window manager, and compositor into a single privileged process backed directly by kernel DRM/KMS and `libinput`.

![Architecture comparison showing X11's central Xorg server, separate window manager, and compositor versus Wayland's unified compositor communicating directly with DRM/KMS and libinput](../../images/diagram-x11-vs-wayland.svg)

## The Hardware and Kernel Foundation

Both X11 and Wayland sit atop the same Linux kernel graphics and input subsystems. Understanding these shared layers clarifies where the two architectures diverge.

* **Direct Rendering Manager and Kernel Mode Setting (DRM/KMS):** The kernel exposes display controllers and GPU memory allocators through `/dev/dri/card*` and `/dev/dri/renderD*`. KMS configures display modes (resolution, refresh rate, variable refresh rate) and performs atomic page flips across hardware planes.
* **DMA-BUF (`dmabuf`):** A kernel mechanism for zero-copy sharing of GPU memory buffers between processes using file descriptors. Applications render into a GPU buffer via Mesa (Vulkan, OpenGL/EGL) and pass the buffer's file descriptor to the compositor without copying pixels through CPU RAM.
* **Event Device (`evdev`) and `libinput`:** The kernel exposes keyboards, mice, touchpads, and tablets under `/dev/input/event*`. User space reads and normalizes these raw events (tap-to-click, palm rejection, kinetic scrolling, multi-touch gestures) through `libinput`.
* **Session Seat Mediation (`systemd-logind` / `seatd`):** Opening `/dev/dri/card*` and `/dev/input/event*` requires elevated privileges. Rather than running the display server as `root`, modern systems use `logind` or `seatd` to open device file descriptors and pass them over a Unix socket to the unprivileged display server or compositor.

## X11 Architecture and Legacy Constraints

X11 (specifically the X11R7 / Xorg implementation) separates display ownership from window policy and visual effects across three distinct components:

1. **The X Server (`Xorg`):** Owns the hardware (or delegates to DRM/KMS via the `modesetting` DDX driver), multiplexes input from `libinput`, maintains a global coordinate space spanning all monitors, and speaks the X11 wire protocol over a Unix or TCP socket (`/tmp/.X11-unix/X0`).
2. **The Window Manager (WM):** An ordinary X11 client (such as `i3`, `openbox`, or `kwin_x11`) that registers as a SubstructureRedirect listener. Whenever an application requests a window map, resize, or move, the X server forwards the request to the WM, which computes geometry and sends instructions back to the X server.
3. **The Compositor:** A separate client (such as `picom`) that uses the `Composite` and `Damage` extensions to redirect off-screen window pixmaps, apply alpha blending, shadows, or blur, and hand the final frame back to the X server for scanout.

Because every frame passes through multiple IPC hops between client, X server, WM, and compositor, guaranteeing tear-free, frame-accurate rendering is structurally difficult. Worse, the X11 protocol predates modern desktop security expectations:

* **No client isolation:** Any X11 client connected to the same `DISPLAY` can read keystrokes from every other window (`XQueryKeymap`, `XI2` raw events), capture the entire screen (`XGetImage`), or inject synthetic input events (`XTest`).
* **Global coordinate assumptions:** Clients position themselves in a single flat pixel space, breaking per-monitor fractional scaling and mixed-DPI setups.
* **Maintenance reality:** Major upstream distributions—including Fedora, RHEL 10, Ubuntu, and Debian GNOME/KDE defaults—have deprecated or removed the standalone `Xorg` server session, shifting maintenance toward XWayland for legacy compatibility.

## Wayland Architecture and Protocol Design

Wayland is not a server binary; it is an asynchronous, object-oriented binary wire protocol (`wayland.xml`) over a Unix domain socket (`$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY`). In Wayland, **the compositor is the display server, window manager, and compositor in one process** (for example, `mutter`, `kwin_wayland`, `sway`, or `Hyprland`).

```text
Application (Client)                     Wayland Compositor
────────────────────                     ──────────────────
1. Allocate GPU buffer (Mesa/GBM/Vulkan)
2. Export DMA-BUF fd ── wl_surface ────▶ 3. Import DMA-BUF into scene graph
   + explicit syncobj   .attach()           4. Composite planes (GPU or KMS overlay)
                        .commit()           5. Atomic KMS page flip (/dev/dri/card0)
                                         ◀─ 6. wl_callback.done (frame pacing)
```

Key architectural properties of Wayland include:

* **Every frame is perfect:** Clients render complete buffers into `wl_shm` (CPU shared memory) or `zwp_linux_dmabuf_v1` (GPU DMA-BUF) and atomically commit surface state. The compositor never scans out a half-drawn buffer.
* **Explicit synchronization (`linux-drm-syncobj-v1`):** Adopted across Mesa, NVIDIA drivers (`555+`), and major compositors, explicit sync replaces implicit kernel buffer fences. Clients attach DRM syncobj timeline points to `wl_surface` commits so the compositor knows precisely when GPU rendering finishes and when scanout releases the buffer—eliminating flickering and out-of-order frames on NVIDIA and Vulkan workloads.
* **Client isolation by default:** Clients have no knowledge of global screen coordinates or sibling windows. A client cannot read another client's input or capture the screen directly.
* **Extensibility via `wayland-protocols`:** The core protocol is intentionally minimal. Desktop features live in standardized extension protocols such as `xdg-shell` (toplevel windows, popups), `wp-fractional-scale-v1` (native fractional DPI scaling), `wp-tearing-control-v1` (opt-in VSync bypass for low-latency gaming), and `wp-color-management-v1` (HDR and ICC profiles).

## Compatibility Layers: XWayland and Toolkit Migration

Distributions cannot drop X11 applications overnight. Legacy Electron builds, proprietary CAD tools, Java Swing apps, and older games still speak X11. Wayland compositors bridge this gap using **XWayland**: an Xorg server compiled without hardware drivers that runs as a rootless Wayland client.

| Layer / Mechanism | Purpose in 2025–2026 Distributions | Operational Trade-off |
| :--- | :--- | :--- |
| **Rootless XWayland** | Maps each X11 window to a `wl_surface` inside the Wayland compositor | Shares X11 isolation model *among* XWayland clients; legacy X11 scaling may blur unless `Xwayland` force-scaling is enabled |
| **`xwayland-satellite`** | Runs XWayland on demand for compositors without built-in XWayland support | Avoids keeping XWayland resident in memory until an X11 client launches |
| **Native Toolkit Backends** | GTK4, Qt6, SDL3, and Chromium Ozone target Wayland directly | Requires environment hints (`ELECTRON_OZONE_PLATFORM_HINT=auto` or `SDL_VIDEODRIVER=wayland`) for older releases |
| **Wine Wayland Driver** | Runs Windows applications directly on Wayland (`DISPLAY=` unset) | Bypasses XWayland latency and DPI issues; still maturing for complex multi-window launchers |

> [!WARNING]
> XWayland clients remain mutually exposed inside the XWayland instance. An untrusted X11 application running under XWayland can still inspect keystrokes or windows of *other* XWayland applications, even though it cannot spy on native Wayland windows. Isolate untrusted X11 workloads using Flatpak, Bubblewrap, or separate rootful XWayland instances.

## Inspecting a Live Display Stack

When building or debugging a distribution, verify which display protocol, GPU render node, and XWayland bridge are active:

```bash
# 1. Identify the active session type and seat
loginctl show-session "$XDG_SESSION_ID" -p Type -p Seat -p Display -p State

# 2. Verify Wayland socket and DRM render devices
ls -la "$XDG_RUNTIME_DIR"/"${WAYLAND_DISPLAY:-wayland-0}" /dev/dri/

# 3. Inspect supported Wayland protocols (from wayland-utils)
wayland-info | grep -E 'interface:|linux_dmabuf|syncobj|fractional_scale|xdg_wm_base'

# 4. List windows currently falling back to XWayland (requires xorg-xlsclients)
xlsclients -l 2>/dev/null || echo "No XWayland server active"
```

## Trade-offs and Failure Modes

Choosing and configuring a display stack for a custom distribution involves concrete engineering trade-offs:

* **Screen sharing and remote desktop:** On X11, tools like `ffmpeg -f x11grab` or `x11vnc` read the root framebuffer directly. On Wayland, screen capture and remote input *must* route through `xdg-desktop-portal` and PipeWire (see [Wayland, PipeWire, and XDG Portals](../15-modern-immutable-and-multiarch/04-wayland-pipewire-xdg-portals.md)). If a distribution ships a Wayland compositor without a matching portal backend and `pipewire` + `wireplumber`, browser screen sharing and screenshot tools fail silently with black frames.
* **Fractional scaling blur:** X11 has no per-output fractional scale concept; toolkits either render at `1x` or integer `2x` and rely on `xrandr` downscaling, consuming extra VRAM. Wayland's `wp_fractional_scale_v1` lets toolkits render at exact fractional scales (such as `1.25` or `1.5`), though XWayland apps still appear blurry unless the compositor exposes unscaled XWayland mode (as GNOME Mutter and KDE KWin do).
* **GPU driver synchronization:** Older proprietary NVIDIA drivers (`< 555`) lacked `linux-drm-syncobj-v1` support, producing severe frame jitter under XWayland. Ensure your distribution's kernel (`>= 6.8`), Mesa (`>= 24.1`), and compositor versions all enable explicit sync.
* **Crash blast radius:** Because an X11 window manager is a separate client, crashing `i3` leaves X11 applications running until the WM restarts. In Wayland, crashing the compositor terminates the entire graphical session and all clients attached to its socket—making compositor stability and clean session supervision via [Display Managers and Session Management](02-display-managers-and-session-management.md) critical.
