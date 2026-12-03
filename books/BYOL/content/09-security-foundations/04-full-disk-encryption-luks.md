---
title: Full Disk Encryption with LUKS
---

# Full Disk Encryption with LUKS

Full Disk Encryption (FDE) protects data at rest against physical theft, RMA drive returns, and offline disk cloning. On Linux, **LUKS2** (Linux Unified Key Setup, version 2) is the standard on-disk metadata format wrapping the kernel's `dm-crypt` device-mapper target. LUKS2 separates the **volume key** (the symmetric key that encrypts disk sectors) from up to 32 **keyslots** (passphrases, recovery keys, TPM 2.0 seals, or FIDO2 hardware tokens), allowing credentials to be rotated or revoked without re-encrypting terabytes of data.

## Confidentiality vs. Integrity in `dm-crypt`

By default, LUKS2 configures `dm-crypt` with `aes-xts-plain64` and a 512-bit key (two 256-bit AES keys in XTS mode). XTS mode provides strong **confidentiality** for fixed-size 512-byte or 4096-byte sectors, **but it is not authenticated encryption**. An attacker with offline write access to an unauthenticated LUKS volume can flip ciphertext bits to corrupt decrypted plaintext blocks deterministically.

If your threat model includes offline ciphertext tampering—and you are not already pairing LUKS with Secure Boot + `dm-verity` for the OS—enable authenticated encryption (`--integrity hmac-sha256` with `dm-integrity`) or place an integrity-protected filesystem (such as Btrfs or ZFS with checksums) inside the encrypted container.

## LUKS2 Header Layout and KDF Tuning

A LUKS2 header (default 16 MiB) stores a JSON metadata area, redundant checksums, and binary keyslot material. To resist offline GPU/ASIC brute-force attacks against user passphrases, LUKS2 defaults to **Argon2id**, a memory-hard Key Derivation Function (KDF).

```bash
# Format a partition with LUKS2, 4096-byte sectors (optimal for modern NVMe), and Argon2id
sudo cryptsetup luksFormat \
  --type luks2 \
  --cipher aes-xts-plain64 \
  --key-size 512 \
  --hash sha256 \
  --sector-size 4096 \
  --pbkdf argon2id \
  --pbkdf-memory 1048576 \
  --pbkdf-parallel 4 \
  /dev/nvme0n1p2
```

Inspect the resulting metadata, keyslots, and active tokens:

```bash
sudo cryptsetup luksDump /dev/nvme0n1p2
```

> [!WARNING]
> Argon2id's default memory cost (`1 GiB` on desktop systems) can trigger an Out-Of-Memory panic inside a memory-constrained initramfs or embedded appliance with 512 MiB–1 GiB of RAM. On low-memory targets, explicitly bound `--pbkdf-memory 131072` (128 MiB) or `--pbkdf-memory 262144` (256 MiB) when formatting.

### NVMe Performance Tuning

On high-throughput PCIe Gen4/Gen5 NVMe SSDs, `dm-crypt`'s default per-CPU workqueues add measurable latency. When opening a volume or configuring `/etc/crypttab`, bypassing those workqueues allows synchronous encryption directly in the caller's context:

```bash
sudo cryptsetup open /dev/nvme0n1p2 cryptroot \
  --perf-no_read_workqueue \
  --perf-no_write_workqueue
```

## Multi-Slot Enrollment: Recovery, TPM 2.0, and FIDO2

Production deployments should never rely on a single passphrase slot. Enroll a high-entropy offline **recovery key** alongside automated **TPM 2.0** or **FIDO2** hardware unlock using `systemd-cryptenroll`.

```bash
# 1. Generate and enroll a high-entropy recovery key (store offline in a password manager)
sudo systemd-cryptenroll --recovery-key /dev/nvme0n1p2

# 2. Enroll TPM 2.0 auto-unlock bound to PCR 7 (Secure Boot state) + PCR 11 (UKI phase)
#    Add --tpm2-with-pin=yes to require a short PIN and defeat physical bus-sniffing attacks
sudo systemd-cryptenroll \
  --tpm2-device=auto \
  --tpm2-pcrs=7+11 \
  --tpm2-with-pin=yes \
  /dev/nvme0n1p2

# 3. Optional: enroll a FIDO2 security key (YubiKey / SoloKey)
sudo systemd-cryptenroll --fido2-device=auto /dev/nvme0n1p2
```

