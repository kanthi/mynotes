# Plymouth / greeter theme notes (lab)

Plymouth renders the graphical boot splash during Stage 1 (initrd) and holds the framebuffer until the display manager or Wayland greeter takes over. On NixOS, both the theme files and the DRM/KMS kernel modules must be packaged deterministically into the initrd so the splash appears immediately without mode-setting flicker.

## Plymouth Packaging in NixOS

When `boot.plymouth.enable = true` is set, NixOS generates `/etc/plymouth/plymouthd.conf` in the initrd and copies every package listed in `boot.plymouth.themePackages` into the initrd image. Upstream themes frequently hardcode `/usr/share/plymouth/themes/<name>` in their `.plymouth` descriptor; in Nix, those paths must be rewritten to `$out/share/plymouth/themes/<name>` at build time.

```nix
# modules/plymouth-lab.nix
{ pkgs, ... }:

let
  labPlymouthTheme = pkgs.stdenvNoCC.mkDerivation {
    pname = "lab-plymouth-theme";
    version = "0.1.0";
    src = ./plymouth;

    dontBuild = true;

    installPhase = ''
      runHook preInstall
      mkdir -p $out/share/plymouth/themes/lab-distro
      cp -r ./* $out/share/plymouth/themes/lab-distro/
      substituteInPlace $out/share/plymouth/themes/lab-distro/lab-distro.plymouth \
        --replace-fail "@THEME_DIR@" "$out/share/plymouth/themes/lab-distro"
      runHook postInstall
    '';
  };
in
{
  boot.plymouth = {
    enable = true;
    theme = "lab-distro";
    themePackages = [ labPlymouthTheme ];
  };

  # Load GPU KMS driver in Stage 1 so Plymouth renders at native resolution
  boot.initrd.systemd.enable = true;
  boot.initrd.kernelModules = [ "amdgpu" ]; # or "i915" / "nvidia_drm"

  boot.kernelParams = [
    "quiet"
    "splash"
    "boot.shell_on_fail"
    "udev.log_priority=3"
    "rd.systemd.show_status=false"
  ];
}
```

## Writing a Minimal Plymouth Theme Derivation

A script-based Plymouth theme requires two files: a `.plymouth` INI descriptor and a `.script` file.

```ini
# branding/plymouth/lab-distro.plymouth
[Plymouth Theme]
Name=Lab Distro
Description=Minimal centered logo splash for LabOS
ModuleName=script

[script]
ImageDir=@THEME_DIR@
ScriptFile=@THEME_DIR@/lab-distro.script
```

Center the logo dynamically using `Window.GetWidth()` and `Window.GetHeight()` so the splash scales cleanly across 1080p, 1440p, and 4K panels, and handle LUKS passphrase prompts cleanly via `DisplayPasswordCallback`:

```c
// branding/plymouth/lab-distro.script
Window.SetBackgroundTopColor(0.07, 0.08, 0.11);
Window.SetBackgroundBottomColor(0.07, 0.08, 0.11);

logo.image = Image("logo.png");
logo.sprite = Sprite(logo.image);
logo.sprite.SetX(Window.GetWidth() / 2 - logo.image.GetWidth() / 2);
logo.sprite.SetY(Window.GetHeight() / 2 - logo.image.GetHeight() / 2);
logo.sprite.SetOpacity(1);

fun display_password_callback(prompt, bullets) {
    // Render prompt text below the centered logo during LUKS unlock
    prompt_img = Image.Text(prompt, 0.9, 0.9, 0.95);
    prompt_sprite = Sprite(prompt_img);
    prompt_sprite.SetX(Window.GetWidth() / 2 - prompt_img.GetWidth() / 2);
    prompt_sprite.SetY(Window.GetHeight() / 2 + logo.image.GetHeight() / 2 + 24);
}
Plymouth.SetDisplayPasswordFunction(display_password_callback);
```

> [!TIP]
> Avoid `Plymouth.SetRefreshFunction` loops with heavy image scaling per frame inside Stage 1; static centered sprites with an optional subtle spinner keep initrd CPU usage negligible on low-power hardware.

## Greeter and Display Manager Alignment

To achieve a seamless handoff from Plymouth to the login screen without dropping back to a text VT:

1. **Match background colors**: Set the greeter (`greetd` + `regreet`, `gdm`, or `sddm`) background to the exact `#12141c` (`0.07, 0.08, 0.11`) color used by `Window.SetBackgroundTopColor`.
2. **Coordinate `plymouth-quit-wait.service`**: Display managers like GDM and SDDM integrate with `plymouth-deactivate` so Plymouth holds the DRM master until the compositor paints its first frame. For `greetd`, ensure the greeter unit orders `After=plymouth-quit-wait.service` or `Conflicts=plymouth-quit.service` depending on whether your compositor supports smooth DRM handoff.
3. **Suppress kernel console cursor**: Add `vt.global_cursor_default=0` to `boot.kernelParams` if a blinking text cursor briefly appears between GRUB/`systemd-boot` and Plymouth.

## Debugging Initrd Splash Failures

| Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| **Three gray squares instead of theme** | Plymouth fell back to the built-in `text` plugin because `.plymouth` paths pointed to `/usr/share/...` or the PNG was missing. | Inspect the initrd with `lsinitrd /boot/EFI/nixos/*initrd* \| grep plymouth` and verify `ImageDir` and `ScriptFile` resolve to `/nix/store/...`. |
| **Splash appears late (after LUKS prompt)** | KMS driver (`amdgpu`, `i915`, `nouveau`) loaded in Stage 2 instead of Stage 1. | Add the GPU driver to `boot.initrd.kernelModules` and enable `boot.initrd.systemd.enable = true`. |
| **Plymouth hangs or blocks TTY1** | `plymouth-quit.service` never ran or failed before the display manager started. | Check `journalctl -b -u plymouth-start.service -u plymouth-quit.service` and confirm `boot.plymouth.enable` matches a valid `theme` name. |
