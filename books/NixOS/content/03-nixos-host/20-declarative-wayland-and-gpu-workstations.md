---
title: "Declarative Wayland and GPU workstations"
---

# Declarative Wayland and GPU workstations

**Goal:** Build a reproducible **NixOS 26.05** desktop and compute workstation with **Wayland** (**GNOME 50**, **KDE Plasma 6**, **Hyprland**, or **Niri**), properly configured **NVIDIA/CUDA** or **AMD/ROCm** graphics drivers, working **`xdg-desktop-portal`** screen sharing and file pickers, and declarative **Flatpak** applications via `nix-flatpak`.

> [!NOTE]
> For a minimal step-by-step desktop install walk-through from the ISO, see [Minimal ISO to a desktop](../16-misc/03-minimal-iso-to-desktop.md). This chapter covers the **full workstation architecture**—GPU compute, Wayland compositor plumbing, portals, and hybrid app sandboxing.

![NixOS 26.05 Wayland desktop and GPU workstation architecture from kernel DRM drivers through compositor, xdg-desktop-portal, and sandboxed apps](../../images/diagram-nixos-wayland-gpu-stack.svg)

## Why desktop and GPU configs need structure

Unlike headless servers, workstations combine four tightly coupled layers:

1. **Kernel & DRM/KMS drivers:** Open-source Mesa (`amdgpu`, `i915`/`xe`) or proprietary/open-kernel NVIDIA modules, plus 32-bit Vulkan/OpenGL ICDs for Steam and Wine.
2. **Display manager & Wayland compositor:** System-level PAM, `polkit`, seat management (`seatd` or `systemd-logind`), and session registration.
3. **Portals & media routing:** `xdg-desktop-portal` backends and PipeWire/WirePlumber so browsers, OBS, and Flatpaks can capture screens and open native file dialogs.
4. **User apps & compute toolchains:** Home Manager dotfiles, `cudaSupport`/`rocmSupport` packages, and optional declarative Flatpaks.

Splitting system-owned layers (drivers, display manager, portals) from user-owned layers (keybindings, bars, themes in Home Manager) keeps your host flake debuggable—and lets you boot an alternate [Specialisation](14-specialisations.md) if a GPU driver update misbehaves.

## Display managers and Wayland compositors on NixOS 26.05

NixOS 26.05 offers two main workstation families: **full desktop environments** (batteries included) and **tiling Wayland compositors** (assembled from modular pieces).

| Choice | NixOS module option | Default display manager / greeter | Portal backend | Best fit |
|--------|---------------------|-----------------------------------|----------------|----------|
| **GNOME 50** | `services.desktopManager.gnome.enable = true;` | `services.displayManager.gdm.enable = true;` | `xdg-desktop-portal-gnome` (auto-wired) | Turnkey desktop, laptop docks, Wayland polish |
| **KDE Plasma 6** | `services.desktopManager.plasma6.enable = true;` | `services.displayManager.sddm = { enable = true; wayland.enable = true; };` | `kdePackages.xdg-desktop-portal-kde` (auto-wired) | Multi-monitor HDR/VRR, rich settings UI |
| **Hyprland** | `programs.hyprland.enable = true;` | `services.displayManager.gdm` or `services.greetd` | `xdg-desktop-portal-hyprland` (auto-wired) | Dynamic tiling, animations, active ecosystem |
| **Niri** | `programs.niri.enable = true;` | `services.displayManager.gdm` or `services.greetd` | `xdg-desktop-portal-gnome` + `-gtk` | Scrollable-tiling Wayland workflow |

> [!IMPORTANT]
> **Always enable the compositor at the NixOS system level**, even when you manage `~/.config/hypr/hyprland.conf` or `niri/config.kdl` through Home Manager. `programs.hyprland.enable = true;` and `programs.niri.enable = true;` register `/share/wayland-sessions/*.desktop`, wire `xdg.portal`, enable `security.polkit`, and align graphics/Mesa paths with the host kernel.

For minimal tiling setups without GDM or SDDM, **`greetd`** with `tuigreet` keeps the login path tiny:

```nix
services.greetd = {
  enable = true;
  settings.default_session = {
    command = "${pkgs.tuigreet}/bin/tuigreet --time --cmd start-hyprland";
    user = "greeter";
  };
};
```

## GPU stack: Mesa/AMD, ROCm, NVIDIA, and CUDA

Modern NixOS configures graphics through **`hardware.graphics`** (which replaced the legacy `hardware.opengl` namespace). Always enable 32-bit compatibility if you run Steam, Wine, or 32-bit proprietary apps:

```nix
hardware.graphics = {
  enable = true;
  enable32Bit = true;
};
```

### AMD (RDNA Mesa + ROCm compute)

AMD GPUs use the in-tree `amdgpu` kernel driver and Mesa RADV/RadeonSI user space—no out-of-tree kernel modules required:

