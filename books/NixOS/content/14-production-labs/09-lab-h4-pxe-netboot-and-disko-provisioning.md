---
title: 'Lab H4: Zero-Touch PXE Netboot and Disko Bare-Metal Provisioning'
---

# Lab H4: Zero-Touch PXE Netboot and Disko Bare-Metal Provisioning

Manual USB imaging does not scale beyond a handful of servers. A reproducible bare-metal provisioning pipeline combines **NixOS netboot images**, **iPXE over HTTP**, and **Disko** declarative partitioning so any racked server boots from the network, partitions its NVMe drives deterministically, installs the target flake configuration, and reboots into production without interactive input.

## Building a Custom NixOS Netboot Image

NixOS includes `installer/netboot/netboot-minimal.nix`, which produces three outputs: a compressed kernel (`bzImage`), a squashfs-backed `initrd` containing the NixOS live environment, and an `netboot.ipxe` script. Customizing this image in your flake lets you embed operator SSH keys, `disko`, and provisioning tools directly into the live RAM disk.

```nix
# flake.nix (netboot image excerpt)
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, disko, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};

      netbootSystem = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          "${nixpkgs}/nixos/modules/installer/netboot/netboot-minimal.nix"
          disko.nixosModules.disko
          ({ ... }: {
            # Embed SSH key for nixos-anywhere or emergency debugging
            users.users.root.openssh.authorizedKeys.keys = [
              "ssh-ed25519 AAAA... provisioning-operator@lab"
            ];
            services.openssh = {
              enable = true;
              settings.PermitRootLogin = "prohibit-password";
            };
            environment.systemPackages = with pkgs; [
              disko
              git
              nvme-cli
              parted
            ];
            # Avoid OOM on 4-8 GiB nodes when squashfs lives in tmpfs
            systemd.services.sshd.wantedBy = [ "multi-user.target" ];
          })
        ];
      };
    in
    {
      packages.${system}.netboot = pkgs.symlinkJoin {
        name = "nixos-netboot-bundle";
        paths = [
          netbootSystem.config.system.build.netbootRamdisk
          netbootSystem.config.system.build.kernel
          netbootSystem.config.system.build.netbootIpxeScript
        ];
      };
    };
}
```

Build the netboot bundle:

```bash
nix build .#netboot -o result-netboot
ls -lh result-netboot/
# bzImage  initrd  netboot.ipxe
```

## Serving iPXE Over DHCP, TFTP, and HTTP

Standard TFTP transfers blocks synchronously and takes minutes—or times out completely—on a 400+ MB NixOS `initrd`. The production pattern uses TFTP only to chainload **iPXE** (`ipxe.efi` for UEFI, `undionly.kpxe` for legacy BIOS), then fetches `bzImage` and `initrd` over **HTTP** at line rate:

```text
Bare-Metal Node                    Provisioning Server (NixOS)
      │                                     │
      ├── 1. DHCP Discover ────────────────▶│ dnsmasq (DHCP + TFTP)
      │◀─ 2. Offer IP + ipxe.efi ───────────│
      ├── 3. TFTP fetch ipxe.efi ──────────▶│
      │                                     │
      ├── 4. DHCP (iPXE User-Class) ───────▶│ dnsmasq returns http://.../netboot.ipxe
      ├── 5. HTTP GET bzImage + initrd ────▶│ Caddy / Nginx (:80)
      │◀─ 6. Stream 400 MB squashfs ────────│
      └── 7. Boot live NixOS in RAM
```

Configure `dnsmasq` and `caddy` on the provisioning host:

```nix
# hosts/pxe-server/default.nix
{ pkgs, ... }:

let
  ipxeDir = pkgs.symlinkJoin {
    name = "ipxe-tftp-root";
    paths = [
      (pkgs.runCommand "ipxe-bins" { } ''
        mkdir -p $out
        cp ${pkgs.ipxe}/ipxe.efi $out/ipxe.efi
        cp ${pkgs.ipxe}/undionly.kpxe $out/undionly.kpxe
      '')
    ];
  };
in
{
  services.dnsmasq = {
    enable = true;
    settings = {
      interface = "eth1"; # Dedicated provisioning VLAN
      bind-interfaces = true;
      dhcp-range = "10.20.0.100,10.20.0.200,12h";

      enable-tftp = true;
      tftp-root = "${ipxeDir}";

      # Detect iPXE user-class to avoid an infinite iPXE chainload loop
      dhcp-match = [
        "set:ipxe,175"
        "set:efi-x86_64,option:client-arch,7"
        "set:efi-x86_64,option:client-arch,9"
      ];

      dhcp-boot = [
        "tag:!ipxe,tag:efi-x86_64,ipxe.efi"
        "tag:!ipxe,tag:!efi-x86_64,undionly.kpxe"
        "tag:ipxe,http://10.20.0.1/netboot/netboot.ipxe"
      ];
    };
  };

  services.caddy = {
    enable = true;
    virtualHosts."http://10.20.0.1" = {
      extraConfig = ''
        handle_path /netboot/* {
          root * /var/lib/netboot
          file_server
        }
      '';
    };
  };

  networking.firewall = {
    allowedTCPPorts = [ 80 ];
    allowedUDPPorts = [ 67 69 ]; # DHCP + TFTP
  };
}
```

