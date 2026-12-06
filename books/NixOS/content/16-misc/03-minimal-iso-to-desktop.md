---
title: Minimal ISO to a Desktop
---

# Minimal ISO to a Desktop

Bootstrapping a NixOS workstation from the minimal installation ISO (`nixos-minimal-*.iso`) avoids opaque GUI installers and establishes a reproducible, flake-managed system from the first boot. The minimal ISO provides only a Linux kernel, `systemd`, basic disk and network utilities, and the Nix toolchain—everything else is declared in configuration and materialized into `/mnt` before rebooting.

## Stage 1: Live Environment and Network Setup

After booting the minimal ISO in UEFI mode, verify that EFI variables are exposed before partitioning:

```bash
ls /sys/firmware/efi/efivars
```

If that directory does not exist, the machine booted in legacy BIOS/CSM mode; reboot and select the UEFI boot entry in firmware settings.

Wired Ethernet interfaces acquire an address automatically via DHCP. For Wi-Fi on the minimal ISO, use `wpa_supplicant` via the interactive `wpa_cli` helper or a temporary configuration:

```bash
sudo systemctl start wpa_supplicant
sudo wpa_cli
# Inside wpa_cli:
# > add_network
# > set_network 0 ssid "YourSSID"
# > set_network 0 psk "YourPassphrase"
# > enable_network 0
# > quit
```

Verify connectivity and clock synchronization before touching disks or fetching flakes (TLS verification fails if the hardware clock is far behind):

```bash
timedatectl status
ping -c 3 cache.nixos.org
```

> [!TIP]
> If you prefer working from another machine with a full terminal and clipboard, set a temporary password for the `nixos` user (`passwd`) and enable SSH (`sudo systemctl start sshd`), then complete the entire installation over SSH.

## Stage 2: Partitioning and Filesystem Layout

For modern NVMe workstations, a GPT layout with a 1 GiB EFI System Partition (ESP) and a LUKS2-encrypted Btrfs root (or ext4) prevents `/boot` exhaustion across dozens of NixOS generations.

You can partition imperatively with `parted` or declaratively with `disko`. Below is a clean imperative setup for `/dev/nvme0n1` using LUKS2 + Btrfs subvolumes:

```bash
DISK=/dev/nvme0n1

sudo parted -s "$DISK" -- mklabel gpt
sudo parted -s "$DISK" -- mkpart ESP fat32 1MiB 1025MiB
sudo parted -s "$DISK" -- set 1 esp on
sudo parted -s "$DISK" -- mkpart cryptroot 1025MiB 100%

sudo mkfs.fat -F 32 -n EFI "${DISK}p1"

sudo cryptsetup luksFormat --type luks2 "${DISK}p2"
sudo cryptsetup open "${DISK}p2" cryptroot
sudo mkfs.btrfs -L nixos /dev/mapper/cryptroot
```

Create Btrfs subvolumes so `/nix`, `/home`, and `/var/log` can be snapshotted or excluded independently:

```bash
sudo mount /dev/mapper/cryptroot /mnt
sudo btrfs subvolume create /mnt/@
sudo btrfs subvolume create /mnt/@home
sudo btrfs subvolume create /mnt/@nix
sudo btrfs subvolume create /mnt/@log
sudo umount /mnt

MOUNT_OPTS="compress=zstd,noatime"
sudo mount -o "subvol=@,${MOUNT_OPTS}" /dev/mapper/cryptroot /mnt
sudo mkdir -p /mnt/{boot,home,nix,var/log}
sudo mount -o "subvol=@home,${MOUNT_OPTS}" /dev/mapper/cryptroot /mnt/home
sudo mount -o "subvol=@nix,${MOUNT_OPTS}" /dev/mapper/cryptroot /mnt/nix
sudo mount -o "subvol=@log,${MOUNT_OPTS}" /dev/mapper/cryptroot /mnt/var/log
sudo mount -o umask=0077 "${DISK}p1" /mnt/boot
```

Setting `umask=0077` on `/boot` prevents `systemd-boot` warnings about world-readable random seeds.

## Stage 3: Generating Hardware Config and Flake Scaffolding

Generate the hardware configuration while `/mnt` is mounted so `nixos-generate-config` records the exact LUKS UUIDs, subvolume mount options, and `initrd.availableKernelModules`:

```bash
sudo nixos-generate-config --root /mnt
```

Inspect `/mnt/etc/nixos/hardware-configuration.nix` to confirm that `boot.initrd.luks.devices."cryptroot".device` points to `/dev/disk/by-uuid/...` rather than a transient `/dev/nvme0n1p2` path.

Create a flake-based configuration in `/mnt/etc/nixos/flake.nix`:

