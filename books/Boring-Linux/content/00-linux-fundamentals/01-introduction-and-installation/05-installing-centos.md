---
title: 'Chapter 5: Installing CentOS'
---

# Chapter 5: Installing CentOS

This chapter walks through installing **CentOS Stream 10** (the upstream continuous-delivery distribution for Red Hat Enterprise Linux 10) inside VirtualBox, configuring static networking with `nmcli`, managing packages with `dnf`, and logging in remotely via SSH.

## 1. Creating the VirtualBox VM

1. Download the **CentOS Stream 10 `boot` or `dvd1` ISO** (`x86_64` or `aarch64`).
2. Create a VirtualBox VM with **2048 MB RAM** (minimum for the Anaconda installer), **2 vCPUs**, **20 GB disk**, and a **NAT** or **Bridged/Host-Only** network adapter.
3. Boot the ISO and select **Install CentOS Stream 10**.

## 2. Anaconda Installer Essentials

- **Installation Destination:** Select the 20 GB virtual disk (automatic LVM/XFS layout).
- **Software Selection:** Choose **Minimal Install** (or **Server** without GUI) for a clean, fast enterprise host.
- **Network & Host Name:** Toggle the Ethernet interface **ON**, set hostname `centos10-lab.lab.internal`, and click **Apply**.
- **User Settings:** Create an administrative user (`lab`, checked *Make this user administrator* so it joins the `wheel` group) and lock or set a strong root password.

## 3. Static IP Configuration with NetworkManager (`nmcli`)

Enterprise Linux 10 manages networking through **NetworkManager** (keyfiles under `/etc/NetworkManager/system-connections/`):

```bash
# List active connections and device names
nmcli connection show

# Set a static IPv4 address, gateway, and DNS on connection "enp0s3"
sudo nmcli connection modify enp0s3 \
  ipv4.method manual \
  ipv4.addresses 192.168.56.20/24 \
  ipv4.gateway 192.168.56.1 \
  ipv4.dns "1.1.1.1 9.9.9.9"

# Re-activate connection and verify
sudo nmcli connection up enp0s3
ip -br addr
```

## 4. Package Management with `dnf`

```bash
sudo dnf check-update
sudo dnf upgrade -y
sudo dnf install -y vim-enhanced git curl bash-completion man-pages
dnf search tmux
dnf info openssh-server
```

## 5. Remote Logon via SSH and `firewalld`

CentOS Stream 10 ships with **`firewalld`** active and **SELinux** in `Enforcing` mode (`getenforce`). Confirm SSH is enabled and allowed through the firewall:

```bash
sudo systemctl enable --now sshd
sudo firewall-cmd --list-services   # Confirm "ssh" is listed
```

From your host workstation:

```bash
ssh lab@192.168.56.20
```
