---
title: '09. Project: NixOS Server Provisioner with LinuxBoot & TPM Attestation'
---

# Project: NixOS Server Provisioner with LinuxBoot & TPM Attestation

Build a **Nix Flake** that generates an immutable **QEMU/KVM NixOS server image** with a **Signed Unified Kernel Image (UKI)**, **UEFI Secure Boot** (`lanzaboote`), **LinuxBoot** fast kexec boot flow, and **`swtpm` TPM 2.0 remote attestation** verifying PCR measurements before releasing workload secrets.

## Architecture

```text
Nix Flake (outputs.packages.x86_64-linux.server-image + uki)
        │
        ▼
QEMU/KVM Guest + OVMF Secure Boot + swtpm (TPM 2.0 emulator)
   ├── Stage A: Signed LinuxBoot / Lanzaboote UKI (verified via PK/KEK/db -> PCR 7)
   ├── Stage B: Immutable SquashFS/dm-verity Nix store + kexec handoff
   └── Stage C: tpm2_quote (PCR 0, 7, 11) ---> Attestation Verifier ---> Release Vault/SOPS secret
```

## Step 1: Flake Generating an Immutable QEMU Image & Signed UKI

Combine `nixos-generators` (or `nixpkgs.lib.nixosSystem` + `make-disk-image`) with `lanzaboote` and `boot.initrd.systemd` so the resulting disk image carries a single signed `.efi` UKI and read-only `/nix/store`:

```nix
# flake.nix
{
  description = "Immutable NixOS Server Provisioner with UKI & TPM2 Attestation";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    lanzaboote = {
      url = "github:nix-community/lanzaboote";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, lanzaboote }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
    in {
      nixosConfigurations.attested-node = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          lanzaboote.nixosModules.lanzaboote
          ./modules/immutable-uki.nix
          ./modules/attestation-agent.nix
        ];
      };

      packages.${system}.qemu-runner = pkgs.writeShellApplication {
        name = "run-attested-vm";
        runtimeInputs = [ pkgs.qemu_kvm pkgs.swtpm pkgs.OVMF.fd ];
        text = ''
          mkdir -p /tmp/attested-tpm
          swtpm socket --tpm2 --tpmstate dir=/tmp/attested-tpm \
            --ctrl type=unixio,path=/tmp/attested-tpm/swtpm.sock --daemon
          exec qemu-system-x86_64 \
            -enable-kvm -m 4096 -smp 2 \
            -drive if=pflash,format=raw,readonly=on,file=${pkgs.OVMF.fd}/FV/OVMF_CODE.secboot.fd \
            -chardev socket,id=chrtpm,path=/tmp/attested-tpm/swtpm.sock \
            -tpmdev emulator,id=tpm0,chardev=chrtpm \
            -device tpm-tis,tpmdev=tpm0 \
            -nographic "$@"
        '';
      };
    };
}
```

## Step 2: Immutable UKI & LinuxBoot Kexec Target (`modules/immutable-uki.nix`)

Configure `boot.lanzaboote`, `systemd` initrd, and `kexec` support so a minimal LinuxBoot kernel or OVMF verifies the signed UKI and mounts an ephemeral `/` over a read-only Nix store:

```nix
# modules/immutable-uki.nix
{ lib, pkgs, ... }:
{
  system.stateVersion = "26.05";
  boot.loader.systemd-boot.enable = lib.mkForce false;
  boot.lanzaboote = {
    enable = true;
    pkiBundle = "/var/lib/sbctl";
  };

  boot.initrd.systemd.enable = true;
  boot.kernelParams = [ "lockdown=integrity" "quiet" ];

  # Immutable root pattern: /etc/machine-id & /var ephemeral, /nix/store read-only
  fileSystems."/" = {
    device = "none";
    fsType = "tmpfs";
    options = [ "defaults" "size=1G" "mode=755" ];
  };

  environment.systemPackages = with pkgs; [ tpm2-tools sbctl kexec-tools ];
}
```

## Step 3: TPM 2.0 Quote Generation & Verification (`swtpm`)

Have the booted node generate a fresh nonce-bound TPM quote over PCRs `0`, `7` (Secure Boot policy), and `11` (UKI sections), and verify it against the expected golden PCR policy before issuing workload credentials:

```bash
# On the attesting NixOS guest
tpm2_createek -c ek.ctx -G rsa
tpm2_createak -C ek.ctx -c ak.ctx -G rsa -g sha256 -s rsassa -u ak.pub -n ak.name
tpm2_quote -c ak.ctx -l sha256:0,7,11 -q "deadbeef01" -m quote.msg -s quote.sig -o pcr.bin

# On the verifier side
tpm2_checkquote -u ak.pub -m quote.msg -s quote.sig -f pcr.bin -q "deadbeef01"
```

> [!IMPORTANT]
> Always include a fresh server-generated nonce (`-q`) in every `tpm2_quote` request to prevent replay of stale PCR quotes captured before a firmware or kernel downgrade.

## Acceptance Drills

- Boot the VM via `nix run .#qemu-runner`, enroll Secure Boot keys (`sbctl create-keys && sbctl enroll-keys`), reboot, and verify `bootctl status` shows `Secure Boot: enabled` and `TPM2 Support: yes`.
- Alter a kernel command-line parameter in `boot.kernelParams` without updating the verifier's golden PCR 11 digest and confirm `tpm2_checkquote` / PCR comparison rejects the attestation request.
- Verify `/` runs on `tmpfs` while `/nix/store` remains intact across reboots.
