---
title: 'Locales: the Locale Archive, i18n.extraLocales, and the Missing-Locale Crash'
---

# Locales: the Locale Archive, `i18n.extraLocales`, and the Missing-Locale Crash

On traditional Linux distributions, `/usr/lib/locale/locale-archive` is a mutable binary database compiled on the host by `locale-gen`. Because NixOS has no `/usr/lib/locale` and forbids mutable global state, `glibc` resolves locales through a store-built archive referenced by the `LOCALE_ARCHIVE` environment variable. When a requested locale is absent from that archive—or when `LOCALE_ARCHIVE` is unset inside a pure shell or container—applications crash or silently fall back to `POSIX`/`C` ASCII behavior.

## How NixOS Builds and Exposes `LOCALE_ARCHIVE`

NixOS generates the system locale archive using `pkgs.glibcLocales` (or its UTF-8-only subset) and exports its path globally in `/etc/set-environment` and systemd unit environments:

```bash
echo "$LOCALE_ARCHIVE"
# /run/current-system/sw/lib/locale/locale-archive

locale -a
```

By default, NixOS does **not** compile every locale supported by `glibc` because the full archive exceeds 200 MiB. Instead, `i18n.supportedLocales` defaults to only `config.i18n.defaultLocale` (typically `en_US.UTF-8/UTF-8`) and `C.UTF-8/UTF-8`.

### Configuring `i18n.defaultLocale`, `i18n.extraLocales`, and `i18n.supportedLocales`

Use `i18n.defaultLocale` for the system-wide default, `i18n.extraLocaleSettings` to override individual `LC_*` categories (such as 24-hour time or metric units), and `i18n.supportedLocales` (or `i18n.extraLocales`) to include additional locales in the compiled archive:

```nix
{
  i18n.defaultLocale = "en_US.UTF-8";

  i18n.extraLocaleSettings = {
    LC_TIME = "en_GB.UTF-8";
    LC_MEASUREMENT = "en_GB.UTF-8";
    LC_MONETARY = "en_US.UTF-8";
  };

  # Each entry uses the glibc SUPPORTED format: "<locale>/<charmap>"
  i18n.extraLocales = [
    "de_DE.UTF-8/UTF-8"
    "ja_JP.UTF-8/UTF-8"
  ];
}
```

If a multi-tenant workstation or build server must support arbitrary user locales without enumerating them, set `i18n.supportedLocales = [ "all" ];` at the cost of ~220 MiB in the system closure.

> [!NOTE]
> `i18n.extraLocales` appends entries to `i18n.supportedLocales` without overwriting the default `en_US.UTF-8` and `C.UTF-8` entries. Overwriting `i18n.supportedLocales` directly replaces the default list unless you include `defaultLocale` again.

## The Missing-Locale Crash

A missing-locale failure occurs whenever a process calls `setlocale(LC_ALL, ...)` with a locale string that is not compiled into `LOCALE_ARCHIVE`. Common triggers in production include:

1. **SSH `SendEnv` forwarding from client workstations:** OpenSSH clients commonly forward `LANG` and `LC_*` (`SendEnv LANG LC_*`). If a developer connects from a macOS or German-locale laptop (`LC_CTYPE=UTF-8` or `de_DE.UTF-8`) to a NixOS server that only compiled `en_US.UTF-8`, remote commands fail:
   ```text
   perl: warning: Setting locale failed.
   perl: warning: Please check that your locale settings:
       LANGUAGE = (unset),
       LC_ALL = (unset),
       LC_CTYPE = "de_DE.UTF-8",
       LANG = "en_US.UTF-8"
       are supported and installed on your system.
   ```
2. **PostgreSQL `initdb` and database creation:** `initdb --locale=fr_FR.UTF-8` aborts immediately (`invalid locale name "fr_FR.UTF-8"`) if `fr_FR.UTF-8/UTF-8` is absent from `LOCALE_ARCHIVE`.
3. **Pure `nix develop` / `nix-shell --pure` and minimal OCI containers:** Passing `--pure` strips `LOCALE_ARCHIVE` from the environment. Python, Click, and Rust CLI tools that expect UTF-8 fail with `UnicodeEncodeError: 'ascii' codec can't encode characters` or `locale.Error: unsupported locale setting`.

### Fixing Pure Shells and Containers

Inside a flake `devShell` or container image, explicitly export `LOCALE_ARCHIVE` using `pkgs.glibcLocales` (or `pkgs.glibcLocalesUtf8` for a smaller footprint):

```nix
{ pkgs }:
pkgs.mkShell {
  packages = [ pkgs.python3 pkgs.postgresql ];

  LOCALE_ARCHIVE = "${pkgs.glibcLocalesUtf8}/lib/locale/locale-archive";
  LANG = "C.UTF-8";
  LC_ALL = "C.UTF-8";
}
```

For headless servers that should ignore client-forwarded locales over SSH, restrict `AcceptEnv` in `services.openssh.settings` rather than compiling every locale:

```nix
{
  services.openssh.settings.AcceptEnv = "";
}
```

## Collation Upgrades and Failure Modes

- **`glibc` major upgrades and PostgreSQL index corruption:** Locale collation rules (`LC_COLLATE`) are defined by `glibc`, not PostgreSQL. Upgrading NixOS across major `glibc` releases changes sort order for `en_US.UTF-8` and other language-specific locales, silently corrupting PostgreSQL B-tree indexes. Always run `REINDEX DATABASE` after a major `glibc` upgrade, or initialize new clusters with `C.UTF-8` (`--locale=C.UTF-8`) where binary codepoint sorting is acceptable.
- **`LC_ALL` precedence trap:** `LC_ALL` overrides `LANG` and every individual `LC_*` category. Setting `LC_ALL` in `/etc/environment` or a shell profile silently nullifies `i18n.extraLocaleSettings`. Leave `LC_ALL` unset on hosts where per-category settings (`LC_TIME`, `LC_NUMERIC`) are desired, and use it only in hermetic scripts or CI jobs.
- **Wrong entry syntax in `i18n.extraLocales`:** Omitting the charmap suffix (writing `"de_DE.UTF-8"` instead of `"de_DE.UTF-8/UTF-8"`) causes `glibcLocales` derivation builds to fail with `localedef` errors. Check valid `SUPPORTED` strings with:
  ```bash
  grep -E 'de_DE|ja_JP' $(nix eval --raw nixpkgs#glibc.outPath)/share/i18n/SUPPORTED
  ```

For environment variables and system-wide shell setup, see [Packages and Programs](06-packages-and-programs.md) and [Systemd via Nix](07-systemd-via-nix.md).
