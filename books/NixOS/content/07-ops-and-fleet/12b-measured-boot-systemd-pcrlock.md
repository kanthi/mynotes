---
title: "Measured Boot with UKIs and systemd-pcrlock"
---

# Measured Boot with UKIs and `systemd-pcrlock`

Binding a LUKS2 volume directly to static TPM2 PCRs `4` or `11` breaks on every NixOS kernel or initrd rebuild, while relying on default Secure Boot alone leaves meaningful gaps. On **NixOS 26.11+ (systemd 262+)**, **[nixos-measured-boot](https://github.com/gjolly/nixos-measured-boot)** combines Unified Kernel Images (UKIs) with `systemd-pcrlock` so your TPM2 automatically updates its boot allowlist across `nixos-rebuild` upgrades, retires old generations after reboot, and protects the disk key with a boot-time passphrase.

## Why Default Secure Boot Alone Is Not Enough

Full-disk encryption protects data at rest when a laptop is powered off, but an attacker with physical access to the unencrypted EFI System Partition (ESP) can still tamper with boot artifacts. Default Secure Boot (using Microsoft or OEM keys) falls short in two ways:

1. **Old, vulnerable kernels remain trusted**: UEFI `dbx` and shim SBAT revocations are rarely issued for ordinary kernel CVEs, so a previously signed kernel from weeks or months ago can still boot under Secure Boot.
2. **Unverified initramfs and kernel command lines**: Traditional boot entries load the kernel, initramfs, and command line separately. Because the initramfs prompts for your disk passphrase and runs the first userspace code, swapping in a modified initramfs bypasses kernel-only signing completely.

Bundling the kernel, initramfs, and command line into a single **Unified Kernel Image (UKI)** makes the entire early boot payload a single measurable artifact. Pairing UKIs with a dynamic TPM2 sealing policy ensures the disk can only unseal when booting an explicitly allowed, recently installed NixOS generation.

> [!NOTE]
> **systemd 262+ PIN hardening**: Before systemd 262, a TPM2 PIN only gated access to the TPM unseal operation. Starting in **systemd 262** (shipped in NixOS 26.11), the boot-time passphrase also cryptographically protects the disk encryption key itself—so even a compromised TPM cannot decrypt the disk without your passphrase.

### Residual Gap Without Custom-Key Secure Boot

Measured boot stops a modified OS from **unsealing** your LUKS key, not from **booting** in the first place. If Secure Boot is disabled (or still trusts third-party keys), an attacker with physical access could replace a UKI with a malicious image that displays a fake passphrase prompt. Stealing the PIN alone still requires a **second** physical-access window (restoring the original boot chain so the TPM unseals alongside the captured PIN), which many laptop threat models accept—or you can close that remaining gap by pairing measured boot with custom-key Secure Boot via [Lanzaboote](12-secure-boot-tpm.md).

## How `nixos-measured-boot` Works

The module splits TPM measurements into a **dynamic** UKI allowlist and **static** platform pins:

| PCR(s) | Managed By | What It Pins | Behavior on `nixos-rebuild` |
| :--- | :--- | :--- | :--- |
| **PCR 4** | `systemd-pcrlock` (TPM2 NV index) | `systemd-boot` and the single-file UKI (kernel, initramfs, cmdline) | Updated automatically in the TPM NV index—no LUKS re-enrollment needed |
| **PCR 0** | `systemd-cryptenroll` (static) | UEFI firmware code | Stable until BIOS/UEFI firmware updates |
| **PCR 2** | `systemd-cryptenroll` (static) | External UEFI drivers and Option ROMs (including `Driver####` hooks) | Stable until hardware or Option ROM changes |
| **PCR 12** | `systemd-cryptenroll` (static) | External kernel command-line overrides and credentials | Stable (policy JSON is *not* a UKI companion credential) |
| **PCR 13** | `systemd-cryptenroll` (static) | Initramfs extensions (`sysext`) | Stable unless external initramfs extensions are added |

During early boot, the initramfs mounts the ESP read-only at `/run/boot-policy` just long enough to read `EFI/<entryToken>/pcrlock.json`, then unmounts it before `switch-root`. Storing `pcrlock.json` as a regular file on the ESP avoids altering PCR 12 whenever the policy updates—and restoring an older copy of `pcrlock.json` cannot re-enable a retired UKI because the TPM enforces the active policy directly from its NV index.

## Requirements and Module Options

- **NixOS 26.11+** with **systemd 262+**
- **TPM 2.0** supported by `systemd-pcrlock`
- **`systemd-boot`** enabled (`boot.loader.systemd-boot.enable = true`)
- **LUKS2** root volume declared under `boot.initrd.luks.devices`

| Option | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `boot.measuredBoot.enable` | `bool` | `false` | Enables managed UKIs and `systemd-pcrlock` integration |
| `boot.measuredBoot.espUuid` | `str` | `""` *(required)* | FAT UUID of `/boot` (`findmnt -n -o UUID --mountpoint /boot`) |
| `boot.measuredBoot.luksDevice` | `str` | `"root"` | LUKS mapping name under `boot.initrd.luks.devices` |
| `boot.measuredBoot.entryToken` | `str` | Lowercase `networking.hostName` | Token for UKI filenames (`EFI/Linux/<token>-<hash>.efi`) and `EFI/<token>/pcrlock.json` |
| `boot.measuredBoot.generationLimit` | `int` | `configurationLimit` (or `2`) | Retained managed UKI generations (plus the running UKI during transitions) |

The module sets `boot.loader.systemd-boot.configurationLimit = 2` and `boot.loader.systemd-boot.editor = false` via `lib.mkDefault`.

## Setup and Enrollment Workflow

### 1. Preflight Checks and LUKS Recovery Key

From a trusted boot, verify systemd version, `systemd-pcrlock` support, ESP free space, and enroll a separate LUKS2 recovery key before touching TPM slots:

```bash
luks=/dev/disk/by-uuid/<LUKS_UUID>
sd=/run/current-system/systemd

"$sd/bin/systemd-cryptenroll" --version
sudo "$sd/lib/systemd/systemd-pcrlock" is-supported
findmnt -o TARGET,SOURCE,UUID /boot
df -h /boot
sudo "$sd/bin/systemd-cryptenroll" "$luks"

# Enroll and verify an offline recovery key; keep your original password slot until testing completes
sudo "$sd/bin/systemd-cryptenroll" --recovery-key "$luks"
sudo cryptsetup open --test-passphrase "$luks"
```

### 2. Wire the Flake Module

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
    measured-boot.url = "github:gjolly/nixos-measured-boot";
  };

  outputs = { nixpkgs, measured-boot, ... }: {
    nixosConfigurations.laptop = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        ./configuration.nix
        measured-boot.nixosModules.default
      ];
    };
  };
}
```

```nix
# configuration.nix
{
  boot.loader.systemd-boot.enable = true;

  boot.measuredBoot = {
    enable = true;
    espUuid = "<ESP_UUID>"; # e.g. "48AB-590F"
    # luksDevice = "root";
    # entryToken = "laptop";
  };
}
```

### 3. Boot the First Managed UKI and Initialize the TPM Allowlist

```bash
sudo nixos-rebuild boot --flake .#laptop
bootctl list
sudo bootctl set-oneshot <printed-UKI-filename>
```

Reboot into the managed UKI (unlocking with your existing passphrase), verify `bootctl status`, and initialize the TPM2 NV policy:

```bash
sudo nixos-measured-boot initialize
```

> [!IMPORTANT]
> Store the **policy recovery PIN** printed by `nixos-measured-boot initialize` separately from your **LUKS recovery key**. The policy recovery PIN authorizes updates to the TPM NV index if the allowlist ever falls out of sync. If strict prediction fails, inspect `sudo /run/current-system/systemd/lib/systemd/systemd-pcrlock log` to identify the unexpected PCR 4 event.

### 4. Enroll the TPM2 Slot and Verify Both Unlock Paths

While booted into the managed UKI, inspect static PCRs `0`, `2`, `12`, and `13`, then enroll the TPM2 slot with a **distinct** TPM passphrase (so password fallback cannot mask a broken TPM unlock):

```bash
luks=/dev/disk/by-uuid/<LUKS_UUID>
sd=/run/current-system/systemd

