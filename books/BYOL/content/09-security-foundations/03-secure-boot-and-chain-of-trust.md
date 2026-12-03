---
title: Secure Boot and the Chain of Trust
---

# Secure Boot and the Chain of Trust

Full disk encryption protects data at rest on a stolen drive, but it cannot detect an attacker who modifies the unencrypted EFI System Partition (ESP), bootloader, kernel, or initramfs while the machine is unattended. UEFI Secure Boot closes this gap by requiring cryptographic signature verification at every handoff from firmware to kernel, while TPM 2.0 Measured Boot records cryptographic hashes of each component so secrets are only released to an untampered boot chain.

![UEFI Secure Boot, TPM2 measured boot, and LUKS2 chain of trust](../../images/diagram-secure-boot-luks-chain.svg)

## The UEFI Secure Boot Key Hierarchy

UEFI firmware stores four non-volatile signature databases in authenticated EFI variables (`NVRAM`). Updates to a lower variable must be signed by the private key of the variable above it:

| Variable | Role | Who Controls It |
| :--- | :--- | :--- |
| **Platform Key (`PK`)** | Root of trust; authorizes updates to `KEK` and `PK` itself | Hardware vendor (default) or distribution/owner |
| **Key Exchange Key (`KEK`)** | Authorizes updates to `db` and `dbx` | OEM / OS vendor |
| **Signature Database (`db`)** | Allow-list of X.509 certificates and Authenticode SHA-256 hashes for EFI binaries | OS vendor / distribution |
| **Forbidden Database (`dbx`)** | Deny-list of revoked certificates, binary hashes, and SBAT generations | UEFI forum / LVFS (`fwupd`) |

When Secure Boot is enabled in `User Mode`, the UEFI firmware refuses to execute any `.efi` binary whose Authenticode signature does not chain to `db` or whose hash/SBAT generation appears in `dbx`.

### Why `shim` Exists on Commodity Hardware

Most x86_64 PCs ship with Microsoft's `KEK` and `db` certificates pre-enrolled. Rather than requiring every Linux distribution to pay Microsoft to sign every kernel release, distributions ship a tiny first-stage loader called **`shim`** (`shimx64.efi`), signed once by Microsoft's UEFI CA. `shim` embeds the distribution's own signing certificate plus a **Machine Owner Key (`MOK`)** database (`MokListRT`), and uses those keys to verify `GRUB2`, `systemd-boot`, and the Linux kernel.

## Unified Kernel Images (UKIs) vs. Traditional Boot

In a traditional Linux boot, the bootloader verifies `vmlinuz` (the kernel) via Secure Boot, **but the initramfs (`initrd.img`) and kernel command line are loaded unsigned**. An attacker with physical access to the unencrypted `/boot` or ESP can inject a malicious script into the initramfs or append `init=/bin/sh` to bypass authentication while keeping a valid kernel signature.

A **Unified Kernel Image (UKI)** eliminates this gap by packaging the UEFI stub (`systemd-stub`), Linux kernel, compressed initramfs, kernel command line, OS release metadata, and optional device-tree blobs into a **single PE/COFF `.efi` executable**. Signing that single `.efi` binary with the distribution's `db` key protects the kernel, initramfs, and command line atomically.

```bash
# Build and sign a Unified Kernel Image using systemd-ukify
ukify build \
  --linux=/usr/lib/modules/$(uname -r)/vmlinuz \
  --initrd=/boot/initramfs-$(uname -r).img \
  --cmdline="root=UUID=1111-2222 rw quiet lockdown=integrity" \
  --os-release=@/etc/os-release \
  --secureboot-private-key=/etc/kernel/db.key \
  --secureboot-certificate=/etc/kernel/db.crt \
  --output=/efi/EFI/Linux/byol-$(uname -r).efi
```

Verify the PE Authenticode signature before rebooting:

```bash
sbverify --cert /etc/kernel/db.crt /efi/EFI/Linux/byol-$(uname -r).efi
```

> [!IMPORTANT]
> When using a UKI, `systemd-boot` does not need to parse external `cmdline` files from an untrusted ESP—`systemd-stub` enforces the embedded `.cmdline` section whenever Secure Boot is active, ignoring command-line overrides from the boot menu.

## Measured Boot and TPM 2.0 PCRs

Secure Boot **enforces** code integrity (rejecting unsigned binaries). Measured Boot **records** what actually ran into the Trusted Platform Module (TPM 2.0) **Platform Configuration Registers (PCRs)** using an irreversible cryptographic extend operation:

$$\text{PCR}_{\text{new}} = \text{SHA256}(\text{PCR}_{\text{old}} \parallel \text{SHA256}(\text{artifact}))$$

Because `extend` is one-way, software cannot forge a prior PCR state without resetting the hardware platform.

