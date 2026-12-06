---
title: '08. Project: Declarative Bare-Metal Fleet Provisioner'
---

# Project: Declarative Bare-Metal Fleet Provisioner

Provisioning bare-metal servers manually with USB sticks does not scale across racks or homelab nodes. Combining **iPXE netboot**, **disko** (declarative GPT/LUKS/ZFS/Btrfs partitioning), and **nixos-anywhere** (kexec-based remote installation) turns bare-metal provisioning into a single reproducible command driven directly from your fleet flake.

```text
Bare-metal host ──▶ iPXE / Rescue Linux ──▶ nixos-anywhere (kexec + disko) ──▶ nixos-install
                                                                                    │
Day-2 updates (colmena / deploy-rs) ◀────────── reboot into declarative NixOS ◀─────┘
```

---

## Fleet repository layout

Keep hardware profiles, disk layouts, and host definitions modular so adding a new node requires only a short entry in `hosts/`:

```text
fleet-provisioner/
├── flake.nix
├── flake.lock
├── profiles/
│   ├── common.nix             # SSH keys, nix.settings, firewall, monitoring
│   └── netboot-rescue.nix     # Minimal iPXE netboot rescue image
├── disko/
│   └── nvme-btrfs.nix         # Parameterized declarative disk layout
└── hosts/
    ├── node-01/
    │   ├── default.nix
    │   └── hardware-configuration.nix
    └── node-02/
        └── default.nix
```

---

## Declarative partitioning with `disko`

`disko` replaces imperative `parted`, `mkfs`, and `/etc/fstab` scripts with a single Nix module that both partitions disks at install time and generates `fileSystems.*` options for NixOS:

```nix
# disko/nvme-btrfs.nix
{ device ? "/dev/disk/by-id/nvme-REPLACE_ME", ... }:

{
  disko.devices = {
    disk.main = {
      type = "disk";
      inherit device;
      content = {
        type = "gpt";
        partitions = {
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
              type = "btrfs";
              extraArgs = [ "-f" ];
              subvolumes = {
                "@" = {
                  mountpoint = "/";
                  mountOptions = [ "compress=zstd" "noatime" ];
                };
                "@nix" = {
                  mountpoint = "/nix";
                  mountOptions = [ "compress=zstd" "noatime" ];
                };
                "@var-log" = {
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
}
```

> [!CAUTION]
> Always reference physical drives via `/dev/disk/by-id/...` (or `/dev/disk/by-path/...`) rather than `/dev/sda` or `/dev/nvme0n1`. Kernel device enumeration order can change across reboots when multiple controllers or USB drives are attached.

---

## Building the iPXE netboot rescue image

For machines without an existing Linux OS, boot a minimal NixOS netboot image over iPXE (`netboot-minimal.nix`) containing SSH authorized keys so `nixos-anywhere` can connect immediately:

```nix
# profiles/netboot-rescue.nix
{ modulesPath, ... }:

{
  imports = [
    "${modulesPath}/installer/netboot/netboot-minimal.nix"
  ];

  services.openssh = {
    enable = true;
    settings.PermitRootLogin = "prohibit-password";
  };

  users.users.root.openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... ops-provisioner"
  ];

  system.stateVersion = "26.05";
}
```

Build the netboot artifacts (`bzImage`, `initrd`, and `netboot.ipxe`) from your flake:

```nix
# flake.nix excerpt
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, disko }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      netbootCfg = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [ ./profiles/netboot-rescue.nix ];
      };
    in
    {
      packages.${system}.netboot = pkgs.symlinkJoin {
        name = "netboot-artifacts";
        paths = [
          netbootCfg.config.system.build.netbootRamdisk
          netbootCfg.config.system.build.kernel
          netbootCfg.config.system.build.netbootIpxeScript
        ];
      };

      nixosConfigurations.node-01 = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          disko.nixosModules.disko
          (import ./disko/nvme-btrfs.nix {
            device = "/dev/disk/by-id/nvme-Samsung_SSD_980_PRO_1TB_S5GXNG0R123456";
          })
          ./hosts/node-01/default.nix
        ];
      };
    };
}
```

Serve `./result/` over HTTP/TFTP (for example with `pixiecore` or an internal Nginx + dnsmasq PXE server) and chainload `netboot.ipxe` from DHCP.