```nix
{
  description = "Workstation NixOS Flake";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs, ... }: {
    nixosConfigurations.workstation = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        ./hardware-configuration.nix
        ./configuration.nix
      ];
    };
  };
}
```

## Stage 4: Declaring the Desktop Layer

Replace `/mnt/etc/nixos/configuration.nix` with a complete base + Wayland desktop configuration. The example below configures `systemd-boot`, `NetworkManager`, PipeWire audio, hardware graphics acceleration, and GNOME (or swap `desktopManager.gnome` and `displayManager.gdm` for `desktopManager.plasma6` and `displayManager.sddm`):

```nix
{ config, pkgs, ... }:

{
  imports = [ ];

  boot.loader.systemd-boot.enable = true;
  boot.loader.systemd-boot.configurationLimit = 10;
  boot.loader.efi.canTouchEfiVariables = true;

  # Latest kernel is recommended for 2025-2026 laptops and GPUs
  boot.kernelPackages = pkgs.linuxPackages_latest;

  networking.hostName = "workstation";
  networking.networkmanager.enable = true;

  time.timeZone = "UTC";
  i18n.defaultLocale = "en_US.UTF-8";

  # Enable Flakes and modern nix CLI permanently
  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };

  # Graphics and firmware
  hardware.enableRedistributableFirmware = true;
  hardware.graphics.enable = true;
  hardware.bluetooth.enable = true;

  # Wayland Desktop (GNOME)
  services.xserver.enable = true;
  services.displayManager.gdm.enable = true;
  services.desktopManager.gnome.enable = true;

  # Audio via PipeWire
  services.pulseaudio.enable = false;
  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    alsa.support32Bit = true;
    pulse.enable = true;
  };

  # User account
  users.users.alice = {
    isNormalUser = true;
    extraGroups = [ "wheel" "networkmanager" "video" ];
    initialPassword = "changeme";
  };

  environment.systemPackages = with pkgs; [
    git
    vim
    curl
    ghostty
    firefox
  ];

  system.stateVersion = "25.11";
}
```

> [!WARNING]
> If you initialize a Git repository inside `/mnt/etc/nixos`, Nix Flakes will ignore any file that is not tracked by Git. Always run `git add .` before `nixos-install` or `nixos-rebuild`, or you will hit `error: path '/nix/store/...-source/hardware-configuration.nix' does not exist`.

## Stage 5: Installing and Booting into the Desktop

Run `nixos-install` targeting the flake output. Passing `--no-root-passwd` keeps root login locked while relying on `alice` in `wheel` for `sudo`:

```bash
sudo nixos-install \
  --extra-experimental-features "nix-command flakes" \
  --flake /mnt/etc/nixos#workstation \
  --no-root-passwd
```

Once installation completes cleanly, unmount `/mnt`, close the LUKS volume cleanly, and reboot:

```bash
sudo umount -R /mnt
sudo cryptsetup close cryptroot
sudo reboot
```

Remove the installation USB when prompted. On first boot, `systemd-boot` prompts for the LUKS2 passphrase, mounts the Btrfs subvolumes, and launches GDM into a full Wayland session. Log in as `alice` and immediately change the initial password with `passwd`.

For ongoing desktop updates, manage `/etc/nixos` in Git and rebuild declaratively:

```bash
cd /etc/nixos
nix flake update
sudo nixos-rebuild switch --flake .#workstation
```

## Failure Modes and Recovery

| Failure Mode | Symptom | Fix |
| :--- | :--- | :--- |
| **Untracked file in Git flake** | `error: getting status of ...` or missing `hardware-configuration.nix` during install. | Run `git -C /mnt/etc/nixos add -A` before `nixos-install`, or avoid `git init` until after installation. |
| **ESP `/boot` runs out of space** | `nixos-rebuild switch` fails copying `initrd` or kernel to `/boot`. | Allocate at least 1 GiB for the ESP at install time and set `boot.loader.systemd-boot.configurationLimit = 10;`. |
| **Dropped into emergency shell on boot** | `cryptroot` or NVMe device not found in Stage 1. | Boot the minimal ISO, open LUKS, mount `/mnt`, verify `boot.initrd.availableKernelModules` includes `nvme`, `xhci_pci`, and `usb_storage`, then run `nixos-install` again. |
| **No audio or PipeWire conflict** | Dummy output in desktop settings or evaluation assertion failure. | Ensure `services.pulseaudio.enable = false;` when enabling `services.pipewire.pulse.enable = true;`. |
| **Screen sharing fails on Wayland** | Browser or OBS shows black window on `wlroots`/Hyprland/Sway. | Enable `xdg.portal.enable = true;` and install the matching portal backend (`xdg-desktop-portal-wlr` or `xdg-desktop-portal-hyprland`). |
