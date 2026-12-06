---
title: Secure Boot and TPM (awareness)
---

# Secure Boot and TPM (awareness)

Full-disk encryption (LUKS2) protects data at rest when a machine is powered off, but without verified boot an attacker with brief physical access can tamper with the unencrypted `/boot` partition, replace the initrd or kernel, and capture the LUKS passphrase on the next boot. Secure Boot and TPM2 measured boot close that gap by verifying cryptographic signatures before execution and binding disk decryption keys to the exact measured boot state.

## Chain of Trust on NixOS

A verified boot chain links four layers:

1. **UEFI Firmware** verifies the bootloader signature against keys stored in NVRAM (`PK`, `KEK`, `db`, `dbx`).
2. **Unified Kernel Image (UKI)** bundles `systemd-stub`, the Linux kernel, the initrd, and the kernel command line into a single PE binary signed with your Secure Boot key. Signing the UKI prevents an attacker from swapping an initrd or appending `init=/bin/sh` to the kernel command line.
3. **TPM2 Measured Boot** hashes each stage into Platform Configuration Registers (PCRs): firmware and Secure Boot state into PCRs `0–7`, and OS/UKI/kernel command-line measurements into PCRs `8–15`.
4. **Stage-1 `systemd-cryptsetup`** requests the LUKS2 volume key from the TPM2 chip, which releases it only if the current PCR values match the enrolled policy.

> [!NOTE]
> Standard NixOS `systemd-boot` does **not** support Secure Boot out of the box because NixOS generates new kernel, initrd, and boot entry paths on every rebuild. Signing those artifacts dynamically requires **Lanzaboote**.

## Enabling Secure Boot with Lanzaboote

[Lanzaboote](https://github.com/nix-community/lanzaboote) replaces `systemd-boot` as the NixOS boot loader module, generating and signing UKIs automatically during `nixos-rebuild switch` or `boot`.

### Step 1: Generate Secure Boot Keys Before Enabling

Install `sbctl` temporarily and create your local PKI bundle at `/var/lib/sbctl`:

```bash
sudo nix shell nixpkgs#sbctl -c sbctl create-keys
```

### Step 2: Configure the Flake and NixOS Module

Add `lanzaboote` to your `flake.nix` inputs and replace `boot.loader.systemd-boot.enable` with `boot.lanzaboote`:

```nix
{ inputs, lib, pkgs, ... }:
{
  imports = [ inputs.lanzaboote.nixosModules.lanzaboote ];

  # Lanzaboote replaces systemd-boot; force false to avoid module conflicts
  boot.loader.systemd-boot.enable = lib.mkForce false;
  boot.loader.efi.canTouchEfiVariables = true;

  boot.lanzaboote = {
    enable = true;
    pkiBundle = "/var/lib/sbctl";
  };

  environment.systemPackages = [ pkgs.sbctl ];
}
```

### Step 3: Build, Verify, and Enroll Keys

Rebuild with `boot` (or `switch`), verify that all EFI binaries are signed, then reboot into UEFI Setup Mode and enroll your keys:

```bash
sudo nixos-rebuild boot --flake .#myhost
sudo sbctl verify
```

After rebooting into UEFI firmware settings, clear existing Secure Boot keys to enter **Setup Mode**, boot back into NixOS, and enroll your keys:

```bash
# Include --microsoft on laptops/workstations with dGPU, dock, or NVMe Option ROMs
sudo sbctl enroll-keys --microsoft
```

Reboot and confirm Secure Boot is active:

```bash
bootctl status
```

> [!CAUTION]
> Never run `sbctl enroll-keys` without `--microsoft` on consumer laptops, workstations, or servers with discrete GPUs, Thunderbolt controllers, or third-party NICs unless you have verified that none of their UEFI Option ROMs are signed by the Microsoft 3rd Party UEFI CA. Omitting `--microsoft` on such hardware can prevent the display from initializing during POST, leaving you unable to enter UEFI setup.

## TPM2 Integration and LUKS2 Auto-Unlock

With Secure Boot active and `boot.initrd.systemd.enable = true` (systemd stage-1), you can bind LUKS2 decryption to the TPM2 chip:

```nix
{
  boot.initrd.systemd.enable = true;

  security.tpm2 = {
    enable = true;
    pkcs11.enable = true;
    tctiEnvironment.enable = true;
  };
}
```

Enroll the TPM2 device into an existing LUKS2 partition while keeping your recovery passphrase in slot 0:

```bash
# Bind to PCR 0 (firmware), PCR 2 (Option ROMs), PCR 7 (Secure Boot state),
# and PCR 12 (kernel command line)
sudo systemd-cryptenroll \
  --tpm2-device=auto \
  --tpm2-pcrs=0+2+7+12 \
  /dev/nvme0n1p2
```

### Choosing PCRs: Security vs. Upgrade Friction

| PCR | What It Measures | Trade-off on NixOS |
| :--- | :--- | :--- |
| `0`, `2` | UEFI firmware and Option ROMs | Stable until a BIOS/UEFI firmware update. |
| `7` | Secure Boot state and enrolled certificates (`PK`, `KEK`, `db`, `dbx`) | Stable across NixOS rebuilds; breaks if Secure Boot is disabled or `dbx` updates. |
| `11` | Unified Kernel Image sections (kernel, initrd, stub) | Changes on **every** NixOS kernel or initrd rebuild unless using signed PCR policies (`systemd-pcrlock`). |
| `12` | Overridden kernel command line and credentials | Stable if cmdline is baked into the signed UKI. |

> [!WARNING]
> If you bind directly to PCR `4` or `11` without signed PCR policies, every kernel update changes the PCR value and forces a manual LUKS recovery passphrase entry on the next boot. Always retain a strong passphrase or recovery key in a separate LUKS keyslot before enrolling TPM2.

## Failure Modes and Operational Awareness

- **ESP space exhaustion**: Each Lanzaboote UKI bundles kernel + initrd into a single `.efi` file (often 40–80 MiB). Keep `boot.loader.systemd-boot.configurationLimit = 5;` (Lanzaboote honors this setting) on systems with a 512 MiB `/boot` partition.
- **Firmware updates**: Applying a `fwupd` BIOS update changes PCR `0`. Suspend TPM2 auto-unlock or have the LUKS recovery passphrase ready before rebooting into a firmware flash, then re-enroll with `systemd-cryptenroll --wipe-slot=tpm2 --tpm2-device=auto --tpm2-pcrs=0+2+7+12`.
- **Backup of `/var/lib/sbctl`**: Losing `/var/lib/sbctl` does not lock you out of the OS immediately, but you will be unable to sign new UKIs until you re-enter UEFI Setup Mode and enroll a new keypair.

## Secure Boot, TPM measurements, and encrypted disks

Secure Boot checks that the boot chain is signed by an enrolled key; TPM-backed disk unlocking can additionally bind a key to measured boot state. These controls answer different questions and do not remove the need for a recovery key. Before changing firmware key ownership or enrolling custom keys, confirm the machine boots in UEFI mode, understand how the bootloader and kernel are signed, save recovery material offline, and rehearse recovery after a failed update. TPM-bound unlock policy should match the actual PCR measurements and planned firmware updates; otherwise normal updates can lock out the system. References: [Secure Boot and TPM-backed encryption on NixOS](https://jnsgr.uk/2024/04/nixos-secure-boot-tpm-fde/) and [NixOS Secure Boot notes](https://nixos.wiki/wiki/Secure_Boot).
