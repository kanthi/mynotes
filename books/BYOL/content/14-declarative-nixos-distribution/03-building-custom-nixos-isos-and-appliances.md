# Building Custom NixOS ISOs and Appliances

Because a NixOS configuration evaluates to a complete, self-contained closure in `/nix/store`, generating bootable live ISOs, cloud VM images, and embedded appliances requires no imperative `chroot` scripts or loopback image mutations. Upstream `nixpkgs` provides image-builder modules that assemble SquashFS filesystems, EFI System Partitions, and `xorriso` ISO images as pure derivations.

## Declarative Live ISOs

Importing `nixos/modules/installer/cd-dvd/installation-cd-minimal.nix` (or `iso-image.nix` directly for a completely custom environment without NixOS installer tooling) exposes `config.system.build.isoImage`.

```nix
# hosts/kestrel-iso/configuration.nix
{ config, lib, pkgs, modulesPath, ... }:

{
  imports = [
    "${modulesPath}/installer/cd-dvd/installation-cd-minimal.nix"
  ];

  networking.hostName = "kestrel-live";
  isoImage.volumeID = "KESTREL_2605_X86_64";
  isoImage.squashfsCompression = "zstd -Xcompression-level 15";

  # Pre-populate SSH keys for headless rescue or automated provisioning
  users.users.nixos.openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleKeyForAutomatedProvisioning"
  ];

  # Include custom diagnostics and offline install dependencies
  environment.systemPackages = with pkgs; [
    curl
    jq
    nvme-cli
    parted
    tcpdump
  ];

  # Embed an additional flake or target closure inside the ISO's /nix/store
  # so air-gapped installs succeed without network access
  isoImage.storeContents = [
    pkgs.hello
  ];
}
```

Expose the ISO in `flake.nix` as a `nixosConfigurations` entry and build it with a single command:

```bash
# Build the bootable ISO derivation
nix build .#nixosConfigurations.kestrel-iso.config.system.build.isoImage

# Locate the resulting ISO inside ./result/iso/
ls -lh result/iso/
```

Test the generated ISO immediately in QEMU with UEFI firmware:

```bash
qemu-system-x86_64 \
  -m 2048 \
  -enable-kvm \
  -bios /usr/share/edk2/x64/OVMF.4m.fd \
  -cdrom result/iso/*.iso \
  -nographic \
  -serial mon:stdio
```

> [!TIP]
> During rapid iteration, set `isoImage.squashfsCompression = "lz4";` or `"zstd -Xcompression-level 3"`. High-ratio `xz` or `zstd -19` compression can spend several minutes compressing the rootfs on every test build; reserve maximum compression for release CI.

## Appliance Images with `systemd-repart` and `disko`

For cloud VMs, edge appliances, and single-board computers, distributions increasingly ship pre-partitioned raw GPT disk images rather than interactive installers. NixOS supports two complementary declarative mechanisms:

1. **`image.repart` (`nixos/modules/image/repart.nix`)**: Uses `systemd-repart` at build time to construct a reproducible GPT disk image with an ESP, a `dm-verity`-protected `/usr` partition, and an encrypted or auto-expanding root/state partition on first boot.
2. **`disko` (`nix-community/disko`)**: Declares GPT partitions, LUKS encryption, LVM/ZFS/Btrfs subvolumes, and mount points in Nix, generating both the partitioning script for live installs and standalone `.raw`/`.qcow2` disk images (`config.system.build.diskoImages`).

```nix
# Minimal disko layout for an EFI appliance image
{
  disko.devices.disk.main = {
    type = "disk";
    device = "/dev/vda";
    imageSize = "4G";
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
            type = "filesystem";
            format = "ext4";
            mountpoint = "/";
          };
        };
      };
    };
  };
}
```

### Multi-Format VM and Cloud Outputs

Built-in virtualisation modules (`amazon-image.nix`, `google-compute-image.nix`, `azure-image.nix`, `proxmox-image.nix`) and `nixos-generators` convert any `nixosConfiguration` into `.qcow2`, `.vmdk`, `.vhd`, or ARM64 SD card images (`.img.zst`) with cloud-init and virtio drivers preconfigured.

## Cross-Compilation vs. Emulated and Remote Builds

When building `aarch64-linux` or `riscv64-linux` images from an `x86_64-linux` workstation, choose among three strategies:

1. **Remote builders (`nix.buildMachines`)**: Offload builds over SSH to native ARM64/RISC-V hardware. Fastest and avoids cross-compilation edge cases.
2. **`binfmt_misc` QEMU user-mode emulation**: Enable `boot.binfmt.emulatedSystems = [ "aarch64-linux" ];` on the build host. Nix runs native ARM64 derivations transparently through QEMU user-mode—simple and reliable, though slower for large C++/Rust compiles.
3. **True cross-compilation (`nixpkgs.crossSystem`)**: Set `nixpkgs.buildPlatform = "x86_64-linux"; nixpkgs.hostPlatform = "aarch64-linux";`. Produces fast builds on x86_64, though individual third-party packages may occasionally need cross-compilation fixes.

```bash
# Build an aarch64-linux SD/ISO image from an x86_64 host configured with binfmt_misc
nix build .#nixosConfigurations.kestrel-arm64-iso.config.system.build.isoImage
```

> [!WARNING]
> Building full NixOS ISOs or disk images inside a QEMU/VM builder requires substantial `/tmp` and `/var/lib/nix` space because `mksquashfs` and `systemd-repart` stage multi-gigabyte images during the build. Ensure the build directory is backed by disk rather than a small `tmpfs`, or set `TMPDIR` for the `nix-daemon` service to a volume with at least 20 GiB free.

### Common Failure Modes

- **Boot failure on custom kernels**: Custom `boot.kernelPackages` configurations that strip `iso9660`, `squashfs`, `overlay`, or `vfat` modules prevent the live ISO stage-1 initrd from mounting the SquashFS image. Verify `boot.initrd.supportedFilesystems` includes `"iso9660"`, `"squashfs"`, `"overlay"`, and `"vfat"`.
- **Missing `nixos` user or passwordless `sudo` in custom ISOs**: Importing `iso-image.nix` directly (instead of `installation-cd-minimal.nix`) does not create the `nixos` user or enable serial console autologin. Explicitly define a user with SSH keys or `services.getty.autologinUser` for headless appliances.
- **Unbootable appliance image on bare metal**: VM-oriented profiles often include only `virtio_blk` and `virtio_pci` in `boot.initrd.availableKernelModules`. For bare-metal appliances, include `ahci`, `nvme`, `xhci_pci`, `usb_storage`, and `sd_mod` in `boot.initrd.availableKernelModules`.
