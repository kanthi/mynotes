---
title: '09. Project: NixOS Server Provisioner with LinuxBoot & TPM Attestation'
---

# Project: NixOS Server Provisioner with LinuxBoot & TPM Attestation

Bare-metal servers boot through proprietary UEFI DXE drivers before an operating system ever runs, leaving a large, opaque attack surface between power-on and disk decryption. Replacing or chaining UEFI into **LinuxBoot**—a minimal Linux kernel and `u-root` or systemd initramfs—shrinks that pre-OS footprint and lets a server prove its firmware and boot-chain integrity to a remote verifier via **TPM 2.0 remote attestation** before receiving provisioning secrets or unsealing local storage.

## Architecture and Trust Root

A zero-trust bare-metal provisioner separates **hardware identity verification** from **workload deployment**:

1. **Firmware & LinuxBoot Stage**: The platform firmware (coreboot + LinuxBoot payload in SPI flash, or UEFI booting a signed LinuxBoot Unified Kernel Image) initializes memory and PCIe, then executes a minimal Linux kernel (`kexec`-capable) with an immutable initramfs.
2. **TPM 2.0 Measurement Chain**: Every stage extends Platform Configuration Registers (PCRs) in the discrete or firmware TPM 2.0:
   - `PCR 0–3`: Firmware code, configuration, and option ROMs.
   - `PCR 4–7`: Boot manager, GPT/EFI state, Secure Boot variables (`PK`, `KEK`, `db`, `dbx`), and authority certificates.
   - `PCR 8–9` / `PCR 11`: Kernel command line, UKI sections (`.linux`, `.initrd`, `.cmdline`), and `systemd-stub` boot phases.
3. **Remote Attestation Gate**: The LinuxBoot agent generates an Attestation Key (AK) endorsed by the TPM's Endorsement Key (EK), requests a nonce-bound quote (`TPM2_Quote`) over the target PCRs, and presents the quote plus the TCG binary event log (`/sys/kernel/security/tpm0/binary_bios_measurements`) over mTLS to the NixOS Attestation Verifier.
4. **Provisioning & Sealing**: Only after the verifier validates the EK certificate chain, the quote signature, and the replayed PCR event log does it issue an ephemeral provisioning bundle (`disko` layout, host flake reference, and initial age/SSH host keys). Once `nixos-install` completes, the provisioner seals the LUKS2 root volume key to the expected post-provision PCR policy and `kexec`s into the installed NixOS kernel.

> [!IMPORTANT]
> Never bind long-lived provisioning credentials to unverified network identity (MAC address, DHCP option, or IPMI IP). The TPM Endorsement Key certificate and a fresh server-supplied nonce must anchor every provisioning session.

## Minimal LinuxBoot Kernel and Initramfs in Nix

Building the LinuxBoot payload with Nix guarantees bit-for-bit reproducible initramfs hashes, which keeps expected `PCR 9` / `PCR 11` measurements predictable across rebuilds.

### Stripped Kernel and Netboot/LinuxBoot Flake Module

Define a minimal NixOS configuration dedicated to the LinuxBoot provisioning image. Disable unnecessary filesystems, sound, DRM graphics, and legacy subsystems while enabling `CONFIG_KEXEC_FILE`, `CONFIG_TCG_TPM`, `CONFIG_TCG_TIS`, and `CONFIG_TCG_CRB`:

```nix
# modules/linuxboot-image.nix
{ pkgs, lib, modulesPath, ... }:

{
  imports = [
    "${modulesPath}/profiles/minimal.nix"
    "${modulesPath}/installer/netboot/netboot-minimal.nix"
  ];

  # Deterministic kernel with TPM 2.0 and kexec support
  boot.kernelPackages = pkgs.linuxPackages_latest;
  boot.kernelPatches = [
    {
      name = "linuxboot-tpm-kexec";
      patch = null;
      extraStructuredConfig = with lib.kernel; {
        KEXEC = yes;
        KEXEC_FILE = yes;
        TCG_TPM = yes;
        TCG_TIS = yes;
        TCG_CRB = yes;
        SECURITYFS = yes;
        EFIVAR_FS = yes;
      };
    }
  ];

  boot.kernelParams = [
    "console=ttyS0,115200n8"
    "quiet"
    "rd.systemd.show_status=auto"
  ];

  # Include tools required by the attestation and provisioning agent
  environment.systemPackages = with pkgs; [
    tpm2-tools
    tpm2-tss
    kexec-tools
    cryptsetup
    gptfdisk
    curl
    jq
    age
    disko
  ];

  # Keep the initramfs small and predictable
  documentation.enable = false;
  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  systemd.services.provisioner-agent = {
    description = "LinuxBoot TPM Attestation & NixOS Provisioner";
    wantedBy = [ "multi-user.target" ];
    after = [ "network-online.target" "dev-tpmrm0.device" ];
    wants = [ "network-online.target" ];
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${pkgs.writeShellScript "provision-agent" (builtins.readFile ./scripts/attest-and-provision.sh)}";
      StandardOutput = "journal+console";
      StandardError = "journal+console";
    };
  };
}
```

