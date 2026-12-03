---
title: Theming, Fonts, and Localization
---

# Theming, Fonts, and Localization

A technically sound display server still fails user expectations if applications render missing glyphs, mismatched toolkit themes, oversized cursors, or broken non-ASCII filenames. Shipping a polished distribution requires coherent configuration across toolkit theme portals, the Fontconfig/FreeType/HarfBuzz text pipeline, system locales, and Wayland input method frameworks.

## Toolkit Theming, Icons, and Cursors

Linux desktops host multiple GUI toolkits simultaneously—GTK 3, GTK 4 (`libadwaita`), Qt 5, Qt 6, and Electron/Chromium. In 2025–2026 distributions, cross-toolkit consistency relies on standardized FreeDesktop portals rather than brittle CSS overrides.

### Dark Mode and Color Schemes via Portals

GTK 4 (`libadwaita`), Qt 6.5+, and Chromium query `org.freedesktop.portal.Settings` (`org.freedesktop.appearance.color-scheme`) over D-Bus to follow light/dark mode dynamically:

* Value `0`: No preference
* Value `1`: Prefer dark appearance
* Value `2`: Prefer light appearance

In GNOME and KDE Plasma, the desktop settings daemon writes this preference and `xdg-desktop-portal-gnome` / `xdg-desktop-portal-kde` broadcasts it. On standalone compositors (Sway, `labwc`, Hyprland), `xdg-desktop-portal-gtk` reads `gsettings`:

```bash
# Set dark mode for GTK 4 / libadwaita and portal-aware Qt6/Chromium apps
gsettings set org.gnome.desktop.interface color-scheme 'prefer-dark'

# Set legacy GTK 3 theme fallback
gsettings set org.gnome.desktop.interface gtk-theme 'Adwaita-dark'

# Verify the portal exposes the setting over D-Bus
busctl --user call org.freedesktop.portal.Desktop \
  /org/freedesktop/portal/desktop \
  org.freedesktop.portal.Settings Read ss \
  org.freedesktop.appearance color-scheme
```

For Qt 5 and Qt 6 applications running outside Plasma, ship `qt6ct` (and `qt5ct`) with `QT_QPA_PLATFORMTHEME=qt6ct` in `/etc/environment`, allowing users to select Fusion/Breeze styles and icon themes without installing the full Plasma desktop.

### Icon and Cursor Consistency

Every distribution **must** install `hicolor-icon-theme` as a hard dependency of GUI stacks; the FreeDesktop Icon Theme specification designates `hicolor` as the mandatory fallback when an application's custom icon is absent from `Adwaita` or `Papirus`. Whenever a package installs icons into `/usr/share/icons/<theme>`, regenerate the cache with `gtk-update-icon-cache -f /usr/share/icons/<theme>`.

Cursor sizing frequently breaks across XWayland and Flatpak boundaries unless both environment variables and `gsettings` agree:

```ini
# /etc/environment
XCURSOR_THEME=Adwaita
XCURSOR_SIZE=24
```

```bash
gsettings set org.gnome.desktop.interface cursor-theme 'Adwaita'
gsettings set org.gnome.desktop.interface cursor-size 24
```

## The Font Rendering Pipeline

Linux text rendering splits responsibilities across three libraries:

1. **FreeType:** Rasterizes vector outlines (TrueType `.ttf`, OpenType `.otf`) into bitmaps, applying hinting instructions to align stems on low-DPI pixel grids.
2. **HarfBuzz:** Performs OpenType text shaping—converting Unicode code points into positioned glyphs, handling ligatures, kerning, Arabic/Indic reordering, and emoji sequences.
3. **Fontconfig:** Matches abstract font requests (such as `monospace` or `sans-serif`) against installed font files using XML rules in `/etc/fonts/conf.d/` and precomputed caches in `/var/cache/fontconfig`.

### Curating a Default Distribution Font Stack

A minimal, internationally capable distribution font stack should include:

* **UI Sans & Serif:** `noto-fonts` or `inter` + `noto-fonts-serif`
* **Monospace:** `jetbrains-mono` or `noto-fonts-mono`
* **Color Emoji:** `noto-fonts-emoji` (COLRv1 / CBDT bitmap color font)
* **CJK Coverage:** `noto-fonts-cjk` (Japanese, Korean, Simplified/Traditional Chinese)

Without explicit Fontconfig rules, monochrome symbol fonts (like `DejaVu Sans`) often intercept emoji code points before `Noto Color Emoji`, rendering black-and-white outlines instead of color emoji. Place a high-priority alias rule in `/etc/fonts/conf.d/60-emoji-fallback.conf`:

