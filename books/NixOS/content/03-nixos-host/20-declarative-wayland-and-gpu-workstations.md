---
title: "Declarative Wayland and GPU workstations"
---

# Declarative Wayland and GPU workstations

A reproducible Linux workstation requires declarative coordination across five layers: kernel DRM/KMS drivers, Vulkan and compute ICDs, the Wayland compositor, `xdg-desktop-portal` over D-Bus and PipeWire, and sandboxed desktop applications. On NixOS, leaving any layer to imperative post-install tweaks breaks rollback guarantees and produces silent runtime failures such as black screens after a kernel bump or hanging file-chooser dialogs.

![NixOS 26.05 Wayland desktop and GPU workstation stack showing kernel DRM/KMS drivers, Wayland compositor, PipeWire, D-Bus, xdg-desktop-portal, GPU compute ICDs, and sandboxed Flatpak applications](../../images/diagram-nixos-wayland-gpu-stack.svg)

## Graphics stack and kernel DRM/KMS

Modern NixOS releases (24.11 through 26.05) unify Mesa, Vulkan, VA-API, and OpenCL ICD wiring under `hardware.graphics`, replacing the legacy `hardware.opengl` namespace. Enabling `hardware.graphics.enable` populates `/run/opengl-driver/lib` with the matching kernel-userspace driver libraries so dynamically linked binaries and Nix-wrapped applications locate the exact GPU userspace stack built for the active generation.

```nix
# modules/workstation/graphics.nix
{ config, lib, pkgs, ... }:
{
  hardware.graphics = {
    enable = true;
    # Required by Steam, Wine/Proton, and 32-bit Vulkan/OpenGL games
    enable32Bit = true;
    extraPackages = with pkgs; [
      vulkan-loader
      vulkan-validation-layers
    ];
  };

  environment.systemPackages = with pkgs; [
    vulkan-tools
    mesa-demos
    nvtopPackages.full
  ];
}
```

### AMD and Intel GPUs

For AMD RDNA and CDNA GPUs, load `amdgpu` in stage 1 so Kernel Mode Setting (KMS) initializes before the display manager starts, preventing plymouth or LUKS prompt resolution jumps. Intel Arc and integrated Xe graphics use either `i915` or the newer `xe` kernel driver alongside `intel-media-driver` (`iHD`) for VA-API hardware video decode.

```nix
# modules/workstation/gpu-amd.nix
{ pkgs, ... }:
{
  boot.initrd.kernelModules = [ "amdgpu" ];

  hardware.graphics.extraPackages = with pkgs; [
    rocmPackages.clr.icd
    libva-vdpau-driver
    libvdpau-va-gl
  ];

  # Expose HIP/ROCm libraries at standard paths for ML and compute tools
  systemd.tmpfiles.rules = [
    "L+    /opt/rocm/hip   -    -    -     -    ${pkgs.rocmPackages.clr}"
  ];
}
```

> [!TIP]
> On Intel 12th-gen and newer GPUs, prefer `intel-media-driver` (`LIBVA_DRIVER_NAME=iHD`) over the older `vaapiIntel` (`i965`) driver. Add `vpl-gpu-rt` on Meteor Lake and newer architectures for oneVPL hardware transcoding.

### NVIDIA GPUs and open kernel modules

For Turing (RTX 20xx) and newer GPUs, NVIDIA recommends the open-source kernel module (`hardware.nvidia.open = true`). Proprietary-only GPUs (Pascal/GTX 10xx and older) still require `hardware.nvidia.open = false`. Always enable kernel modesetting so Wayland compositors can acquire DRM planes directly without falling back to software rendering.

```nix
# modules/workstation/gpu-nvidia.nix
{ config, pkgs, ... }:
{
  services.xserver.videoDrivers = [ "nvidia" ];

  hardware.nvidia = {
    modesetting.enable = true;
    open = true;
    nvidiaSettings = true;
    powerManagement.enable = true;
    package = config.boot.kernelPackages.nvidiaPackages.stable;
  };

  # Container GPU passthrough for Docker/Podman workloads
  hardware.nvidia-container-toolkit.enable = true;
}
```

> [!WARNING]
> Combining `hardware.nvidia.open = true` with a pre-Turing GPU (such as GTX 1080 Ti) causes the `nvidia` kernel module to reject the PCI device at boot, dropping the session to a TTY or `llvmpipe` software rendering. Verify GPU architecture before enabling `open = true`.

## Wayland compositors and display managers

NixOS decouples display manager selection (`services.displayManager`) from the legacy X11 server module. Whether you run a full desktop environment or a tiling compositor, declare the compositor at the system level so PAM, `polkit`, `gnome-keyring`, and `systemd-logind` session tracking are wired automatically.

### GNOME and KDE Plasma 6

Both GNOME and Plasma 6 ship native Wayland sessions by default in NixOS 25.x/26.x:

```nix
# GNOME 50 Wayland workstation
{
  services.displayManager.gdm.enable = true;
  services.desktopManager.gnome.enable = true;
}
```

```nix
# KDE Plasma 6 Wayland workstation
{
  services.displayManager.sddm = {
    enable = true;
    wayland.enable = true;
  };
  services.desktopManager.plasma6.enable = true;
}
```

### Tiling compositors with greetd

Standalone compositors such as Hyprland or Sway rely on `greetd` for lightweight session startup and require explicit PAM/lockscreen plumbing (`security.pam.services.hyprlock = {};` or `swaylock = {};`) because no full desktop environment manages the lock agent.