```nix
{ pkgs, ... }:
{
  services.xserver.videoDrivers = [ "modesetting" ]; # or "amdgpu"

  hardware.graphics = {
    enable = true;
    enable32Bit = true;
    extraPackages = with pkgs; [
      rocmPackages.clr.icd # OpenCL ICD for compute workloads
    ];
  };

  # Optional: global ROCm enablement in nixpkgs (triggers source rebuilds for ML/compute packages)
  # nixpkgs.config.rocmSupport = true;

  # Useful diagnostics and fan/power tuning
  environment.systemPackages = with pkgs; [ nvtopPackages.amd clinfo vulkan-tools ];
}
```

### NVIDIA + CUDA (Wayland explicit sync & open kernel modules)

On Wayland, **modesetting is mandatory** (`hardware.nvidia.modesetting.enable = true;`). For Turing (RTX 20-series) and newer GPUs, NVIDIA recommends the **open kernel module** (`hardware.nvidia.open = true;`—the default on newer driver branches, and explicit here for clarity):

```nix
{ config, pkgs, ... }:
{
  nixpkgs.config.allowUnfree = true;

  services.xserver.videoDrivers = [ "nvidia" ];

  hardware.graphics = {
    enable = true;
    enable32Bit = true;
  };

  hardware.nvidia = {
    modesetting.enable = true;
    open = true;               # true for Turing (RTX 20xx)+; false for Pascal/Maxwell
    nvidiaSettings = true;
    powerManagement.enable = false; # enable if suspend/resume corrupts VRAM on laptops
    package = config.boot.kernelPackages.nvidiaPackages.stable;
  };

  # Optional: expose GPU to Podman/Docker via CDI (Container Device Interface)
  hardware.nvidia-container-toolkit.enable = true;
}
```

> [!WARNING]
> **The `nixpkgs.config.cudaSupport = true` build trap:** Setting `cudaSupport = true` globally in `nixpkgs.config` forces `ffmpeg`, `opencv`, `pytorch`, `blender`, and dozens of downstream packages to rebuild from source with CUDA enabled—easily burning hours of CPU and tens of gigabytes of `/nix/store`. Either:
> 1. **Override per package** (`pkgs.blender.override { cudaSupport = true; }`), or
> 2. **Pair global `cudaSupport = true` with a trusted binary cache** (`nix-community.cachix.org` or your own Attic/Harmonia cache built by CI).

## `xdg-desktop-portal`, PipeWire, and Electron/XWayland ergonomics

Wayland isolates windows by default, so screen sharing (OBS, Slack, WebRTC in browsers) and native file pickers require **`xdg-desktop-portal`** plus **PipeWire**:

```nix
{ pkgs, ... }:
{
  # Audio & screen-capture plumbing
  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    alsa.support32Bit = true;
    pulse.enable = true;
  };

  # Portals: pick backends matching your compositor (avoid conflicting duplicates)
  xdg.portal = {
    enable = true;
    extraPortals = with pkgs; [ xdg-desktop-portal-gtk ];
    config.common.default = "*";
  };

  # Tell Chromium/Electron apps to speak native Wayland instead of XWayland
  environment.sessionVariables.NIXOS_OZONE_WL = "1";
}
```

Check portal health inside a live session when screen sharing breaks:

```bash
systemctl --user status xdg-desktop-portal xdg-desktop-portal-hyprland pipewire wireplumber
echo "$XDG_CURRENT_DESKTOP $WAYLAND_DISPLAY"
```

## Declarative Flatpak alongside Nixpkgs (`nix-flatpak`)

Even on NixOS, some proprietary desktop applications (or fast-moving Electron/gaming tools) are cleaner inside a **Flatpak** sandbox than packaged as fragile `buildFHSEnv` wrappers. **`nix-flatpak`** lets you declare Flatpak remotes and applications in Nix while keeping NixOS in charge of the system:

```nix
# flake.nix input: nix-flatpak.url = "github:gmodena/nix-flatpak";
{ inputs, ... }:
{
  imports = [ inputs.nix-flatpak.nixosModules.nix-flatpak ];

  # Portals are required for Flatpak file pickers & screen sharing
  xdg.portal.enable = true;

  services.flatpak = {
    enable = true;
    uninstallUnmanaged = true; # convergent: removes Flatpaks not listed below
    update.auto = {
      enable = true;
      onCalendar = "weekly";
    };
    remotes = [
      {
        name = "flathub";
        location = "https://dl.flathub.org/repo/flathub.flatpakrepo";
      }
    ];
    packages = [
      "com.obsproject.Studio"
      "org.signal.Signal"
    ];
  };
}
```

Note the trade-off explained in [NixCon 2025 config & sandboxing](../16-misc/08-nixcon-2025-config-secrets-and-sandboxing.md): **`nix-flatpak` provides convergent state, not bit-for-bit store reproducibility**. Flatpak runtimes live in `/var/lib/flatpak` outside `/nix/store`, and `uninstallUnmanaged = true` prunes imperative `flatpak install` drift on activation.

