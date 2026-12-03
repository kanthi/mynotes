---
title: Disaster recovery notes
---

# Disaster recovery notes

An infrastructure repository that has never been tested against a blank disk is an unverified hypothesis. Disaster recovery proves that the frozen flake (`capstone-a-v1.0`), declarative `disko` partitioning, and offline key backups can reconstruct `nix-target-01` from zero state within a measured recovery time objective (RTO).

## Pre-wipe verification and key custody

Before destroying the target disk, verify that every piece of un-derivable state exists outside the target VM. Declarative NixOS rebuilds the OS, packages, systemd units, and directory structure, but it cannot recreate lost private keys or unbacked-up application databases.

Run the pre-wipe audit on the operator workstation:

1. **Confirm freeze tag**: `git checkout capstone-a-v1.0 && git status`
2. **Verify offline `age` key**: Confirm the operator's `age` private key (`~/.config/sops/age/keys.txt` or hardware backup) decrypts `secrets/nix-target-01.yaml` locally:
   ```bash
   nix run nixpkgs#sops -- -d secrets/nix-target-01.yaml > /dev/null && echo "KEY OK"
   ```
3. **Verify host SSH key backup or re-key plan**: Decide whether you are restoring the original `/etc/ssh/ssh_host_ed25519_key` from offline backup (zero re-encryption needed) or generating a fresh host key on the wiped VM and running `sops updatekeys` from the operator workstation.
4. **Take a hypervisor safety snapshot** (for lab rollback comparison only; do not rely on it during the DR timer):
   ```bash
   virsh snapshot-create-as nix-target-01 pre-dr-baseline "Before DR wipe drill"
   ```

> [!CAUTION]
> Never store the offline `age` master key or host SSH private key inside the git repository or on the target VM's root disk alone. If both the operator workstation and target host are lost simultaneously, only an offline backup (encrypted USB or password manager vault) allows secret recovery.

## Declarative disk layout with disko

Ensure `hosts/nix-target-01/disko.nix` defines the complete partition table, GPT labels, EFI system partition, and root filesystem so `disko` formats and mounts `/mnt` deterministically without interactive `parted` commands. See [Disko](../07-ops-and-fleet/01-disko.md) for LUKS encryption and Btrfs subvolume layouts.

```nix
# hosts/nix-target-01/disko.nix
{ ... }:
{
  disko.devices.disk.main = {
    type = "disk";
    device = "/dev/vda";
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

## Executing the timed wipe and rebuild

Record the exact start timestamp (`T0`) before wiping the target disk. In a KVM lab, boot `nix-target-01` from the NixOS minimal ISO or overwrite `/dev/vda` via `nixos-anywhere` over SSH from the operator workstation.

```bash
# Record T0
date -Iseconds | tee ~/lab/nixos/capstone/dr/t0-start.txt
```

### Option A: Automated remote rebuild with nixos-anywhere

`nixos-anywhere` boots the target into a `kexec` RAM installer, runs `disko` to partition and format `/dev/vda`, injects extra files (such as a restored SSH host key), and installs the locked flake closure in a single command.

```bash
# Stage restored SSH host key in a temporary directory with strict permissions
install -d -m 755 /tmp/dr-extra/etc/ssh
# Copy your offline-backed-up host key into /tmp/dr-extra/etc/ssh/ssh_host_ed25519_key (0600)

nix run nixpkgs#nixos-anywhere -- \
  --flake .#nix-target-01 \
  --extra-files /tmp/dr-extra \
  root@10.77.0.20 \
  2>&1 | tee ~/lab/nixos/capstone/dr/nixos-anywhere.log

rm -rf /tmp/dr-extra
```

### Option B: Manual ISO wipe and nixos-install

When `kexec` is unavailable (for example on strict UEFI firmware or low-RAM guests), boot the NixOS 26.05 minimal ISO, wipe the partition table, and run `disko` + `nixos-install` directly:

```bash
# Inside the NixOS installer ISO on nix-target-01
sudo wipefs -a /dev/vda

# Partition and format using the frozen flake's disko configuration
sudo nix --experimental-features "nix-command flakes" run github:nix-community/disko -- \
  --mode destroy,format,mount \
  --flake github:your-org/your-repo/capstone-a-v1.0#nix-target-01

# Restore host SSH key into /mnt/etc/ssh/ssh_host_ed25519_key (chmod 600) before install
sudo nixos-install --no-root-passwd \
  --flake github:your-org/your-repo/capstone-a-v1.0#nix-target-01

sudo reboot
```

> [!TIP]
> Passing `--option substituters "http://10.77.0.10:5000 https://cache.nixos.org"` during `nixos-install` pulls pre-built closures from your Harmonia cache instead of recompiling or fetching everything from upstream, cutting recovery time significantly.

## Post-recovery verification and timing log

Once `nix-target-01` reboots into the freshly installed system, verify SSH access, `sops-nix` decryption, and the reverse-proxy health probe, then record `T1`:

```bash
# Verify services and front door
ssh ops@10.77.0.20 "systemctl is-active sops-nix capstone-app caddy"
curl -sk --resolve app.lab.internal:443:10.77.0.20 https://app.lab.internal/healthz

# Record T1
date -Iseconds | tee ~/lab/nixos/capstone/dr/t1-end.txt
```

Write `docs/DR-PLAN.md` with the measured recovery time, every manual workaround encountered during the drill, and the exact commands that succeeded. Commit any documentation fixes on a post-DR branch or after unfreezing so future drills start with accurate instructions.

```markdown
# DR-PLAN.md — Timing Log (capstone-a-v1.0)
- **T0 (wipe start)**: 2026-12-03T14:00:00Z
- **T1 (healthz 200)**: 2026-12-03T14:09:42Z
- **Measured RTO**: 9m 42s
- **Method**: `nixos-anywhere` with Harmonia cache (`10.77.0.10:5000`)
- **Doc fixes applied**: Added `umask=0077` to ESP mountOptions in `disko.nix` to silence systemd-boot warning.
```

## Disaster recovery failure modes

| Failure symptom | Underlying cause | Fix |
| :--- | :--- | :--- |
| `nixos-anywhere` hangs during `kexec` | Target VM has < 2 GB RAM for RAM-backed NixOS installer | Allocate >= 2 GB RAM or use Option B (minimal ISO + `disko`) |
| Rebuilt host boots, but `capstone-app` fails on missing secret | New host generated a fresh SSH key not listed in `.sops.yaml` | Restore backed-up host key via `--extra-files` or update `.sops.yaml` and run `sops updatekeys` |
| `nixos-install` fails with `No space left on device` on `/boot` | EFI partition sized too small (< 256 MB) for multiple kernels | Set `ESP.size = "512M"` in `disko.nix` and limit `boot.loader.systemd-boot.configurationLimit` |
| `curl` fails after reboot with connection refused | Host came up with different DHCP address or wrong interface name | Verify `hardware-configuration.nix` and static IP in `hosts/nix-target-01/default.nix` |

With the host proven rebuildable from a blank disk under a measured RTO, continue to [Rollback and tests](07-rollback-and-tests.md) to verify generation rollbacks and keep the full test suite green.