Copy `result-netboot/*` into `/var/lib/netboot/` and update `netboot.ipxe` so its `kernel` and `initrd` URLs point to `http://10.20.0.1/netboot/bzImage` and `http://10.20.0.1/netboot/initrd`.

## Declarative Disk Partitioning with Disko

`disko` turns disk layouts into a Nix module that both formats the drive during installation and generates `fileSystems.*` entries for the installed NixOS configuration. Always bind to `/dev/disk/by-id/...` (or `/dev/disk/by-path/...` for identical chassis slots) rather than `/dev/nvme0n1`, because kernel NVMe enumeration order can change across reboots.

```nix
# hosts/baremetal-01/disko.nix
{ ... }:

{
  disko.devices = {
    disk.main = {
      type = "disk";
      device = "/dev/disk/by-id/nvme-SAMSUNG_MZQL2960HCJR-00A07_S64GNE0R";
      content = {
        type = "gpt";
        partitions = {
          ESP = {
            size = "1G";
            type = "EF00";
            content = {
              type = "filesystem";
              format = "vfat";
              mountpoint = "/boot";
              mountOptions = [ "umask=0077" ];
            };
          };
          luks = {
            size = "100%";
            content = {
              type = "luks";
              name = "cryptroot";
              settings.allowDiscards = true;
              content = {
                type = "btrfs";
                extraArgs = [ "-f" ];
                subvolumes = {
                  "@root" = {
                    mountpoint = "/";
                    mountOptions = [ "compress=zstd" "noatime" ];
                  };
                  "@nix" = {
                    mountpoint = "/nix";
                    mountOptions = [ "compress=zstd" "noatime" ];
                  };
                  "@log" = {
                    mountpoint = "/var/log";
                    mountOptions = [ "compress=zstd" "noatime" ];
                  };
                };
              };
            };
          };
        };
      };
    };
  };
}
```

## Zero-Touch Provisioning via `nixos-anywhere`

Once the bare-metal server boots into the netboot RAM disk (or any existing Linux OS with SSH), `nixos-anywhere` executes the entire `disko` partition/format step, copies the pre-built system closure, injects host secrets, and reboots into the installed NixOS system in one command:

```bash
# Provision baremetal-01 from a workstation or CI runner
nix run github:nix-community/nixos-anywhere -- \
  --flake .#baremetal-01 \
  --extra-files ./secrets/baremetal-01 \
  --disk-encryption-keys /tmp/secret.key ./secrets/baremetal-01-luks.key \
  root@10.20.0.142
```

If the target server is not running the NixOS netboot image yet (for instance, a cloud/colocation provider's Ubuntu rescue environment), `nixos-anywhere` automatically `kexec`s into a minimal NixOS installer in memory before running `disko`.

> [!TIP]
> Validate your `disko.nix` layout before wiping real hardware by running `nix run .#nixosConfigurations.baremetal-01.config.system.build.diskoScript` inside a disposable QEMU VM using `disko`'s `--mode zap_create_mount` test harness.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **Infinite PXE boot loop after install** | UEFI boot order puts PXE NIC ahead of the newly installed NVMe ESP, or `dnsmasq` keeps serving iPXE to that MAC. | Configure UEFI boot order to try NVMe first (PXE only when unformatted) or statically ignore provisioned MACs in `dnsmasq`. |
| **Wrong disk wiped by `disko`** | `/dev/nvme0n1` and `/dev/nvme1n1` swap device names between boots. | Reference `/dev/disk/by-id/...` or `/dev/disk/by-path/...` exclusively in `disko.devices.disk.*.device`. |
| **TFTP transfer stalls or times out** | `dhcp-boot` serves `bzImage`/`initrd` directly over TFTP instead of chainloading iPXE + HTTP. | Verify `dhcp-match = set:ipxe,175` triggers HTTP URLs on the second DHCP request. |
| **Netboot OOM on low-RAM nodes** | Squashfs `initrd` (~450 MB) plus Nix evaluation exceeds available tmpfs on 2 GiB nodes. | Build the target closure on the provisioning server/CI and copy it over via `nixos-anywhere` rather than evaluating on the netbooted node. |
