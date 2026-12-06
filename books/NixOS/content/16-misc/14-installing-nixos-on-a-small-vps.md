# Installing NixOS on a small VPS: a field report

Small virtual private servers—typically 1–2 vCPU, 1–2 GB RAM, and 20–40 GB NVMe storage—break naive NixOS installation workflows. Running `nixos-install` or `nixos-rebuild` directly on a 1 GB host frequently triggers the Linux OOM killer while evaluating `nixpkgs`. Building the system closure on a workstation or CI runner and pushing it over SSH avoids local evaluation completely.

## Architecture for constrained VPS hosts

In 2025–2026 production workflows, `nixos-anywhere` paired with `disko` is the standard path for provisioning small VPS instances without fighting custom ISO uploads:

1. Boot the target VPS into any standard Linux image (Debian, Ubuntu, or the provider's rescue environment) with root SSH access.
2. `nixos-anywhere` uploads a kexec tarball, reboots the VPS into an in-memory NixOS installer kernel, and partitions the disk declaratively using `disko`.
3. Your local machine (or remote builder) evaluates the flake, builds the full NixOS closure, and copies it via `nix copy` over SSH.
4. `nixos-anywhere` runs `nixos-install` against the pre-built store paths and reboots into the installed system.

> [!NOTE]
> If the target VPS is `aarch64-linux` and your workstation is `x86_64-linux`, enable `boot.binfmt.emulatedSystems = [ "aarch64-linux" ];` on your workstation or configure a remote `aarch64-linux` builder before running `nixos-anywhere`.

## Declarative partitioning with disko

On a 20 GB disk with 1 GB RAM, avoid ZFS (ARC memory overhead and module rebuilds) and multi-subvolume complexity unless snapshots are explicitly required. A single GPT layout with a BIOS boot partition (for legacy VPS hypervisors), an EFI System Partition (for UEFI hypervisors), and an `ext4` root partition works across both KVM/QEMU and cloud hypervisors.

```nix
# hosts/vps-edge/disko.nix
{ ... }:
{
  disko.devices = {
    disk.main = {
      type = "disk";
      device = "/dev/vda"; # Verify with lsblk on the target VPS (/dev/sda or /dev/nvme0n1)
      content = {
        type = "gpt";
        partitions = {
          boot = {
            size = "1M";
            type = "EF02"; # BIOS boot partition for GRUB on GPT
          };
          ESP = {
            size = "512M";
            type = "EF00";
            content = {
              type = "filesystem";
              format = "vfat";
              mountpoint = "/boot";
              mountOptions = [ "umask=0077" ];
            };
          };
          root = {
            size = "100%";
            content = {
              type = "filesystem";
              format = "ext4";
              mountpoint = "/";
            };
          };
        };
      };
    };
  };
}
```

For more complex storage layouts, see [Filesystems](../03-nixos-host/11-filesystems.md) and [PXE Netboot and Disko Provisioning](../14-production-labs/09-lab-h4-pxe-netboot-and-disko-provisioning.md).

## Minimal VPS host configuration

A small VPS needs compressed in-memory swap (`zram`), bounded bootloader generations so `/boot` never fills up, and automated store garbage collection.

```nix
# hosts/vps-edge/configuration.nix
{ pkgs, modulesPath, ... }:
{
  imports = [
    (modulesPath + "/profiles/qemu-guest.nix")
    ./disko.nix
  ];

  # Hybrid BIOS + EFI GRUB configuration for maximum hypervisor compatibility
  boot.loader.grub = {
    enable = true;
    efiSupport = true;
    efiInstallAsRemovable = true;
    device = "nodev";
    configurationLimit = 5;
  };

  # Zram swap prevents OOM spikes during systemd service restarts or nix-daemon runs
  zramSwap = {
    enable = true;
    memoryPercent = 50;
  };

  # Keep disk usage bounded on a 20 GB volume
  nix = {
    settings = {
      auto-optimise-store = true;
      experimental-features = [ "nix-command" "flakes" ];
    };
    gc = {
      automatic = true;
      dates = "weekly";
      options = "--delete-older-than 14d";
    };
  };

  # Predictable networking across hypervisor NIC renames
  networking.useDHCP = false;
  systemd.network = {
    enable = true;
    networks."10-wan" = {
      matchConfig.Name = "en* eth*";
      networkConfig = {
        DHCP = "yes";
        IPv6AcceptRA = true;
      };
    };
  };

  services.openssh = {
    enable = true;
    settings = {
      PermitRootLogin = "prohibit-password";
      PasswordAuthentication = false;
    };
  };

  users.users.root.openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleOperatorPublicKey operator@workstation"
  ];

  system.stateVersion = "25.11";
}
```

> [!WARNING]
> Some VPS providers (notably Hetzner Cloud) assign a `/64` IPv6 prefix with an off-subnet link-local gateway (`fe80::1`). If `IPv6AcceptRA` does not configure a default route, add `gateway = [ "fe80::1" ];` and `routes = [ { Gateway = "fe80::1"; GatewayOnLink = true; } ];` inside `systemd.network.networks."10-wan"`.

## Running the installation

Test the flake evaluation and disk layout in a local VM first, or run `nixos-anywhere` directly against the target IP:

```bash
# Dry-run evaluation locally to verify the closure builds before touching the VPS
nix build .#nixosConfigurations.vps-edge.config.system.build.toplevel

# Execute remote kexec + disko + install from the workstation
nix run github:nix-community/nixos-anywhere -- \
  --flake .#vps-edge \
  --target-host root@203.0.113.10
```

Once installed, never run `nixos-rebuild` directly on the VPS. Always build and push from your workstation or CI:

```bash
nixos-rebuild switch \
  --flake .#vps-edge \
  --target-host root@203.0.113.10 \
  --build-host localhost
```

## Failure modes and recovery

### Kexec fails on the provider's stock kernel

Some providers ship hardened or container-based kernels (or old kernels with `CONFIG_KEXEC=n`), causing `nixos-anywhere` to hang or fail during the kexec step.

**Mitigation:** Boot the provider's rescue ISO (Debian/Alpine live environment with standard kernel) and run `nixos-anywhere` against the rescue environment, or use `--kexec` pointing to a rescue-compatible tarball.

### Unreachable host after reboot due to interface naming

If `networking.interfaces.eth0.useDHCP = true` is hardcoded, a kernel or QEMU driver change that names the interface `ens3` or `enp1s0` leaves the VPS offline.

**Mitigation:** Match `en* eth*` in `systemd.network` as shown above, and enable serial console output (`boot.kernelParams = [ "console=ttyS0,115200n8" ];`) so you can inspect boot logs through the provider's VNC/serial console.

### `/boot` partition exhaustion

Even with `configurationLimit = 5`, kernel updates and large initrds can fill a 256 MB ESP if an earlier bootloader left stale artifacts. Size `/boot` to at least `512M` in `disko` and monitor usage; see [Boot Partition Full](../03-nixos-host/19-boot-partition-full.md) for cleanup procedures.

### OOM during remote `nix copy` or activation

On 1 GB RAM hosts, `nix-daemon` can still spike memory when unpacking large closures or running `systemd` daemon-reloads simultaneously. Ensure `zramSwap.enable = true` is active from boot and avoid running heavy services during large upgrades without swap headroom.
