---
title: 'Lab H3: Lanzaboote Secure Boot, TPM2 Auto-Unlock, and CycloneDX SBOM'
---

# Lab H3: Lanzaboote Secure Boot, TPM2 Auto-Unlock, and CycloneDX SBOM

Full-disk encryption alone does not prevent an attacker with brief physical access from modifying an unencrypted `/boot` initrd to exfiltrate passphrases on the next boot. Binding **Lanzaboote** UEFI Secure Boot, **TPM2** LUKS2 auto-unlock in `systemd` Stage 1, and **CycloneDX SBOM** generation closes both the boot-integrity gap and the software-provenance gap.

## Verified Boot Chain with Lanzaboote

Standard NixOS `systemd-boot` writes unsigned kernels, initrds, and boot loader binaries to the EFI System Partition (ESP). **Lanzaboote** replaces `systemd-boot`'s installer with a Rust-based boot builder that packages the kernel, initrd, and kernel command line into signed Unified Kernel Images (UKIs) or signed EFI stubs using your own `sbctl` PKI keys.

```text
UEFI Firmware (PK/KEK/db)
   │ verifies signature
   ▼
systemd-bootx64.efi (signed by db key)
   │ verifies signature
   ▼
nixos-generation-N.efi (UKI: kernel + initrd + cmdline, signed by db key)
   │ measures PCRs (0, 2, 7, 11)
   ▼
TPM2 Unseals LUKS2 Key ──▶ Mounts Root Filesystem
```

### Step 1: Generate Secure Boot Keys

Boot the target machine with Secure Boot disabled (or in UEFI Setup Mode), then generate the PK, KEK, and db keypairs via `sbctl`:

```bash
sudo nix-shell -p sbctl --run "sbctl create-keys"
ls -la /var/lib/sbctl/keys/
# Expected directories: PK/ KEK/ db/
```

> [!CAUTION]
> Keep `/var/lib/sbctl` on the encrypted root filesystem and never copy private keys into `/nix/store`. Any compromise of the `db` private key allows an attacker to sign arbitrary kernels that your firmware will trust.

### Step 2: Enable Lanzaboote and `systemd` Stage 1

Add `lanzaboote` to your flake inputs, disable standard `systemd-boot` with `lib.mkForce false`, and enable `boot.initrd.systemd.enable = true` (see [Systemd in Stage 1](../03-nixos-host/16-systemd-stage-1.md) for Stage 1 initrd internals).

```nix
# flake.nix (inputs excerpt)
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    lanzaboote = {
      url = "github:nix-community/lanzaboote/v0.4.2";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };
}
```

```nix
# modules/secure-boot.nix
{ pkgs, lib, ... }:

{
  environment.systemPackages = [ pkgs.sbctl ];

  boot = {
    loader = {
      systemd-boot.enable = lib.mkForce false;
      systemd-boot.configurationLimit = 5; # Prevent ESP exhaustion from old UKIs
      efi.canTouchEfiVariables = true;
    };

    lanzaboote = {
      enable = true;
      pkiBundle = "/var/lib/sbctl";
    };

    initrd.systemd = {
      enable = true;
      tpm2.enable = true;
    };
  };
}
```

> [!IMPORTANT]
> Set `systemd-boot.configurationLimit` (or `lanzaboote.configurationLimit` depending on your Lanzaboote release) to a small value such as `5` or `10`. Each signed UKI embeds both kernel and initrd on `/boot`; an unpruned ESP fills up rapidly (see [When /boot Fills Up](../03-nixos-host/19-boot-partition-full.md)).

### Step 3: Enroll Keys and Enable Secure Boot

Rebuild the host, verify that `sbctl` sees signed EFI binaries, enroll the keys, and reboot to enable Secure Boot in UEFI firmware:

```bash
sudo nixos-rebuild switch --flake .#secure-node-01
sudo sbctl verify

# Enroll your keys plus Microsoft third-party UEFI CA (required by most laptop/server
# PCIe option ROMs, NICs, and GPUs to avoid bricking video output during POST)
sudo sbctl enroll-keys --microsoft
sudo systemctl reboot
```

