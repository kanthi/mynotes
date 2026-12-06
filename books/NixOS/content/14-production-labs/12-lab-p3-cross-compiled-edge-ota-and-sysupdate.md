---
title: 'Lab P3: Cross-Compiled ARM64 Edge Images, DeviceTree, and systemd-sysupdate OTA'
---

# Lab P3: Cross-Compiled ARM64 Edge Images, DeviceTree, and systemd-sysupdate OTA

Deploying NixOS to fleets of ARM64 edge gateways or single-board computers (SBCs) introduces two constraints absent from x86_64 data centers: build hosts are almost always `x86_64-linux`, and field devices cannot rely on interactive `nixos-rebuild` over unstable cellular or WAN links. This lab builds cross-compiled `aarch64-linux` disk images with custom DeviceTree overlays and configures atomic A/B over-the-air (OTA) updates using `systemd-sysupdate`.

## Cross-Compilation vs. Emulated `binfmt` Builds

Building `aarch64-linux` derivations on an `x86_64-linux` workstation via QEMU user-mode emulation (`boot.binfmt.emulatedSystems = [ "aarch64-linux" ]`) is convenient for small user-space packages, but compiling kernels, LLVM, or Rust crates under QEMU slows builds by 10x to 30x. True cross-compilation (`nixpkgs.buildPlatform = "x86_64-linux"`, `nixpkgs.hostPlatform = "aarch64-linux"`) runs the compiler natively on x86_64 while targeting ARM64.

### Flake Configuration for Cross-Compiled Edge Hosts