### Packaging as a Unified Kernel Image (UKI)

When chaining from UEFI with Secure Boot enabled, bundle the kernel, initramfs, and command line into a single signed PE binary using `systemd-ukify` (or `lanzaboote` for installed hosts) so `PCR 11` measures the exact `.linux`, `.initrd`, and `.cmdline` sections:

```nix
# flake.nix excerpt for building the UKI
{
  outputs = { self, nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      linuxbootSys = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [ ./modules/linuxboot-image.nix ];
      };
      build = linuxbootSys.config.system.build;
    in {
      packages.${system}.linuxboot-uki = pkgs.runCommand "linuxboot.efi" {
        nativeBuildInputs = [ pkgs.systemdUkify ];
      } ''
        ukify build \
          --linux="${build.kernel}/bzImage" \
          --initrd="${build.netbootRamdisk}/initrd" \
          --cmdline="${builtins.concatStringsSep " " linuxbootSys.config.boot.kernelParams}" \
          --output="$out"
      '';
    };
}
```

## Measured Boot, PCR Policy, and Attestation Verifier

### Agent Quote Generation

Inside the LinuxBoot environment, the agent reads a fresh cryptographic nonce from the verifier, creates a restricted signing Attestation Key (`0x81010002` or transient context) under the Endorsement hierarchy, and produces a signed quote over `PCR 0,2,4,7,11`:

```bash
#!/usr/bin/env bash
set -euo pipefail

VERIFIER_URL="https://attest.internal.example:8443"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

# 1. Fetch fresh challenge nonce from verifier
CHALLENGE_JSON="$(curl -fsSL --cacert /etc/provisioner/ca.crt "${VERIFIER_URL}/v1/challenge")"
NONCE="$(jq -r '.nonce' <<<"$CHALLENGE_JSON")"
SESSION_ID="$(jq -r '.session_id' <<<"$CHALLENGE_JSON")"

# 2. Read EK public key and create an AK
tpm2_createek -c "$WORKDIR/ek.ctx" -G rsa -u "$WORKDIR/ek.pub"
tpm2_createak -C "$WORKDIR/ek.ctx" -c "$WORKDIR/ak.ctx" -G rsa -g sha256 -s rsassa -u "$WORKDIR/ak.pub" -n "$WORKDIR/ak.name"

# 3. Generate nonce-bound quote across firmware, Secure Boot, and UKI PCRs
tpm2_quote \
  -c "$WORKDIR/ak.ctx" \
  -l "sha256:0,2,4,7,11" \
  -q "$NONCE" \
  -m "$WORKDIR/quote.msg" \
  -s "$WORKDIR/quote.sig" \
  -o "$WORKDIR/pcr.bin"

# 4. Submit EK pub, AK pub, quote, signature, and binary event log
curl -fsSL --cacert /etc/provisioner/ca.crt \
  -F "session_id=${SESSION_ID}" \
  -F "ek_pub=@${WORKDIR}/ek.pub" \
  -F "ak_pub=@${WORKDIR}/ak.pub" \
  -F "ak_name=@${WORKDIR}/ak.name" \
  -F "quote_msg=@${WORKDIR}/quote.msg" \
  -F "quote_sig=@${WORKDIR}/quote.sig" \
  -F "event_log=@/sys/kernel/security/tpm0/binary_bios_measurements" \
  "${VERIFIER_URL}/v1/attest" -o "$WORKDIR/bundle.json"
```

### Verifier Service on NixOS

In production, deploy **Keylime** (`services.keylime` or containerized `keylime_verifier` + `keylime_registrar`) or a lightweight Go/Rust verifier using `go-tpm` / `tpm2-tss` that performs four mandatory checks:

1. **EK Authenticity**: Verify the TPM EK certificate from NVRAM (`0x01c00002`) chains to the hardware vendor's root CA (Infineon, Nuvoton, STMicroelectronics, or AMD/Intel fTPM CA) and matches `ek_pub`.
2. **AK Credential Activation**: Use `tpm2_makecredential` (`MakeCredential` / `ActivateCredential`) so the agent proves the AK resides in the same TPM as the endorsed EK.
3. **Quote Freshness & Signature**: Verify `quote_sig` against `ak_pub` and confirm the embedded `extraData` matches the issued `NONCE`.
4. **Event Log Replay**: Replay `/sys/kernel/security/tpm0/binary_bios_measurements` and assert the reconstructed SHA-256 PCR values match `quote_msg` and the golden allowlist for the hardware SKU and UKI release.

## Zero-Touch Provisioning Flow (disko + nixos-install + TPM Sealing)