```xml
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <alias>
    <family>sans-serif</family>
    <prefer>
      <family>Noto Sans</family>
      <family>Noto Color Emoji</family>
    </prefer>
  </alias>
  <alias>
    <family>monospace</family>
    <prefer>
      <family>JetBrains Mono</family>
      <family>Noto Sans Mono</family>
      <family>Noto Color Emoji</family>
    </prefer>
  </alias>
</fontconfig>
```

Rebuild the cache and verify resolution with `fc-match`:

```bash
fc-cache -fv
fc-match sans-serif
fc-match monospace
fc-match "monospace:charset=1F680"   # Verify rocket emoji resolves to Noto Color Emoji
```

> [!TIP]
> On HiDPI displays (`scale >= 1.5`), aggressive bytecode hinting distorts glyph shapes. Symlink `/usr/share/fontconfig/conf.avail/10-hinting-slight.conf` into `/etc/fonts/conf.d/` and disable subpixel RGB rendering (`10-no-sub-pixel.conf` or grayscale antialiasing) so fractional scaling does not introduce color fringing.

## Locales, Timezones, and `glibc` vs. `musl`

Localization governs character encoding (`LC_CTYPE`), sorting order (`LC_COLLATE`), number/date formatting (`LC_NUMERIC`, `LC_TIME`), and translated message catalogs (`LC_MESSAGES`).

On `glibc`-based distributions, locales are compiled from source definitions in `/usr/share/i18n/locales/` into binary archives (`/usr/lib/locale/locale-archive`):

```bash
# Enable UTF-8 locale in /etc/locale.gen
echo "en_US.UTF-8 UTF-8" >> /etc/locale.gen
locale-gen

# Set system defaults in /etc/locale.conf
cat <<'EOF' > /etc/locale.conf
LANG=en_US.UTF-8
LC_COLLATE=C.UTF-8
EOF
```

Setting `LC_COLLATE=C.UTF-8` preserves case-sensitive, byte-order sorting in `ls` and shell globs while keeping UTF-8 character handling active everywhere else.

By contrast, **`musl` libc** ships built-in `C.UTF-8` support without `locale-gen` or full `LC_TIME`/`LC_NUMERIC` localization tables. Distributions targeting `musl` for desktop use often rely on `musl-locales` for `gettext` translation catalogs while defaulting `LANG=C.UTF-8`.

Configure system timezones via `tzdata` by symlinking `/etc/localtime` (avoid copying the file so `tzdata` package updates apply automatically):

```bash
ln -sf /usr/share/zoneinfo/UTC /etc/localtime
```

## Input Method Frameworks (IME) on Wayland

Users typing CJK, dead-key, or diacritic-heavy scripts require an Input Method Editor such as **`fcitx5`** or **`ibus`**. Historically on X11, distributions set `GTK_IM_MODULE=fcitx`, `QT_IM_MODULE=fcitx`, and `XMODIFIERS=@im=fcitx` globally.

In 2025–2026 Wayland compositors (`kwin_wayland`, `mutter`, `sway`, `Hyprland`) implementing `zwp_text_input_v3` and `zwp_input_method_v2`, the compositor brokers input directly with `fcitx5`:

* **Do not** set `GTK_IM_MODULE=fcitx` globally on Wayland compositors that handle `text-input-v3` natively—doing so bypasses the compositor's popup positioning and can cause duplicated keystrokes.
* **Do** keep `XMODIFIERS=@im=fcitx` for legacy XWayland clients, and pass `--enable-wayland-ime` (or `ozone-platform=wayland`) to Chromium/Electron applications so they use `text-input-v3` directly.

## Common Failure Modes

* **Tofu boxes (`□`) in terminals or browsers:** Caused by missing fallback fonts (`noto-fonts-cjk`, `noto-fonts-emoji`) or a stale `/var/cache/fontconfig`. Verify glyph coverage with `fc-list :charset=<hex-codepoint>`.
* **`C` / `POSIX` locale breaking UTF-8:** Booting with `LANG=C` instead of `LANG=C.UTF-8` or `en_US.UTF-8` causes Python `click`, Perl, and terminal applications to crash on non-ASCII filenames with `UnicodeEncodeError`.
* **Missing tray or app icons:** Occurs when `hicolor-icon-theme` is omitted or `gdk-pixbuf` SVG loaders (`librsvg`) are missing, preventing GTK/Qt from rasterizing `.svg` icons.
