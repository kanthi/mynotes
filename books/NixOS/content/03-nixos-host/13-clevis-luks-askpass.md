---
title: Clevis LUKS Askpass in Initrd
---
# Clevis LUKS Askpass in Initrd

Clevis automates LUKS full-disk encryption (FDE) unlocking in stage-1 initrd using either a network-bound Tang server, a local TPM2 chip, or a Shamir Secret Sharing (SSS) policy combining both. In systemd-based stage-1 (`boot.initrd.systemd.enable = true`), NixOS integrates Clevis through `systemd-ask-password` so automated decryption and interactive passphrase fallback operate concurrently on the same LUKS device.

## How `systemd-cryptsetup` and Clevis askpass interact

During stage-1 boot, `systemd-cryptsetup@<name>.service` attempts to unlock each encrypted volume declared in `boot.initrd.luks.devices`. When a keyfile is not directly available, `systemd-cryptsetup` posts a password query socket under `/run/systemd/ask-password/ask.*`:

```text
systemd-cryptsetup@cryptroot
        │
        ├──▶ /run/systemd/ask-password/ask.* ──▶ clevis-luks-askpass (Tang / TPM2 JWE)
        │                                    └──▶ systemd-tty-ask-password-agent (console fallback)
        ▼
  /dev/mapper/cryptroot unlocked
```

Whichever agent replies first with a valid LUKS slot passphrase unlocks the volume and cancels the remaining prompts. If the Tang server is offline or a TPM2 PCR check fails, the operator can immediately type the recovery passphrase at the console (or over initrd SSH) without waiting for a hard failure.

## Configuring Clevis in NixOS systemd stage-1

Enable systemd stage-1, initrd networking (when using Tang), and `boot.initrd.clevis`:

```nix
{
  boot.initrd.systemd.enable = true;

  boot.initrd.luks.devices.cryptroot = {
    device = "/dev/disk/by-partlabel/luks-root";
    allowDiscards = true;
  };

  # Required when Clevis binds to a remote Tang server
  boot.initrd.network = {
    enable = true;
    udhcpc.enable = false;
  };
  boot.initrd.systemd.network = {
    enable = true;
    networks."10-lan" = {
      matchConfig.Name = "en*";
      networkConfig.DHCP = "yes";
    };
  };

  boot.initrd.clevis = {
    enable = true;
    useTang = true;
    # Option A: JWE stored in a file bundled into initrd (or generated per host)
    devices.cryptroot.secretFile = ./secrets/cryptroot-clevis.jwe;
  };
}
```

> [!IMPORTANT]
> Any file referenced as a Nix path (`./secrets/cryptroot-clevis.jwe`) is copied into `/nix/store`, which is world-readable on the running system. A Clevis JWE is cryptographically bound to the Tang key or TPM2 policy, so it cannot be decrypted offline without access to the Tang server or the host's TPM2. Even so, if your threat model forbids exposing JWE metadata in `/nix/store`, bind the JWE directly into the LUKS2 token/LUKSMeta header with `clevis luks bind` instead of `secretFile`.

### Tang vs native `systemd-cryptenroll` TPM2

For pure TPM2 unlocking without a network Tang server, modern systemd stage-1 supports `systemd-cryptenroll` directly without Clevis:

```bash
# Enroll TPM2 into LUKS2 header (binds to PCR 7 Secure Boot state)
sudo systemd-cryptenroll --tpm2-device=auto --tpm2-pcrs=7 /dev/disk/by-partlabel/luks-root
```

Keep Clevis when you need **network-bound disk encryption (NBDE)** against Tang servers (so stolen drives cannot unlock offline even with the host's TPM) or **Shamir Secret Sharing** policies such as `tang AND tpm2`.

## Binding a LUKS2 volume to Tang

On a provisioned host (or during installation), bind a LUKS slot to one or more Tang servers:

```bash
# Bind LUKS volume to a Tang server (fetches Tang advertisement and writes JWE to LUKS2 token)
sudo clevis luks bind -d /dev/disk/by-partlabel/luks-root tang '{"url":"https://tang.internal.example"}'

# Verify the bound slot and pin configuration
sudo clevis luks list -d /dev/disk/by-partlabel/luks-root
```

Always retain at least one high-entropy recovery passphrase in another LUKS slot so a Tang outage or firmware update never bricks the machine.

## Adding an SSH emergency unlock path

For headless servers in racks or remote colocation, pair Clevis with `boot.initrd.network.ssh` so an operator can SSH into stage-1 and enter the recovery passphrase if Tang is unreachable:

```nix
{
  boot.initrd.network.ssh = {
    enable = true;
    port = 2222;
    authorizedKeys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... ops@bastion"
    ];
    hostKeys = [ "/etc/secrets/initrd/ssh_host_ed25519_key" ];
  };
}
```

Use a dedicated `hostKeys` keypair separate from the stage-2 `/etc/ssh/ssh_host_ed25519_key` because the initrd image is readable on `/boot`.

## Diagnosing stage-1 unlock failures

After boot, inspect stage-1 cryptsetup, network, and Clevis logs from the unified journal:

```bash
# Check cryptsetup and clevis units from the current boot
journalctl -b -u 'systemd-cryptsetup@*' -u 'clevis*' -u systemd-networkd
```

## Common failure modes

- **Missing NIC driver in stage-1**: If `boot.initrd.availableKernelModules` omits the host's Ethernet or SR-IOV driver (for example, `igc`, `ixgbe`, `r8169`, `virtio_net`), initrd networking never gets a DHCP lease and Tang unlock times out. Add the driver module explicitly and rebuild.
- **Clevis runs before network is online**: In custom systemd stage-1 configurations, if `clevis-luks-askpass` fires before DHCP completes, Tang HTTP requests fail immediately instead of waiting for `network-online.target`. Verify `systemd-networkd-wait-online.service` succeeds in `journalctl -b`.
- **TPM2 PCR mismatch after firmware or bootloader updates**: Binding Clevis or `systemd-cryptenroll` to PCR 0/2/4/7 breaks unattended unlock whenever UEFI firmware, `systemd-boot`, or Secure Boot keys change. Keep a recovery passphrase in a separate LUKS slot and re-seal after planned firmware upgrades.
- **DNS resolution in initrd**: If your Tang URL uses a hostname rather than an IP literal, ensure `systemd-resolved` or static `/etc/hosts` (`boot.initrd.network.postCommands` / `boot.initrd.systemd.contents`) is available in stage-1, or specify the Tang server by IP/URL with a local resolver.
