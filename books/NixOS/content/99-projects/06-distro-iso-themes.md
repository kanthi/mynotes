---
title: 'Project 6: Distro ISO and themes'
---

# Project 6 — Installer ISO with themes (Plymouth / greeter / console)

A custom NixOS installer ISO combines the standard `installation-cd` module with three visual layers: **early console** (`console.*`), **boot splash** (`boot.plymouth`), and **graphical greeter** (`greetd` + `regreet`, or `sddm` / `gdm`). Because NixOS builds ISO-9660 images deterministically inside a sandbox, every theme asset, font, and initrd DRM driver must be declared explicitly.

![Branded NixOS boot chain: UEFI/BIOS to systemd-boot/GRUB to initrd with KMS and Plymouth to greetd/regreet to live desktop session](../../images/diagram-nixos-boot-splash-chain.svg)

---

## Base ISO profile and boot configuration

NixOS ships composable installer profiles under `nixos/modules/installer/cd-dvd/`. Import `installation-cd-minimal.nix` for a CLI-first rescue/installer image or `installation-cd-graphical-base.nix` when adding a Wayland/X11 greeter and desktop session.

```nix
# modules/iso-base.nix
{ lib, modulesPath, ... }:

{
  imports = [
    "${modulesPath}/installer/cd-dvd/installation-cd-graphical-base.nix"
  ];

  # Keep volumeID <= 32 ASCII characters (ISO-9660 limit)
  isoImage = {
    volumeID = "ACMEOS_2605_X86_64";
    makeEfiBootable = true;
    makeUsbBootable = true;
    # zstd builds significantly faster than xz while keeping good compression
    squashfsCompression = "zstd -Xcompression-level 15";
  };

  # Use systemd in stage-1 initrd so Plymouth transitions cleanly into stage-2
  boot.initrd.systemd.enable = true;

  # Ensure KMS/DRM drivers load early in stage 1 for Plymouth and Wayland greeters
  boot.initrd.kernelModules = [
    "virtio_gpu"
    "i915"
    "amdgpu"
    "nouveau"
  ];

  boot.kernelParams = [
    "quiet"
    "splash"
    "boot.shell_on_fail"
    "udev.log_level=3"
    "rd.systemd.show_status=auto"
  ];
}
```

> [!NOTE]
> `isoImage.squashfsCompression = "zstd -Xcompression-level 15"` trades a small amount of image size for 3–5× faster ISO builds compared to `xz`, which is ideal during iterative theme development. Switch to `"xz -Xdict-size 100%"` only for final release artifacts where download size is critical.

---

## Layer 1: Console font, keymap, and palette

Before Plymouth starts—or when switching to a virtual terminal (`Ctrl+Alt+F2`)—the Linux virtual console uses `console.*` settings:

```nix
# modules/console-theme.nix
{ pkgs, ... }:

{
  console = {
    earlySetup = true;
    font = "${pkgs.terminus_font}/share/consolefonts/ter-v16n.psf.gz";
    packages = [ pkgs.terminus_font ];
    keyMap = "us";
    # 16-color ANSI palette (hex RGB without '#')
    colors = [
      "181825" "f38ba8" "a6e3a1" "f9e2af" "89b4fa" "cba6f7" "94e2d5" "cdd6f4"
      "45475a" "f38ba8" "a6e3a1" "f9e2af" "89b4fa" "cba6f7" "94e2d5" "ffffff"
    ];
  };
}
```

---

## Layer 2: Packaging and wiring a Plymouth theme

Plymouth themes consist of a `.plymouth` descriptor file, a `.script` (or `two-step` / `bgrt` module configuration), and PNG assets. Because Plymouth reads absolute paths from the `.plymouth` file at runtime, patch `ImageDir` and `ScriptFile` to `$out/share/plymouth/themes/<name>` during `installPhase`.

```nix
# pkgs/plymouth-acme.nix
{ lib, stdenvNoCC, brandingAssets }:

stdenvNoCC.mkDerivation {
  pname = "plymouth-theme-acme";
  version = "1.0.0";

  dontUnpack = true;

  installPhase = ''
    runHook preInstall

    themeDir="$out/share/plymouth/themes/acme"
    mkdir -p "$themeDir"

    cp "${brandingAssets}/share/acmeos/logo.svg" "$themeDir/logo.svg"

    cat > "$themeDir/acme.plymouth" <<EOF
    [Plymouth Theme]
    Name=AcmeOS Splash
    Description=Minimalist AcmeOS boot splash
    ModuleName=two-step

    [two-step]
    ImageDir=$themeDir
    HorizontalAlignment=.5
    VerticalAlignment=.5
    Transition=none
    TransitionDuration=0.0
    BackgroundStartColor=0x181825
    BackgroundEndColor=0x181825
    ProgressBarBackgroundColor=0x313244
    ProgressBarForegroundColor=0x89b4fa
    MessageBelowAnimation=true
    EOF

    runHook postInstall
  '';

  meta = {
    description = "AcmeOS Plymouth boot splash theme";
    license = lib.licenses.mit;
  };
}
```