Separate the build architecture from the target architecture inside `flake.nix` using `nixpkgs.hostPlatform` and `nixpkgs.buildPlatform`.

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
  };

  outputs = { self, nixpkgs, ... }: {
    nixosConfigurations.edge-gw-arm64 = nixpkgs.lib.nixosSystem {
      system = "aarch64-linux";
      modules = [
        ({ ... }: {
          nixpkgs.buildPlatform = "x86_64-linux";
          nixpkgs.hostPlatform = "aarch64-linux";
        })
        ./hosts/edge-gw-arm64/configuration.nix
      ];
    };
  };
}
```

> [!WARNING]
> Not every package in `nixpkgs` is cross-compilation clean. Certain Python C-extensions, Haskell packages, and proprietary binaries assume `buildPlatform == hostPlatform`. Keep edge closures minimal—strip documentation, compilers, and GUI toolkits—and fall back to a native `aarch64-linux` remote builder (such as an Ampere Altra cloud runner) for any derivation that fails cross-compilation.

## Kernel Customization and DeviceTree Overlays

Industrial ARM64 boards (NXP i.MX8M, Rockchip RK3588, Raspberry Pi CM4) expose hardware buses—SPI, I2C, CAN, and UART—via compiled DeviceTree blobs (`.dtb`) and runtime overlays (`.dtbo`). In NixOS, `hardware.deviceTree` compiles `.dts` source files into `.dtbo` artifacts and installs them into `/boot/dtbs/overlays` for U-Boot or systemd-boot to apply during Stage 0.

```nix
# hosts/edge-gw-arm64/hardware-dt.nix
{ pkgs, ... }:
{
  boot.kernelPackages = pkgs.linuxPackages_6_12;

  hardware.deviceTree = {
    enable = true;
    filter = "*rpi-4-b.dtb";
    overlays = [
      {
        name = "enable-mcp2515-can0";
        dtsText = ''
          /dts-v1/;
          /plugin/;

          / {
            compatible = "brcm,bcm2711";

            fragment@0 {
              target = <&spi0>;
              __overlay__ {
                status = "okay";
                #address-cells = <1>;
                #size-cells = <0>;

                can0: mcp2515@0 {
                  compatible = "microchip,mcp2515";
                  reg = <0>;
                  spi-max-frequency = <10000000>;
                  interrupt-parent = <&gpio>;
                  interrupts = <25 8>;
                  clocks = <&can0_osc>;
                };
              };
            };

            fragment@1 {
              target-path = "/";
              __overlay__ {
                can0_osc: can0_osc {
                  compatible = "fixed-clock";
                  #clock-cells = <0>;
                  clock-frequency = <16000000>;
                };
              };
            };
          };
        '';
      }
    ];
  };

  # Bring up SocketCAN interface declaratively
  systemd.network.networks."40-can0" = {
    matchConfig.Name = "can0";
    linkConfig.RequiredForOnline = "no";
    canConfig = {
      BitRate = 500000;
      RestartSec = "100ms";
    };
  };
}
```

### Validating DeviceTree Compilation

Build only the DeviceTree derivation before building the full image to catch syntax errors in seconds:

```bash
nix build .#nixosConfigurations.edge-gw-arm64.config.hardware.deviceTree.package
ls -la result/broadcom/ result/overlays/
```

## Immutable A/B Partitioning and `systemd-sysupdate`

Traditional `nixos-rebuild switch` mutates `/nix/store` in place and relies on GRUB or `systemd-boot` entries pointing to different store paths. On unattended edge devices, an interrupted download or power loss mid-activation can leave a fragmented store. `systemd-sysupdate` solves this by treating the OS as versioned, immutable partition images—specifically Unified Kernel Images (UKIs) in the ESP and `dm-verity` protected squashfs/erofs `/usr` or root partitions—updated atomically across A/B slots.

### Partition Layout with `systemd-repart`

Use `systemd-repart` to provision A/B root slots and a persistent `/var` partition on first boot from a minimal raw image:

```nix
# hosts/edge-gw-arm64/partitions.nix
{ ... }:
{
  boot.initrd.systemd.enable = true;

  systemd.repart = {
    enable = true;
    partitions = {
      "10-esp" = {
        Type = "esp";
        Format = "vfat";
        SizeMinBytes = "512M";
        SizeMaxBytes = "512M";
      };
      "20-root-a" = {
        Type = "root-arm64";
        Label = "nixos_a";
        SizeMinBytes = "4G";
        SizeMaxBytes = "4G";
        Minimize = "off";
      };
      "30-root-b" = {
        Type = "root-arm64";
        Label = "nixos_b";
        SizeMinBytes = "4G";
        SizeMaxBytes = "4G";
        Minimize = "off";
      };
      "40-var" = {
        Type = "var";
        Format = "ext4";
        SizeMinBytes = "8G";
      };
    };
  };
}
```

### Defining `systemd-sysupdate` Transfer Manifests

`systemd-sysupdate` reads `.transfer` files from `/etc/sysupdate.d/` (or `/usr/lib/sysupdate.d/`), compares the local version against a remote HTTP/S3 manifest (`SHA256SUMS` + `.v` artifacts), downloads the new UKI and root filesystem image into the inactive slot, and sets the boot-loader next-entry.

```nix
# hosts/edge-gw-arm64/sysupdate.nix
{ ... }:
{
  systemd.sysupdate.enable = true;

  systemd.sysupdate.transfers = {
    "10-uki" = {
      Transfer = {
        ProtectVersion = "%A";
      };
      Source = {
        Type = "url-file";
        Path = "https://ota.internal.example.net/edge-arm64/";
        MatchPattern = "edge-gw_@v.efi";
      };
      Target = {
        Type = "regular-file";
        Path = "/EFI/Linux";
        PathRelativeTo = "boot";
        MatchPattern = "edge-gw_@v+@l-@d.efi";
        Mode = "0644";
        InstancesMax = 2;
      };
    };

    "20-root" = {
      Transfer = {
        ProtectVersion = "%A";
      };
      Source = {
        Type = "url-file";
        Path = "https://ota.internal.example.net/edge-arm64/";
        MatchPattern = "edge-gw_@v.root-arm64.raw.xz";
      };
      Target = {
        Type = "partition";
        Path = "auto";
        MatchPattern = "nixos_@v";
        InstancesMax = 2;
      };
    };
  };

  # Automatic boot counting: 3 failed boots roll back to the previous UKI
  boot.loader.systemd-boot.enable = true;
}
```

> [!IMPORTANT]
> `systemd-sysupdate` verifies `SHA256SUMS` and `SHA256SUMS.gpg` by default. Never pass `--verify=no` in production. Embed your release signing public key in `/etc/systemd/import-pubring.gpg` via `environment.etc` so compromised mirrors cannot serve tampered UKIs.

## Building and Publishing the OTA Artifacts

Generate the raw image and UKI artifacts on the x86_64 CI runner, compute `SHA256SUMS`, sign with the offline or HSM-backed release key, and upload to the OTA bucket:

```bash
# Build the cross-compiled system toplevel and UKI
VERSION="2026.12.04.1"
nix build .#nixosConfigurations.edge-gw-arm64.config.system.build.uki -o result-uki
nix build .#nixosConfigurations.edge-gw-arm64.config.system.build.rawImage -o result-img