sudo "$sd/bin/systemd-analyze" pcrs 0 2 12 13
sudo "$sd/bin/systemd-cryptenroll" \
  --tpm2-device=auto \
  --tpm2-with-pin=yes \
  --tpm2-pcrlock=/var/lib/nixos-measured-boot/pcrlock.json \
  --tpm2-pcrs=0:sha256+2:sha256+12:sha256+13:sha256 \
  --tpm2-public-key= \
  "$luks"
```

Verify both paths before wiping your old password slot:

1. **Normal measured boot**: Reboot into the managed UKI, enter your new TPM passphrase, and confirm `journalctl -b -u systemd-cryptsetup@<luksDevice>.service` logs `Automatically discovered security TPM2 token unlocks volume.`
2. **Recovery boot**: Reboot into a standard (non-UKI) NixOS entry and unlock with your LUKS recovery key. Because PCR 4 differs, `nixos-measured-boot.service` recognizes a recovery boot and leaves the TPM policy untouched.
3. **Promote and clean up**: Reboot back into the managed UKI, run `sudo bootctl set-default <UKI-filename>`, and optionally remove the original password-only slot with `sudo "$sd/bin/systemd-cryptenroll" --wipe-slot=<old-slot> "$luks"`.

## Upgrades, Retirement, and Recovery

On every subsequent `sudo nixos-rebuild boot` (or `switch`), the `systemd-boot` hook builds UKIs for retained generations, adds the new UKI to the TPM NV policy, writes the updated `pcrlock.json` to the ESP, and makes the new UKI default. If the currently running UKI falls outside `generationLimit`, it stays in both the TPM policy and boot menu until you reboot into a retained UKI; on that next boot, `nixos-measured-boot.service` updates the TPM policy **first** and then deletes the retired UKI file.

Verify policy rotation after an upgrade:

```bash
journalctl -b -u nixos-measured-boot.service
bootctl list
```

- **Interrupted update (power loss)**: Boot a retained UKI with your LUKS recovery key and run `sudo nixos-measured-boot refresh` to reconcile the ESP from `/var/lib/nixos-measured-boot`.
- **Firmware, hardware, or systemd upgrades**: BIOS updates, PCIe/Option ROM changes, and major systemd upgrades can shift static PCRs `0`, `2`, `12`, or `13`. Always keep your LUKS recovery key accessible before applying firmware updates.

## Related Chapters

- [Secure Boot and TPM](12-secure-boot-tpm.md) — Lanzaboote UKI signing, custom UEFI keys, and static PCR trade-offs.
- [`/boot` Is Full](../03-nixos-host/19-boot-partition-full.md) — Managing ESP capacity when storing multi-generation UKIs.
- [Systemd Stage-1](../03-nixos-host/16-systemd-stage-1.md) — How `boot.initrd.systemd` runs `systemd-cryptsetup` in early boot.

## Additional Resources

- [gjolly/nixos-measured-boot on GitHub](https://github.com/gjolly/nixos-measured-boot) — NixOS module, sync script, and `THREAT_MODEL.md`.
- [Measured boot on my personal laptop (Gauthier Jolly)](https://gjolly.fr/blog/nixos-measured-boot/) — Threat-model write-up and design rationale for NixOS 26.11 / systemd 262.