| PCR | Measured Component | Typical Consumer |
| :--- | :--- | :--- |
| **PCR 0–3** | UEFI firmware, platform config, option ROMs | Firmware integrity attestation |
| **PCR 4** | Boot manager (`systemd-boot`, `shim`, UKI PE hash) | Detects bootloader/UKI replacement |
| **PCR 7** | Secure Boot state (`PK`, `KEK`, `db`, `dbx`, and signing cert used) | Primary binding target for LUKS auto-unlock |
| **PCR 9** | Linux kernel measuring loaded initramfs/credentials | Detects initrd tampering on non-UKI boots |
| **PCR 11** | `systemd-stub` UKI sections + `systemd-pcrphase` (`enter-initrd`, `leave-initrd`, `sysinit`, `ready`) | Prevents post-initrd secret replay |

Inspect live PCR values and `systemd` TPM2 measurements:

```bash
# Read SHA-256 PCR bank from TPM 2.0
tpm2_pcrread sha256:0,4,7,9,11

# Inspect systemd's view of PCRs and event log
systemd-analyze pcrs
bootctl status
```

> [!TIP]
> Binding LUKS keys solely to `PCR 7` survives kernel upgrades without re-enrolling keys, as long as the Secure Boot `db` certificate remains unchanged. Pairing `PCR 7` with a signed PCR policy (`PCR 11` via `systemd-measure`) additionally ensures the secret is only unlocked during the initrd phase of a kernel signed by your distribution's PCR key.

## Enrolling Custom Keys for a Custom Distribution

For appliances, homelabs, or custom distributions where you control the hardware, replacing the default Microsoft keys with your own `PK`, `KEK`, and `db` keys removes third-party bootloaders from your trust root entirely.

```bash
# 1. Generate custom Secure Boot keys (or use `sbctl create-keys`)
sbctl create-keys

# 2. Check current Secure Boot and Setup Mode state
sbctl status

# 3. Enroll your custom keys (requires firmware to be in Setup Mode)
#    Use --microsoft only if dual-booting or relying on Microsoft-signed option ROMs
sbctl enroll-keys --microsoft

# 4. Sign the bootloader and UKI, then verify
sbctl sign -s /efi/EFI/systemd/systemd-bootx64.efi
sbctl sign -s /efi/EFI/Linux/byol-linux.efi
sbctl verify
```

> [!CAUTION]
> Some laptops rely on Option ROMs or firmware drivers inside GPUs and Thunderbolt docks signed by the Microsoft Third-Party UEFI CA (`KEK`/`db`). Removing Microsoft's certificates without testing on target hardware—or omitting `--microsoft` in `sbctl enroll-keys`—can leave internal displays black during UEFI POST. Always test key enrollment in OVMF/QEMU or verify Option ROM signatures before deploying to fleet hardware.

## Kernel Lockdown and Module Signing

When Secure Boot is active, the Linux kernel automatically enters **Kernel Lockdown** (`integrity` mode, visible in `/sys/kernel/security/lockdown`). Lockdown blocks `root` from modifying the running kernel via `/dev/mem`, unsigned `kexec_load`, hibernation to unencrypted swap, and loading unsigned kernel modules (`.ko`).

If your distribution ships out-of-tree modules (such as NVIDIA or OpenZFS via DKMS), sign every module during the build or DKMS hook using a key enrolled in `MOK` or `db`:

```bash
# Sign an out-of-tree kernel module with the kernel's sign-file helper
/usr/lib/modules/$(uname -r)/build/scripts/sign-file sha256 \
  /etc/kernel/mok.key /etc/kernel/mok.crt \
  /usr/lib/modules/$(uname -r)/extra/custom_mod.ko
```

## Common Failure Modes

- **SBAT / `dbx` Revocation Loops**: Firmware or Windows updates push `dbx` / SBAT revocations that block older `shim` binaries on live ISOs. Always rebuild installation media with an up-to-date `shim` carrying the latest SBAT metadata (`mokutil --list-sbat-revocations`).
- **PCR 7 Drift After `fwupd` Updates**: Updating `dbx` or toggling a BIOS setting alters `PCR 7`, causing TPM-sealed LUKS volumes to fall back to the recovery passphrase. Re-enroll the TPM slot after verified firmware updates (`systemd-cryptenroll --wipe-slot=tpm2 --tpm2-device=auto ...`).
- **Unsigned Kernel Module Fails with `ENOKEY`**: `modprobe` returns `Required key not available` when `CONFIG_MODULE_SIG_FORCE=y` or Kernel Lockdown is active. Verify the module carries a valid PKCS#7 signature (`modinfo -F signer <module>.ko`) matching a key in the kernel's `.builtin_trusted_keys` or `.platform` keyring (`keyctl list %:.platform`).