Once `/v1/attest` returns a signed provisioning bundle, the agent writes the `disko` configuration, partitions the NVMe drives with LUKS2, installs the target NixOS flake closure from the internal binary cache, and enrolls the TPM into the LUKS2 keyslot.

```bash
#!/usr/bin/env bash
set -euo pipefail

BUNDLE="$1"
FLAKE_REF="$(jq -r '.flake_ref' "$BUNDLE")"
LUKS_PASS_FILE="$(mktemp)"
chmod 600 "$LUKS_PASS_FILE"
jq -r '.bootstrap_luks_pass' "$BUNDLE" > "$LUKS_PASS_FILE"

# 1. Partition and format using disko with temporary bootstrap passphrase
jq -r '.disko_nix' "$BUNDLE" > /tmp/disko.nix
disko --mode destroy,format,mount --yes-wipe-all-disks /tmp/disko.nix

# 2. Install NixOS closure from internal binary cache
nixos-install --no-root-password --flake "$FLAKE_REF"

# 3. Enroll TPM2 into LUKS2 slot (bound to firmware + Secure Boot + UKI PCRs)
#    and wipe the temporary bootstrap passphrase once enrolled
LUKS_DEV="/dev/disk/by-partlabel/disk-main-luks"
PASSWORD="$LUKS_PASS_FILE" systemd-cryptenroll \
  --unlock-key-file="$LUKS_PASS_FILE" \
  --tpm2-device=auto \
  --tpm2-pcrs="0+2+7+11" \
  "$LUKS_DEV"

cryptsetup luksRemoveKey "$LUKS_DEV" --key-file="$LUKS_PASS_FILE"
shred -u "$LUKS_PASS_FILE"

# 4. Kexec directly into the newly installed NixOS kernel or reboot cleanly
systemctl reboot
```

On the target NixOS host configuration, enable `systemd` in Stage 1 (`boot.initrd.systemd.enable = true`) so `systemd-cryptsetup` automatically unlocks the LUKS2 volume via TPM2 during boot without `clevis` scripts:

```nix
# hosts/baremetal-node/hardware-security.nix
{ ... }:

{
  boot.initrd.systemd.enable = true;
  boot.initrd.luks.devices."cryptroot" = {
    device = "/dev/disk/by-partlabel/disk-main-luks";
    crypttabExtraOpts = [ "tpm2-device=auto" ];
  };
}
```

## Verification and Failure-Mode Analysis

Test the entire LinuxBoot → TPM Quote → `disko` → `systemd-cryptenroll` pipeline locally using QEMU and `swtpm` before flashing SPI chips or provisioning rack servers:

```bash
# Start a software TPM 2.0 daemon for QEMU testing
mkdir -p /tmp/swtpm-state
swtpm socket --tpmstate dir=/tmp/swtpm-state \
  --ctrl type=unixio,path=/tmp/swtpm-state/swtpm-sock \
  --tpm2 --log level=20 &

# Boot the LinuxBoot UKI under OVMF with TPM 2.0 attached
qemu-system-x86_64 \
  -enable-kvm -m 4096 -smp 4 \
  -drive if=pflash,format=raw,readonly=on,file=/run/libvirt/nix-ovmf/OVMF_CODE.fd \
  -chardev socket,id=chrtpm,path=/tmp/swtpm-state/swtpm-sock \
  -tpmdev emulator,id=tpm0,chardev=chrtpm \
  -device tpm-tis,tpmdev=tpm0 \
  -kernel ./result-linuxboot-uki \
  -nographic
```

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **PCR 0/2 drift after BIOS update** | Vendor UEFI or option ROM update alters early boot measurements, locking out sealed LUKS2 volumes. | Bind LUKS2 to `PCR 7+11` with a signed **PCR policy** (`systemd-cryptenroll --tpm2-public-key=...`) or maintain an escrow recovery key in a hardware HSM. |
| **PCR 11 mismatch on NixOS upgrade** | Upgrading the NixOS kernel changes the UKI `.linux`/`.initrd` hash, breaking `PCR 11` static sealing. | Use `systemd-pcrlock` or signed TPM2 PCR policies (`tpm2_policyauthorize`) signed by your release CI key, rather than static `PCR 11` values. |
| **TPM dictionary-attack lockout (`TPM_RC_LOCKOUT`)** | Repeated failed authorization attempts trigger TPM DA protection. | Clear transient contexts cleanly, never brute-force NV indexes, and provision a documented `lockoutAuth` recovery procedure. |
| **Kexec bypasses firmware PCR reset** | `kexec` from LinuxBoot into the installed OS does not reset `PCR 0–15` to zero. | Either trigger a cold/warm platform reboot after provisioning so the installed UKI starts from clean hardware PCRs, or extend a separator into `PCR 12` before `kexec` and account for it in policy. |