Enable Plymouth in NixOS and register the custom theme package:

```nix
# modules/plymouth.nix
{ pkgs, ... }:

{
  boot.plymouth = {
    enable = true;
    theme = "acme";
    themePackages = [ pkgs.plymouth-theme-acme ];
  };
}
```

> [!TIP]
> Using Plymouth's built-in `two-step` or `bgrt` module avoids writing custom `.script` code and automatically supports LUKS passphrase prompts, firmware logo handoff, and progress bars.

---

## Layer 3: Wayland greeter with `greetd` + `regreet`

For a lightweight, modern graphical live ISO, `greetd` paired with `cage` (a single-application Wayland kiosk compositor) and `regreet` (GTK4 greeter) starts fast and requires no heavy desktop daemon at login time.

```nix
# modules/greeter.nix
{ pkgs, ... }:

{
  services.greetd = {
    enable = true;
    settings = {
      default_session = {
        command = "${pkgs.cage}/bin/cage -s -- ${pkgs.regreet}/bin/regreet";
        user = "greeter";
      };
    };
  };

  programs.regreet = {
    enable = true;
    settings = {
      background = {
        path = "${pkgs.acme-branding-assets}/share/backgrounds/acmeos/default.png";
        fit = "Cover";
      };
      GTK = {
        application_prefer_dark_theme = true;
      };
    };
  };

  # Provide a live session desktop entry (for example Sway or GNOME)
  programs.sway.enable = true;
}
```

Combine all modules in `flake.nix` and expose the ISO image directly under `packages.<system>.iso`:

```nix
# flake.nix excerpt
{
  nixosConfigurations.acme-iso = nixpkgs.lib.nixosSystem {
    system = "x86_64-linux";
    modules = [
      ./modules/iso-base.nix
      ./modules/console-theme.nix
      ./modules/plymouth.nix
      ./modules/greeter.nix
    ];
  };

  packages.x86_64-linux.iso =
    self.nixosConfigurations.acme-iso.config.system.build.isoImage;
}
```

---

## Failure modes and diagnostics

1. **Plymouth falls back to three text dots**
   - *Symptom*: No graphical splash appears; only `[ ... ]` or three squares render during boot.
   - *Cause*: Framebuffer/DRM driver (`virtio_gpu`, `i915`, `amdgpu`) was not loaded in stage 1, or `splash` is missing from `boot.kernelParams`.
   - *Fix*: Add the GPU KMS driver to `boot.initrd.kernelModules` and verify `boot.initrd.systemd.enable = true;`.
2. **Greeter fails to launch under QEMU**
   - *Symptom*: Black screen after Plymouth exits; `journalctl -u greetd` reports `Failed to open DRM device` or `No outputs found`.
   - *Fix*: Boot QEMU with `-device virtio-vga-gl -display gtk,gl=on` (or `-vga virtio`) instead of legacy `-vga std` / Cirrus, which lack modern KMS/Wayland support.
3. **ISO build fails with `volumeID` error**
   - *Symptom*: `xorriso` aborts with `Volume ID too long`.
   - *Fix*: Shorten `isoImage.volumeID` to 32 characters or fewer, using only uppercase letters, digits, and underscores.
4. **SquashFS creation runs out of `/tmp` space**
   - *Symptom*: `mksquashfs` fails with `No space left on device`.
   - *Fix*: Ensure the Nix daemon's `TMPDIR` (usually `/var/tmp` or `/tmp`) has at least 10 GiB free, and avoid mounting `/tmp` as a small `tmpfs` on build hosts.

---

## Verification

Build the ISO image and boot it in QEMU/KVM with UEFI firmware (`OVMF`):

```bash
# Build the ISO derivation
nix build .#iso

# Locate the generated .iso file
ISO_PATH=$(echo ./result/iso/*.iso)
echo "Built ISO: $ISO_PATH"

# Boot in QEMU with UEFI + VirtIO GPU (requires qemu_kvm / OVMF)
nix shell nixpkgs#qemu nixpkgs#OVMF -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 4 \
  -bios "$(nix build --no-link --print-out-paths nixpkgs#OVMF.fd)/FV/OVMF.fd" \
  -device virtio-vga-gl \
  -display gtk,gl=on \
  -cdrom "$ISO_PATH" \
  -boot d
```

Inside the booted VM, verify Plymouth and `greetd` logs from a TTY (`Ctrl+Alt+F2`):

```bash
journalctl -b -u plymouth-start.service --no-pager
journalctl -b -u greetd.service --no-pager
cat /etc/os-release
```
