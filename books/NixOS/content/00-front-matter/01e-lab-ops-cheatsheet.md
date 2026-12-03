---
title: Lab 0D — Ops cheatsheet
---

# Lab 0D — Ops cheatsheet (single-server lab)

Operational reference for the single-server NixOS lab defined in [Lab 0A — Journey single-server](01b-lab-journey-single-server.md), [Lab 0B — NixOS dev machine](01c-lab-nixos-dev-machine.md), and [Lab 0C — Elitebook 2570p](01d-lab-elitebook-2570p.md). Commands target the primary guest (`nixlab`), the secondary deployment target (`deploy-a`), and the host hypervisor (`libvirt`/`virsh` default, with `incus` equivalents where applicable).

## Host Hypervisor Operations

Take a snapshot before any risky partitioning (`disko`), bootloader change, or `nixos-rebuild switch` that alters networking or PAM/SSH.

### libvirt / virsh Guest Lifecycle

```bash
# List all guests (running and shut off)
virsh list --all

# Start, gracefully shut down, or force power off
virsh start nixlab
virsh shutdown nixlab
virsh destroy nixlab

# Attach to serial console (exit with Ctrl-])
virsh console nixlab

# Discover guest DHCP lease / IP on the default NAT bridge
virsh domifaddr nixlab
virsh net-dhcp-leases default
```

### libvirt Snapshots

```bash
# Create an offline or live snapshot before major changes
virsh snapshot-create-as nixlab --name pre-disko --description "Before storage refactor"

# List and inspect snapshots
virsh snapshot-list nixlab

# Roll back to a known-good state
virsh snapshot-revert nixlab --snapshotname pre-disko

# Delete old snapshots to reclaim host disk space
virsh snapshot-delete nixlab --snapshotname pre-disko
```

> [!WARNING]
> Live snapshots of VMs running databases (PostgreSQL, SQLite) capture crash-consistent state unless the guest filesystem is quiesced (`--quiesce` with `qemu-guest-agent`). Shut down the guest cleanly before taking baseline snapshots.

### Incus Equivalents (Optional CLI-First Path)

```bash
# List instances and IPs
incus list

# Snapshot, restore, and delete
incus snapshot create nixlab pre-refactor
incus snapshot restore nixlab pre-refactor
incus snapshot delete nixlab pre-refactor

# Open a root shell or serial console
incus exec nixlab -- bash
incus console nixlab
```

## Guest SSH and Remote Deployment

Keep a dedicated `~/.ssh/config` block for lab guests so `nixos-rebuild`, `deploy-rs`, and `colmena` resolve hosts without manual IP lookups.

```text
Host nixlab
  HostName 192.168.122.10
  User ops
  IdentityFile ~/.ssh/id_ed25519_lab
  StrictHostKeyChecking accept-new

Host deploy-a
  HostName 192.168.122.20
  User ops
  IdentityFile ~/.ssh/id_ed25519_lab
  StrictHostKeyChecking accept-new
```

### Remote Rebuild and Store Copy

```bash
# Build locally on the host/workstation and activate on the remote guest
nixos-rebuild switch --flake .#nixlab --target-host ops@nixlab --sudo

# Test a configuration without writing a boot entry (reverts on reboot)
nixos-rebuild test --flake .#nixlab --target-host ops@nixlab --sudo

# Stage configuration for the next reboot without touching running services
nixos-rebuild boot --flake .#nixlab --target-host ops@nixlab --sudo

# Push a closure directly to a guest's Nix store over SSH
nix copy --to ssh://ops@deploy-a .#nixosConfigurations.deploy-a.config.system.build.toplevel
```

> [!TIP]
> If the target guest has limited RAM (such as a 2 GiB `deploy-a` VM), never build Rust, C++, or kernel derivations inside it. Build on the host or workstation and pass `--target-host` without `--build-host`, so only the final binary closure is copied over SSH.

## NixOS Generation and Boot Recovery