## Worked example: modular workstation + fallback specialisation

Combine the pieces into `modules/workstation/wayland-gpu.nix`, and add a safe **no-NVIDIA fallback specialisation** (see [Specialisations](14-specialisations.md)) so a broken driver bump never locks you out of a graphical terminal:

```nix
# modules/workstation/wayland-gpu.nix
{ config, lib, pkgs, ... }:
{
  nixpkgs.config.allowUnfree = true;

  hardware.graphics = {
    enable = true;
    enable32Bit = true;
  };

  services.xserver.videoDrivers = lib.mkDefault [ "nvidia" ];
  hardware.nvidia = {
    modesetting.enable = true;
    open = true;
    nvidiaSettings = true;
    package = config.boot.kernelPackages.nvidiaPackages.stable;
  };

  programs.hyprland = {
    enable = true;
    withUWSM = true; # systemd-managed Wayland session environment
    xwayland.enable = true;
  };

  services.displayManager.gdm = {
    enable = true;
    wayland = true;
  };

  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    pulse.enable = true;
  };

  xdg.portal = {
    enable = true;
    extraPortals = with pkgs; [ xdg-desktop-portal-gtk ];
  };

  environment.sessionVariables.NIXOS_OZONE_WL = "1";

  # Boot-menu fallback: pure software/iGPU session without proprietary NVIDIA driver
  specialisation.safe-igpu.configuration = {
    system.nixos.tags = [ "safe-igpu" ];
    services.xserver.videoDrivers = lib.mkForce [ "modesetting" ];
    hardware.nvidia.package = lib.mkForce null;
    boot.blacklistedKernelModules = [ "nvidia" "nvidia_uvm" "nvidia_drm" "nvidia_modeset" ];
  };
}
```

Keep user-specific compositor binds, `waybar`, and terminal styling in Home Manager (`homes/alice/wayland.nix`) so multiple workstations share the same desktop ergonomics regardless of whether the underlying box uses AMD or NVIDIA.

## Common pitfalls

| Symptom | Root cause | Fix |
|---------|------------|-----|
| **Black screen or flicker on NVIDIA Wayland** | `hardware.nvidia.modesetting.enable` is `false`, or mismatched `open` flag for GPU generation | Enable `modesetting.enable = true`; verify `open = true` (Turing+) vs `false` (older) |
| **`nixos-rebuild` compiles PyTorch/FFmpeg for hours** | `nixpkgs.config.cudaSupport = true` set globally without a binary cache | Scope `.override { cudaSupport = true; }` per package or add a CUDA cache |
| **Browser screen share shows black window or hangs** | Missing `xdg-desktop-portal` backend or `pipewire`, or `$XDG_CURRENT_DESKTOP` unset | Enable `services.pipewire`, `xdg.portal`, and start compositor via DM or `withUWSM = true` |
| **Steam fails to launch or Vulkan missing** | `hardware.graphics.enable32Bit` left `false`, or `programs.steam.enable` missing | Set `enable32Bit = true` and `programs.steam.enable = true` |
| **Flatpak apps ignore GTK theme or fail file open** | `xdg.portal.enable` missing or conflicting portal defaults | Enable `xdg.portal` with `xdg-desktop-portal-gtk` alongside compositor portal |
| **Electron apps blurry on fractional HiDPI** | Running under XWayland instead of native Wayland | Export `NIXOS_OZONE_WL = "1"` in session variables |

## Checklist

- [ ] `hardware.graphics = { enable = true; enable32Bit = true; };` configured
- [ ] GPU driver verified (`glxinfo -B` / `vulkaninfo --summary` / `nvidia-smi` or `rocminfo`)
- [ ] Compositor enabled at the **NixOS** level (`programs.hyprland`, `programs.niri`, `gnome`, or `plasma6`)
- [ ] PipeWire, `rtkit`, and `xdg.portal` verified with live screen-sharing and file-picker test
- [ ] `cudaSupport` / `rocmSupport` scoped or backed by a binary cache before full rebuilds
- [ ] Fallback generation or `specialisation` tested in boot menu

## Sources

- [NixOS Manual — Wayland, GNOME, Plasma, Hyprland, and NVIDIA](https://nixos.org/manual/nixos/stable/) — canonical module option paths on 26.05
- [NixOS Wiki — NVIDIA, AMD, Wayland, and PipeWire](https://wiki.nixos.org/) — driver matrix, `hardware.graphics`, and UWSM session notes
- [nix-flatpak repository](https://github.com/gmodena/nix-flatpak) — declarative `services.flatpak` options and `uninstallUnmanaged`
- [Specialisations](14-specialisations.md) — boot-menu fallback configurations for GPU/kernel experiments
- [Minimal ISO to a desktop](../16-misc/03-minimal-iso-to-desktop.md) — minimal UEFI + KDE Plasma 6 install walkthrough