After rebooting with Secure Boot enabled, confirm active enforcement:

```bash
bootctl status | grep -E "Secure Boot|TPM2"
# Secure Boot: enabled (user)
# TPM2 Support: yes
```

## Binding LUKS2 Unlock to TPM2 PCRs

With Secure Boot enforcing kernel and initrd signatures, bind the LUKS2 root volume to TPM2 Platform Configuration Registers (PCRs) using `systemd-cryptenroll`.

Choosing the right PCR set balances security against maintenance friction:

- **PCR 0**: UEFI firmware code. Changes on BIOS/UEFI updates.
- **PCR 2**: Extended/option ROM code. Changes if PCIe hardware changes.
- **PCR 7**: Secure Boot policy and enrolled certificates. Changes if Secure Boot is disabled or keys change—this is the primary defense against evil-maid tampering.

```bash
# 1. Always enroll a high-entropy recovery key BEFORE binding TPM2
sudo systemd-cryptenroll /dev/nvme0n1p2 --recovery-key

# 2. Bind LUKS2 slot to TPM2 using PCR 0 + PCR 7
sudo systemd-cryptenroll \
  --tpm2-device=auto \
  --tpm2-pcrs=0+7 \
  /dev/nvme0n1p2

# 3. Inspect enrolled LUKS2 keyslots
sudo cryptsetup luksDump /dev/nvme0n1p2 | grep -A 5 "Tokens:"
```

Ensure `boot.initrd.luks.devices.<name>.crypttabExtraOpts = [ "tpm2-device=auto" ];` is declared in your hardware configuration so `systemd-cryptsetup` queries the TPM2 automatically during Stage 1.

## Generating a CycloneDX SBOM from the Nix Closure

Because Nix records the exact dependency graph, source hashes, and derivation metadata for every package in `/nix/store`, generating a Software Bill of Materials (SBOM) requires zero heuristic binary scanning. Tools such as `sbomnix` walk the runtime closure of `config.system.build.toplevel` and emit CycloneDX 1.5 JSON directly from Nix evaluation and store metadata.

```bash
# Build the system toplevel without switching
TOPLEVEL=$(nix build .#nixosConfigurations.secure-node-01.config.system.build.toplevel --no-link --print-out-paths)

# Generate CycloneDX SBOM from the exact runtime closure
nix run github:tiiuae/sbomnix -- \
  "$TOPLEVEL" \
  --type runtime \
  --cdx ./secure-node-01-sbom.cdx.json

# Inspect component count and sample CPE/PURL entries
jq '.components | length' ./secure-node-01-sbom.cdx.json
jq '.components[:5] | .[] | {name, version, purl}' ./secure-node-01-sbom.cdx.json
```

In CI, attach `secure-node-01-sbom.cdx.json` to each release artifact or feed it into `grype` / `osv-scanner` for continuous CVE triage against the exact versions deployed on the host.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **Black screen on boot after key enrollment** | Enrolling custom keys without `--microsoft` rejects signed GPU/NIC UEFI option ROMs. | Always pass `--microsoft` on hardware with third-party PCIe option ROMs unless firmware is fully open-source (e.g., Coreboot/EDK2 without binary OpROMs). |
| **TPM2 unlock fails after BIOS update** | Firmware update alters PCR 0, invalidating the sealed LUKS2 key. | Store the `--recovery-key` in your secrets vault; unlock with it once, then re-run `systemd-cryptenroll --wipe-slot=tpm2 --tpm2-device=auto --tpm2-pcrs=0+7`. |
| **ESP `/boot` runs out of space** | Lanzaboote UKIs (~50–80 MB each) accumulate across generations. | Enforce `configurationLimit = 5` and run `nix-collect-garbage` before `nixos-rebuild`. |
| **SBOM misses build-time-only dependencies** | `--type runtime` excludes compilers and build inputs not referenced in the runtime closure. | Generate both `--type runtime` (for deployed attack surface) and `--type buildtime` (for supply-chain provenance). |