> [!IMPORTANT]
> **Unattended TPM2 auto-unlock (`--tpm2-pcrs=7` without a PIN) does not protect against cold-boot or discrete-TPM SPI bus-sniffing attacks.** On x86 laptops with a discrete TPM chip, an attacker with a logic analyzer can read the unsealed volume key off the SPI bus as it travels to the CPU during boot. Always combine TPM2 sealing with `--tpm2-with-pin=yes` on mobile endpoints, or restrict unattended unlock to servers inside physically secured racks.

### Configuring `/etc/crypttab` for Initramfs Unlock

`systemd-cryptsetup-generator` reads `/etc/crypttab` (embedded in the initramfs or passed via `rd.luks.name=`) to unlock the root volume at boot:

```text
# <name>    <device>                                  <password>  <options>
cryptroot   UUID=aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee  none        luks,tpm2-device=auto,no-read-workqueue,no-write-workqueue,discard
```

## TRIM/Discard and Security Trade-offs

Enabling `discard` (`--allow-discards`) passes `fstrim` commands through `dm-crypt` to the underlying SSD, maintaining wear-leveling and write performance. However, `discard` reveals **which blocks are currently allocated vs. free** to anyone inspecting the raw block device, and leaks approximate filesystem usage patterns. For most workstations and servers, the SSD longevity and performance gains outweigh the metadata leak; for high-assurance stealth volumes, omit `discard` and accept higher write amplification.

## In-Place Encryption and Header Backups

Existing unencrypted partitions can be encrypted in place—or compromised volume keys rotated—using `cryptsetup reencrypt`:

```bash
# Back up the LUKS2 header and all keyslots BEFORE any partition or firmware change
sudo cryptsetup luksHeaderBackup /dev/nvme0n1p2 --header-backup-file /mnt/usb/nvme0n1p2.luks2.hdr

# Verify a backup can be parsed without touching the disk
cryptsetup luksDump /mnt/usb/nvme0n1p2.luks2.hdr
```

To encrypt an unmounted root filesystem in place from a live rescue ISO:

```bash
# Shrink filesystem slightly first (e.g., resize2fs) to leave 32 MiB for the LUKS2 header
sudo e2fsck -f /dev/nvme0n1p2
sudo resize2fs /dev/nvme0n1p2 99G
sudo cryptsetup reencrypt --encrypt --type luks2 --reduce-device-size 32M /dev/nvme0n1p2
```

## Common Failure Modes

| Failure Symptom | Root Cause | Resolution |
| :--- | :--- | :--- |
| Boot drops to rescue shell: `No key available with this passphrase` after BIOS update | `PCR 7` changed due to firmware/`dbx` update; TPM2 unseal fails | Enter recovery passphrase at prompt, then run `systemd-cryptenroll --wipe-slot=tpm2 --tpm2-device=auto --tpm2-pcrs=7+11 /dev/nvme0n1p2` |
| `cryptsetup open` fails in initramfs with `Required kernel crypto API unavailable` | Missing `dm_crypt`, `aesni_intel`, `xts`, or `sha256_generic` in custom initramfs | Include `dm_mod`, `dm_crypt`, and hardware AES/SHA modules in initramfs build (see [Creating a Custom Initramfs](../04-boot-process-and-bootloaders/04-creating-custom-initramfs.md)) |
| Initramfs freezes or OOM-kills during unlock | Argon2id `--pbkdf-memory` exceeds available RAM in initrd | Boot on larger host or rescue ISO, re-add keyslot with `--pbkdf-memory 131072`, and remove old slot |
| `Device ... is not a valid LUKS device` | Partition table overwritten or first 16 MiB corrupted | Restore backup header immediately via `cryptsetup luksHeaderRestore /dev/nvme0n1p2 --header-backup-file ...` |