```nix
# modules/workstation/hyprland.nix
{ pkgs, ... }:
{
  programs.hyprland = {
    enable = true;
    withUWSM = true; # Universal Wayland Session Manager for systemd user units
    xwayland.enable = true;
  };

  services.greetd = {
    enable = true;
    settings.default_session = {
      command = "${pkgs.tuigreet}/bin/tuigreet --time --cmd 'uwsm start hyprland-uwsm.desktop'";
      user = "greeter";
    };
  };

  # Native Wayland rendering for Electron and Chromium-based apps
  environment.sessionVariables.NIXOS_OZONE_WL = "1";
}
```

Enabling `withUWSM = true` delegates session startup to `uwsm`, ensuring graphical environment variables (`WAYLAND_DISPLAY`, `XDG_CURRENT_DESKTOP`) are imported into the `systemd --user` manager before user services launch.

## PipeWire, D-Bus, and xdg-desktop-portal

Wayland isolates clients by design: an application cannot capture the screen, read global keystrokes, or open host files outside its sandbox without mediating through `xdg-desktop-portal` over D-Bus and streaming frames over PipeWire.

```nix
# modules/workstation/audio-portals.nix
{ pkgs, ... }:
{
  security.rtkit.enable = true;

  services.pipewire = {
    enable = true;
    alsa.enable = true;
    alsa.support32Bit = true;
    pulse.enable = true;
    jack.enable = true;
  };

  xdg.portal = {
    enable = true;
    extraPortals = with pkgs; [
      xdg-desktop-portal-gtk
      xdg-desktop-portal-hyprland
    ];
    # Mandatory since xdg-desktop-portal 1.18+ to avoid ambiguous backend selection
    config = {
      common.default = [ "hyprland" "gtk" ];
      hyprland.default = [ "hyprland" "gtk" ];
    };
  };
}
```

> [!IMPORTANT]
> Since `xdg-desktop-portal` 1.18, omitting `xdg.portal.config` when multiple portal backends are installed causes portal interfaces (ScreenCast, FileChooser) to fail or time out after 25 seconds because no default backend is selected. Always pin `common.default` or per-desktop defaults explicitly.

## Sandboxed apps with nix-flatpak

When proprietary desktop software (Slack, Zoom, Discord, or Steam) requires isolation or unpatched upstream runtimes, `nix-flatpak` declares Flatpak remotes, application IDs, and permission overrides inside NixOS rather than mutating `/var/lib/flatpak` by hand.

```nix
# modules/workstation/flatpak.nix
{ inputs, ... }:
{
  imports = [ inputs.nix-flatpak.nixosModules.nix-flatpak ];

  services.flatpak = {
    enable = true;
    update.onActivation = false; # Keep rebuilds deterministic offline
    remotes = [{
      name = "flathub";
      location = "https://dl.flathub.org/repo/flathub.flatpakrepo";
    }];
    packages = [
      "com.obsproject.Studio"
      "us.zoom.Zoom"
    ];
    overrides = {
      global = {
        Context.sockets = [ "wayland" "!x11" "!fallback-x11" ];
        Environment = {
          XCURSOR_PATH = "/run/host/user-share/icons:/run/host/share/icons";
        };
      };
    };
  };
}
```

Disabling `update.onActivation` prevents `nixos-rebuild switch` from blocking on remote Flathub metadata fetches; schedule updates via `services.flatpak.update.auto.enable = true;` with a systemd timer instead.

## Verification and failure modes

After switching to a new workstation generation, verify each layer from kernel to portal before debugging individual applications:

```bash
# 1. Confirm DRM device nodes and active kernel driver
lspci -k | grep -EA3 'VGA|3D|Display'
ls -l /dev/dri/

# 2. Verify Vulkan ICD discovery and GPU compute
vulkaninfo --summary
nvidia-smi  # For NVIDIA hosts; use rocminfo for AMD ROCm

# 3. Inspect PipeWire audio/video nodes and active portal services
wpctl status
systemctl --user status xdg-desktop-portal.service pipewire.service
busctl --user list | grep -E 'portal|PipeWire'
```

| Symptom | Root cause | Fix |
| :--- | :--- | :--- |
| Black screen or TTY fallback on NVIDIA | Missing `modesetting.enable = true` or wrong `open` flag | Set `modesetting.enable = true`; match `open` to GPU generation |
| 25-second freeze opening file dialogs | Missing `xdg.portal.config` or dead `dbus` user socket | Define `xdg.portal.config.common.default` and verify `systemctl --user status xdg-desktop-portal` |
| Blurry Electron/Chromium apps on fractional scaling | Client running under XWayland instead of native Wayland | Export `NIXOS_OZONE_WL=1` in session variables |
| Screen sharing shows black window in browser | `xdg-desktop-portal` backend lacks PipeWire or compositor mismatch | Ensure `services.pipewire.enable = true` and matching portal package is in `extraPortals` |
| 32-bit games fail to launch with Vulkan error | Missing 32-bit Mesa/NVIDIA ICDs | Set `hardware.graphics.enable32Bit = true` and `services.pipewire.alsa.support32Bit = true` |

For kernel parameter tuning and initrd module ordering, see [Boot and hardware](10-boot-and-hardware.md). For system-wide package wrappers and program modules, see [Packages and programs](06-packages-and-programs.md).

Additional references: [Flatpak on NixOS](https://medium.com/thelinux/how-to-set-up-flatpak-in-nixos-easily-41dcf6c81d0b).
