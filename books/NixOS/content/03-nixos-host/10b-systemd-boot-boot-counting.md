---
title: Automatic boot counting with systemd-boot
---

# Automatic boot counting with systemd-boot

With `boot.loader.systemd-boot.bootCounting` enabled in [NixOS 26.11](https://www.fosslinux.com/165035/nixos-26-11-zokor.htm), `systemd-boot` counts failed boot attempts before automatically moving to a generation that worked. Rather than leaving a headless server or remote workstation stranded at a kernel panic or broken early-boot unit until someone attaches a console, NixOS integrates systemd's [Automatic Boot Assessment](https://systemd.io/AUTOMATIC_BOOT_ASSESSMENT/) directly into generation installation and `loader.conf` selection.

![NixOS 26.11 systemd-boot Automatic Boot Assessment flow showing boot counter decrementing from +3 to +0-3, blessing at boot-complete.target, and automatic fallback to a previous working generation](../../images/diagram-nixos-systemd-boot-counting.svg)

## How Automatic Boot Assessment works in NixOS 26.11

Boot counting splits boot health tracking between `systemd-boot` (before the kernel starts) and `systemd-bless-boot.service` (after userspace finishes coming up):

1. **Counter-tagged entry creation**: When you run `nixos-rebuild boot` or `nixos-rebuild switch` with boot counting enabled, NixOS writes the new generation's Boot Loader Specification entry with a counter suffix—for example `nixos-<content-hash>+3.conf`—and writes both `preferred <entry-id>` and `default nixos-*` into `/boot/loader/loader.conf`.
2. **Decrement on every boot attempt**: On reboot, `systemd-boot` picks the `preferred` entry and renames its file on the ESP to decrement remaining tries and increment completed attempts (`+3` → `+2-1` → `+1-2` → `+0-3`). It also exports the entry path to the OS via the `LoaderBootCountPath` EFI variable.
3. **Blessing a healthy boot**: Once the booted generation reaches `boot-complete.target`, `systemd-bless-boot.service` strips the `+tries-done` counter from the entry filename (renaming it to `nixos-<content-hash>.conf`), permanently marking that generation as **good**.
4. **Automatic fallback on exhaustion**: If the kernel panics, the root filesystem fails to mount, or a hardware watchdog reboots the host before `boot-complete.target` completes, the counter is never cleared. Once tries remaining reach `0` (`+0-3`), `systemd-boot` treats the entry as **bad**, ignores `preferred`, sorts bad entries to the bottom of the list, and resolves `default nixos-*` to the newest generation that worked.

> [!NOTE]
> `preferred` (supported in `systemd-boot >= 260`) is what lets NixOS try a newly built generation while still honouring boot assessment. Without boot counting enabled, `loader.conf` writes only `default <entry-id>`, which boots the latest entry unconditionally even if it repeatedly fails.

## Module options and configuration

NixOS 26.11 exposes two options under `boot.loader.systemd-boot.bootCounting`:

| Option | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `boot.loader.systemd-boot.bootCounting.enable` | `bool` | `false` | Enables Automatic Boot Assessment for `systemd-boot` entries |
| `boot.loader.systemd-boot.bootCounting.tries` | `ints.positive` | `3` | Number of boot attempts given to a freshly written generation before marking it bad |

Enable boot counting alongside `systemd-boot` and a sensible `configurationLimit` so at least several known-good fallback generations stay on the ESP:

```nix
{
  boot.loader.systemd-boot = {
    enable = true;
    configurationLimit = 10;

    bootCounting = {
      enable = true;
      tries = 3; # Default: fall back to a working generation after 3 failed attempts
    };
  };

  boot.loader.efi.canTouchEfiVariables = true;
}
```

### Gating boot blessing on critical services

By default, `systemd-bless-boot.service` runs after `boot-complete.target`. On a remote server or router, reaching `multi-user.target` is not enough if SSH, WireGuard, or network interfaces failed to start. Add explicit ordering and failure dependencies before `boot-complete.target`, and configure a watchdog so a hung boot actually reboots into the next attempt:

```nix
{ pkgs, ... }:

{
  boot.loader.systemd-boot = {
    enable = true;
    configurationLimit = 10;
    bootCounting.enable = true;
  };

  # Ensure hung kernels/boots automatically reboot so tries can decrement
  systemd.settings.Manager = {
    RuntimeWatchdogSec = "30s";
    RebootWatchdogSec = "5min";
  };

  # Require SSH and network reachability before blessing the new generation
  systemd.services.boot-health-check = {
    description = "Verify SSH and uplink before blessing boot";
    after = [ "sshd.service" "network-online.target" ];
    wants = [ "network-online.target" ];
    before = [ "boot-complete.target" ];
    requiredBy = [ "boot-complete.target" ];
    unitConfig.OnFailure = "reboot.target";
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
    };
    script = ''
      ${pkgs.systemd}/bin/systemctl is-active --quiet sshd.service
    '';
  };
}
```

> [!IMPORTANT]
> Boot counting only decrements on **reboot**. If a broken generation hangs indefinitely in stage 1 or fails a service without triggering a reboot, `systemd-boot` never gets a chance to decrement the counter. On unattended servers, pair `bootCounting` with a hardware watchdog (`RuntimeWatchdogSec`) or `OnFailure = "reboot.target"` on a boot health check.

## Entry filename migration in NixOS 26.11

To support Automatic Boot Assessment cleanly, NixOS 26.11 changed `systemd-boot` entry filenames on the ESP/XBOOTLDR partition from `nixos-generation-<n>.conf` to content-hashed filenames:

```text
/boot/loader/entries/
├── nixos-3f9a1c...84b2.conf        # Older generation (blessed good)
├── nixos-91d4e0...c107+2-1.conf    # New generation (2 tries left, 1 attempted)
└── nixos-7a02bf...5e91+0-3.conf    # Previous bad generation (0 tries left, skipped)
```

Existing `nixos-generation-<n>.conf` entries are migrated automatically on your next `nixos-rebuild boot` or `nixos-rebuild switch`. Because filenames are keyed by entry content hash, re-running `nixos-rebuild` preserves the existing counter state of unchanged generations instead of accidentally resetting a bad entry's tries.

## Inspecting and verifying boot counting

After rebuilding with `bootCounting.enable = true` and rebooting, verify the entry metadata and blessing state directly:

```bash
# Inspect boot entries, tries left/done, and good/indeterminate/bad status
bootctl list

# Check loader.conf for preferred + default nixos-* directives
cat /boot/loader/loader.conf
ls -la /boot/loader/entries/

# Confirm systemd-bless-boot marked the current boot as good
systemd-bless-boot status
systemctl status boot-complete.target systemd-bless-boot.service
```

If you need to manually mark a running boot as good or bad during testing (for instance, before wiring an automated health check), use `systemd-bless-boot good` or `systemd-bless-boot bad`.

## Failure modes and operational caveats

| Failure mode | Cause | Prevention & recovery |
| :--- | :--- | :--- |
| External scripts fail to find `nixos-generation-*.conf` | NixOS 26.11 switched ESP entry filenames to `nixos-<content-hash>.conf` | Query entries via `bootctl list --json=pretty` instead of globbing legacy filenames |
| Host never falls back even though `bootCounting` is enabled | Broken generation hangs without rebooting, or `configurationLimit` / `nix-collect-garbage -d` removed all working generations | Configure a hardware watchdog or `OnFailure = "reboot.target"`; keep `configurationLimit >= 5` and never run `nix-collect-garbage -d` before verifying a reboot |
| Fallback generation starts with broken database or service state | Boot fallback reverts `/nix/store`, kernel, and `/etc`, not mutable files under `/var/lib` | Snapshot stateful data before major upgrades; see [Rebuild and generations](03-rebuild-and-generations.md) |
| Boot counting does not apply on Secure Boot UKI or BIOS hosts | `boot.loader.systemd-boot.bootCounting` only configures `systemd-boot` BLS entries (not GRUB or Lanzaboote UKIs) | Verify `boot.loader.systemd-boot.enable = true`; for UKIs or GRUB, rely on deployment-time rollback (`deploy-rs`, `nixos-rebuild test`) |

## Related chapters

- [Boot and hardware](10-boot-and-hardware.md) — bootloader selection, kernel pinning, and UEFI/BIOS configuration
- [Rebuild and generations](03-rebuild-and-generations.md) — `nixos-rebuild` modes, generations, and manual rollbacks
- [Systemd stage 1](16-systemd-stage-1.md) — `boot.initrd.systemd.enable` and early-boot unit diagnostics
- [Boot partition full](19-boot-partition-full.md) — ESP sizing and `configurationLimit` hygiene
- [Automated fleet rollout and disaster recovery](../15-production-capstones/05-automated-fleet-rollout-and-disaster-recovery.md) — combining activation-time rollback with boot counting across a production fleet
