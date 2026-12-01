---
title: 'Chapter 6: Getting Linux at Home'
---

# Chapter 6: Getting Linux at Home

You do not need to wipe your primary Windows or macOS laptop to learn Linux deeply. Running **Ubuntu 26.04 LTS** inside **VirtualBox** (or UTM/VMware Fusion on Apple Silicon) gives you a disposable, snapshot-capable Linux environment where breaking a config file is a 2-second rollback instead of a weekend reinstall.

## VirtualBox vs. Dual-Boot vs. Dedicated Hardware

| Approach | Risk to Host OS | Snapshots / Rollback | Best For |
|----------|-----------------|----------------------|----------|
| **VirtualBox VM** | Zero (isolated virtual disk) | Instant snapshots | Learning, experimenting with disks, services, and firewalls |
| **WSL2 (Windows)** | Very low | Export/import | Everyday CLI and dev tools (not a full boot/kernel/systemd lab) |
| **Dual-Boot** | Moderate (partition & UEFI changes) | Manual backups | Full GPU acceleration and native Linux desktop |
| **Spare Laptop / Mini-PC** | Zero | Reinstallable | Always-on homelab server and bare-metal practice |

## Setting Up Ubuntu 26.04 LTS in VirtualBox

1. Download the **Ubuntu 26.04 LTS Desktop** (or **Server**) ISO and verify its SHA-256 checksum.
2. Create a VM with **4096 MB RAM** (for Desktop; 2048 MB for Server), **2+ vCPUs**, **30 GB disk**, and enable **3D Acceleration** if using Desktop.
3. Complete the installer, then update and install VirtualBox Guest Additions (for clipboard sharing, dynamic screen resizing, and shared folders):

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y build-essential dkms linux-headers-$(uname -r)
```

4. **Take a Clean Baseline Snapshot:** Immediately after updating and confirming SSH works, power off the VM and take a VirtualBox snapshot named `00-clean-baseline`. Before any risky lab (disk partitioning, `iptables`/`nftables`, PAM edits), take a snapshot so you can always revert cleanly.