---

## Zero-touch provisioning with `nixos-anywhere`

Once the target server is reachable over SSH (either via your iPXE rescue image or a provider's rescue environment), `nixos-anywhere`:

1. Uploads a NixOS `kexec` tarball and boots into an in-memory NixOS installer.
2. Runs `disko` to wipe, partition, and mount the target disks.
3. Copies the evaluated `nixosConfigurations.<host>` closure over SSH and runs `nixos-install`.
4. Injects extra host secrets (such as SSH host keys or `age` decryption keys) via `--extra-files` before rebooting.

```bash
# Prepare pre-generated host SSH keys in a temporary directory
EXTRA=$(mktemp -d)
install -d -m755 "$EXTRA/etc/ssh"
cp secrets/node-01/ssh_host_ed25519_key "$EXTRA/etc/ssh/"
chmod 600 "$EXTRA/etc/ssh/ssh_host_ed25519_key"

# Provision node-01 declaratively from the flake
nix run github:nix-community/nixos-anywhere -- \
  --flake .#node-01 \
  --extra-files "$EXTRA" \
  --generate-hardware-config nixos-generate-config ./hosts/node-01/hardware-configuration.nix \
  root@192.0.2.50
```

> [!TIP]
> Pass `--generate-hardware-config nixos-generate-config ./hosts/node-01/hardware-configuration.nix` on the first run so `nixos-anywhere` captures exact kernel modules (`initrd.availableKernelModules`) and CPU microcode settings back into your Git repository automatically.

---

## Day-2 fleet operations

After initial provisioning, avoid re-running `nixos-anywhere` (which reformats disks). Manage ongoing configuration changes across the fleet using `deploy-rs` or `colmena` with automatic rollback if SSH connectivity drops after activation:

```bash
# Deploy updates to all tagged nodes with deploy-rs
nix run github:serokell/deploy-rs -- .#node-01

# Or apply across a fleet with colmena
nix run nixpkgs#colmena -- apply --on @prod
```

---

## Failure modes and diagnostics

1. **`kexec` fails with `Cannot allocate memory` or Secure Boot error**
   - *Symptom*: `nixos-anywhere` aborts during the kexec stage on a 1 GiB VPS or a Secure Boot–enabled bare-metal server.
   - *Fix*: Disable Secure Boot in UEFI during initial provisioning (re-enable with Lanzaboote afterward), or boot your NixOS iPXE rescue image directly with `--no-reboot` / `--phases disko,install` when already inside a NixOS live environment.
2. **`disko` fails because a partition is busy or mounted**
   - *Symptom*: `wipefs: error: /dev/nvme0n1: probing initialization failed: Device or resource busy`.
   - *Cause*: A previous OS or RAID/LVM volume (`mdadm`, `dm-crypt`) holds a lock on the disk in the rescue environment.
   - *Fix*: Ensure `kexec` runs cleanly (which unmounts host filesystems) or deactivate `vgchange -an` / `mdadm --stop` before running `disko`.
3. **Host boots into emergency shell after `nixos-anywhere` completes**
   - *Symptom*: `Timed out waiting for device /dev/disk/by-id/...` or missing NVMe/SATA controller driver.
   - *Fix*: Verify `hardware-configuration.nix` was imported into `nixosConfigurations.node-01` and includes the storage controller module in `boot.initrd.availableKernelModules`.
4. **iPXE times out fetching `initrd`**
   - *Symptom*: PXE client stalls halfway through downloading the 300+ MiB ramdisk over TFTP.
   - *Fix*: Serve `bzImage` and `initrd` over **HTTP** in `netboot.ipxe` instead of TFTP; iPXE supports HTTP natively at line rate.

---

## Verification

Validate the entire provisioning pipeline safely in an automated QEMU VM before touching physical hardware:

```bash
# 1. Build netboot artifacts and verify netboot.ipxe is generated
nix build .#netboot
ls -lh ./result/

# 2. Dry-run nixos-anywhere inside an ephemeral VM test
nix run github:nix-community/nixos-anywhere -- \
  --flake .#node-01 \
  --vm-test

# 3. Verify the target host configuration evaluates without warnings
nix eval .#nixosConfigurations.node-01.config.system.build.toplevel.drvPath
```
