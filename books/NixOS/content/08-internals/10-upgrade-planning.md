---
title: Upgrade planning
---

# Upgrade planning

Production NixOS upgrades succeed or fail before `switch-to-configuration` ever runs. Unlike imperative distributions where package managers mutate `/usr` in place, NixOS builds an entire target closure alongside the running system and swaps `/run/current-system` atomically. The risk in NixOS upgrades is rarely a half-unpacked binary; it is unhandled state migration, unexpected service restarts, kernel/initrd ABI skew, or silent option semantic changes between release branches.

## Pinning `system.stateVersion` vs. upgrading releases

A common operational mistake is incrementing `system.stateVersion` when moving from NixOS 24.11 to 25.05 or 25.11. These two concepts are orthogonal:

- **Release branch (`nixpkgs` input)**: Controls package versions, systemd, the Linux kernel, and module implementations. Updating `nixpkgs` in `flake.lock` upgrades the system.
- **`system.stateVersion`**: Records the NixOS release on which the host's stateful data directories (such as `/var/lib/postgresql`, UID/GID allocations, or default firewall/networking behaviors) were first initialized.

Modules inspect `config.system.stateVersion` with `lib.versionOlder` to preserve backward-compatible on-disk layouts. Changing `system.stateVersion` on a live host can silently switch a database data directory path or alter default daemon settings, causing data loss or boot failures.

> [!CAUTION]
> Never bump `system.stateVersion` as part of a routine NixOS release upgrade. Only change it after manually migrating every affected stateful service and verifying each `stateVersion`-gated option in `nixpkgs`.

To audit which modules in your active configuration branch on `stateVersion`, evaluate or search `nixpkgs` for `stateVersion` references:

```bash
nix eval --raw .#nixosConfigurations.prod-web-01.config.system.stateVersion
```

## Pre-flight closure diffing

Before touching a live node, build the target system closure on a CI runner or build host and inspect the exact delta against the currently booted or active system.

### Updating lockfiles deterministically

Update `nixpkgs` and related inputs in an isolated branch and commit the lockfile so every evaluation is auditable:

```bash
git checkout -b upgrade/nixos-25.11
nix flake update nixpkgs
git add flake.lock
git commit -m "flake.lock: bump nixpkgs to nixos-25.11"
```

If your flake pulls multiple inputs that each declare their own `nixpkgs`, verify that `inputs.<name>.inputs.nixpkgs.follows = "nixpkgs"` is set consistently. Duplicate `nixpkgs` instances in `flake.lock` multiply evaluation memory and can cause subtle library mismatches across modules.

### Inspecting derivation and closure deltas

Build the target `toplevel` derivation without activating it, then compare it with `/run/current-system`:

```bash
nix build .#nixosConfigurations.prod-web-01.config.system.build.toplevel -o result-upgrade
nix store diff-closures /run/current-system ./result-upgrade
```

`nix store diff-closures` prints every added, removed, or version-changed package in the runtime closure, along with the net closure size delta. For a human-readable package summary grouped by version bump, `nvd` (Nix Version Diff) highlights major version jumps that require manual migration:

```bash
nix run nixpkgs#nvd -- diff /run/current-system ./result-upgrade
```

Pay close attention to:

| Component | Upgrade Risk | Required Action |
| :--- | :--- | :--- |
| `linux-*` / `systemd` | Requires reboot; stage-1 initrd changes | Schedule maintenance window; verify `/boot` free space |
| `postgresql-*` | On-disk cluster format incompatibility | Dump/restore or run `pg_upgrade` before switching |
| `openssh` / `openssl` | Deprecated ciphers or host key algorithms | Test SSH login in a VM test before fleet rollout |
| `iptables` / `nftables` | Firewall rule syntax or table changes | Verify `networking.nftables.enable` and open ports |

## Dry-activating and reboot detection

Even when `toplevel` builds cleanly, activation scripts and systemd unit transitions can fail at runtime. Use `dry-activate` on a staging clone or target host to see which systemd units NixOS plans to stop, restart, or reload:

```bash
sudo ./result-upgrade/bin/switch-to-configuration dry-activate
```

Review the output for unexpected restarts of stateful daemons (`postgresql.service`, `docker.service`, `tailscaled.service`) or network-critical units (`systemd-networkd.service`). For details on how NixOS decides between reload and restart, see [Activation, reload, restart, and deprecation](../03-nixos-host/12-activation-reload-restart-deprecation.md).

### Staging with `boot` vs. `test` vs. `switch`

1. **`nixos-rebuild test --flake .#prod-web-01`**: Activates the new configuration immediately without adding a bootloader entry. If a firewall or SSH regression locks you out, a power cycle reverts to the previous working generation.
2. **`nixos-rebuild boot --flake .#prod-web-01`**: Writes the new bootloader entry and updates `/nix/var/nix/profiles/system`, but leaves the running kernel and services untouched until reboot. This is the safest path for kernel, `systemd`, or `glibc` major upgrades.
3. **`nixos-rebuild switch --flake .#prod-web-01`**: Both updates the bootloader entry and activates immediately.

To determine programmatically whether a host requires a reboot after `switch` or `boot`, compare the booted kernel and initrd store paths against the current system profile:

```bash
if [ "$(readlink /run/booted-system/kernel)" != "$(readlink /run/current-system/kernel)" ] || \
   [ "$(readlink /run/booted-system/initrd)" != "$(readlink /run/current-system/initrd)" ]; then
  echo "Reboot required: kernel or initrd changed"
fi
```

## Fleet rollout and rollback gates

For multi-node fleets, pair NixOS generations with an automated watchdog so a broken network configuration cannot permanently strand a remote host:

- **Canary first**: Promote the new `flake.lock` to a single non-critical canary node (or staging VM built from the exact same NixOS module profile) and run `nixosTests` integration suites in CI.
- **ESP capacity check**: Before `nixos-rebuild boot`, verify `/boot` has at least 150–250 MB free; full `/boot` partitions abort activation mid-way when copying kernels and initrds (see [Boot partition full](../03-nixos-host/19-boot-partition-full.md)).
- **Magic rollback**: Tools such as `deploy-rs` activate the new profile and wait for a confirmation heartbeat over SSH; if the SSH check fails within the timeout window, the target automatically reverts to the prior generation.

## Failure modes during major upgrades

- **Removed or renamed options**: `nixpkgs` removes deprecated options across releases via `mkRemovedOptionModule`. Evaluation fails immediately with an explicit migration error—resolve these in a dedicated PR before testing runtime behavior.
- **Database major version jumps**: Upgrading `services.postgresql.package` from 16 to 17 without migrating `/var/lib/postgresql` causes `postgresql.service` to fail on startup because the `PG_VERSION` file on disk does not match the binary. Pin `services.postgresql.package` explicitly during OS upgrades and perform database major-version upgrades as a separate, rehearsed maintenance step.
- **Overlay breakage**: Custom overlays that patch upstream derivations (`overrideAttrs`) often fail to apply when upstream patches or build systems (e.g., Meson or CMake flags) change between releases. Keep overlays minimal and test them with `nix flake check`.