mkdir -p dist
cp result-uki/*.efi "dist/edge-gw_${VERSION}.efi"
xz -T0 -c result-img/*.raw > "dist/edge-gw_${VERSION}.root-arm64.raw.xz"

(
  cd dist
  sha256sum edge-gw_${VERSION}.* > SHA256SUMS
  gpg --batch --yes --detach-sign --armor -o SHA256SUMS.asc SHA256SUMS
)
```

On the edge node, inspect pending updates and trigger an atomic A/B update:

```bash
# Check available remote versions
systemd-sysupdate list

# Download and stage into the inactive slot, then reboot
systemd-sysupdate update
systemctl reboot
```

After reboot, `systemd-bless-boot.service` marks the new UKI as good once `multi-user.target` is reached. If a bad kernel or broken network configuration prevents boot completion three times in a row, `systemd-boot` automatically falls back to the previous slot.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| Cross-build fails on host Python/Node tool | `Exec format error` or missing host-arch headers during build | Derivation mixes `nativeBuildInputs` and `buildInputs`, running target binaries during build | Move build-time generators to `nativeBuildInputs`; test cross-builds with `nix build --dry-run` first |
| DeviceTree overlay silently ignored | `/dev/can0` missing after boot; `dmesg` shows no `mcp2515` probe | `compatible` string in `.dts` does not match board DTB, or U-Boot `extlinux` / `config.txt` lacks overlay load | Inspect `/sys/firmware/devicetree/base/compatible` and verify overlay appears in `boot` config |
| OTA update loops on rollback | Device boots new slot, reboots 3 times, reverts to old slot | `systemd-bless-boot.service` blocked by a failing `systemd` unit in `multi-user.target` | Keep critical health checks (network + telemetry) in `boot-complete.target` dependencies; inspect `bootctl list` after rollback |
| `systemd-sysupdate` refuses update | `Signature verification failed` or `No matching partition` | Missing `/etc/systemd/import-pubring.gpg` or `nixos_a`/`nixos_b` partition labels mismatched | Verify GPT partition labels with `lsblk -o NAME,PARTLABEL` and test `gpgv` against `SHA256SUMS` manually |

## Image-based updates for long-lived edge systems

For an embedded or edge device, a system image and update mechanism must be planned together. `systemd-repart` can define or grow partitions at deployment time, while `systemd-sysupdate` can deliver versioned images; an A/B layout can retain a previous bootable system if the new one fails. Define signing and integrity verification, power-loss behavior, rollback criteria, and the mutable-data partition before shipping. Long service lifetimes also require preserving toolchain inputs, source revisions, and release artifacts so a future rebuild remains possible. NixOS's declarative image generation can provide the system payload; the update mechanism still needs an explicit trust and recovery design. References: [NixOS for long-lived embedded systems](https://cyberus-technology.de/en/articles/building-embedded-systems-that-last-decades-with-nixos) and [systemd-repart and sysupdate with NixOS](https://x86.lol/generic/2024/08/28/systemd-sysupdate.html).
