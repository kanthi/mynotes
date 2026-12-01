---
title: 'Chapter 4: Installing Debian'
---

# Chapter 4: Installing Debian

This chapter walks through installing **Debian 13 ("Trixie")** inside a VirtualBox virtual machine, configuring a hostname and static IP address, enabling SSH, and managing packages with `apt`.

## 1. Creating the VirtualBox VM

1. Download the official **Debian 13 `netinst` ISO** (`amd64` or `arm64` matching your host CPU) and verify its `SHA256SUMS`.
2. In VirtualBox, create a new VM:
   - **Name:** `debian13-lab`
   - **RAM:** `2048 MB` (2 GiB is plenty for a headless server)
   - **Disk:** `20 GB` dynamically allocated VDI
   - **Network:** Adapter 1 = **NAT** (internet access for `apt`) or **Bridged** / **Host-Only** (direct SSH from your host)
3. Attach the Debian 13 ISO to the virtual optical drive and boot.

## 2. Step-by-Step Installer Choices

- Choose **Install** (text installer — faster and works identically over serial consoles).
- **Hostname:** `debian13-lab`, domain: `lab.internal`.
- **Root password & user:** Leave the root password blank if you want the installer to automatically add your regular user (`lab`) to the `sudo` group; otherwise set a root password and run `usermod -aG sudo lab` afterward.
- **Partitioning:** Choose *Guided - use entire disk* -> *All files in one partition* for a learning VM.
- **Software selection (`tasksel`):** Uncheck desktop environments for a clean server; check **SSH server** and **standard system utilities**.

## 3. Hostname and Static IP Configuration

Verify or change the hostname after first boot:

```bash
hostnamectl
sudo hostnamectl set-hostname debian13-lab
```

On minimal Debian 13 servers using `ifupdown`, inspect your interface name (`ip -br link`) and configure `/etc/network/interfaces` (or use `nmcli` if `NetworkManager` is installed):

```text
# /etc/network/interfaces (example static IP on enp0s3)
auto enp0s3
iface enp0s3 inet static
    address 192.168.56.10/24
    gateway 192.168.56.1
    dns-nameservers 1.1.1.1 9.9.9.9
```

Apply and verify:

```bash
sudo systemctl restart networking
ip -br addr
ip route
```

## 4. Essential Package Management with `apt`

```bash
sudo apt update                    # Refresh package indexes
sudo apt upgrade -y                # Apply security and bugfix updates
sudo apt install -y vim curl git htop man-db
apt search ripgrep                 # Search repository metadata
apt show openssh-server            # Inspect package version and dependencies
sudo apt autoremove --purge        # Clean up unused transitive dependencies
```