Every `nixos-rebuild switch` or `boot` creates a numbered generation symlink under `/nix/var/nix/profiles/system` and registers a bootloader entry.

```bash
# List system generations with NixOS version and kernel details
nixos-rebuild list-generations

# Inspect the profile symlinks directly
ls -l /nix/var/nix/profiles/system*

# Roll back immediately to the previous generation
sudo nixos-rebuild switch --rollback

# Switch to a specific older generation (example: generation 42)
sudo /nix/var/nix/profiles/system-42-link/bin/switch-to-configuration switch
```

### Inspecting Failed Activations

```bash
# Check overall systemd health and failed units
systemctl --failed

# Inspect logs for a specific failing service from the current boot
journalctl -b -u postgresql.service -n 100 --no-pager

# Compare two system closures to see exactly which packages or units changed
nix store diff-closures /nix/var/nix/profiles/system-41-link /nix/var/nix/profiles/system-42-link
```

## Store Hygiene and Emergency Disk Recovery

Lab disks fill up fast when building multiple NixOS generations, container images, and dev shells.

```bash
# Check root, /nix, and /boot (ESP) usage
df -h / /nix /boot

# Measure the total closure size of the running system
nix path-info -Sh /run/current-system

# Find why a heavy package (e.g., gcc orllvm) is in the running system closure
nix why-depends /run/current-system /nix/store/<hash>-gcc-wrapper-*

# Delete generations older than 7 days and run garbage collection
sudo nix-collect-garbage --delete-older-than 7d

# Aggressive cleanup: delete ALL non-current generations (keeps only active/booted)
sudo nix-collect-garbage -d

# Deduplicate identical files across store paths using hardlinks
sudo nix store optimise
```

> [!CAUTION]
> Running `nix-collect-garbage -d` deletes every previous system generation. Verify the current generation is healthy and network-reachable before pruning all rollback targets, and run `sudo /run/current-system/bin/switch-to-configuration boot` afterward to prune stale entries from `/boot`.

## Flake and Evaluation Debugging

```bash
# Validate flake syntax, outputs, and checks without building everything
nix flake check --no-build

# Inspect locked input revisions and timestamps
nix flake metadata

# Update a single flake input without bumping nixpkgs
nix flake update my-input

# Evaluate a specific NixOS option value from the CLI
nix eval .#nixosConfigurations.nixlab.config.services.openssh.enable

# Print a full stack trace and build logs on failure
nixos-rebuild build --flake .#nixlab --show-trace -L

# Read the build log of a failed derivation already in the store
nix log /nix/store/<hash>-failing-pkg.drv
```

## Pre-Flight and Failure-Mode Checklist

| Symptom | Root Cause | Remediation |
| :--- | :--- | :--- |
| `No space left on device` in `/boot` | Old kernels and initrds accumulated in small EFI System Partition (ESP) | Run `sudo nix-collect-garbage --delete-older-than 7d` then `sudo /run/current-system/bin/switch-to-configuration boot` |
| `Host key verification failed` after VM wipe | Guest regenerated `/etc/ssh/ssh_host_*` keys | Remove stale entry with `ssh-keygen -R 192.168.122.10` or pin host keys via `sops-nix` |
| `error: cannot connect to socket at '/nix/var/nix/daemon-socket/socket'` | `nix-daemon` stopped or user lacks group/trusted-user rights | Run `sudo systemctl restart nix-daemon` and verify `nix.settings.trusted-users` |
| `nixos-rebuild` fails with `dirty git tree` or missing file | New `.nix` file not staged in git (flakes only see tracked files) | Run `git add <file>` before evaluating the flake |
| Guest has no IP in `virsh domifaddr` | Guest cloud/minimal image DHCP client inactive or wrong bridge | Attach via `virsh console nixlab`, check `networkctl status` and `systemctl status systemd-networkd` |
| `nix copy` fails with signature error | Target daemon rejects unsigned paths from workstation | Add your signing key to `nix.settings.trusted-public-keys` on target, or sign with `nix key generate-secret` |
