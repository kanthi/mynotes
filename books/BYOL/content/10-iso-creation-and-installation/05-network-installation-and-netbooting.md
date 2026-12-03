---
title: Network Installation and Netbooting
---

# Network Installation and Netbooting

Network booting (netbooting) eliminates physical USB media and optical images by streaming the bootloader, kernel, `initramfs`, and root filesystem over Ethernet. In production fleets, bare-metal provisioning (PXE, iPXE, UEFI HTTP Boot) decouples hardware lifecycle from local storage: any server with a NIC can boot into a rescue environment, an automated installer, or a stateless diskless root.

## The Netboot Sequence: Legacy PXE vs. UEFI HTTP Boot

Traditional PXE (Preboot Execution Environment) relies on DHCP for IP assignment and boot server discovery, followed by **TFTP** (UDP port 69) to download the initial Network Bootstrap Program (NBP). Because TFTP is unencrypted, lacks windowing/congestion control over high-latency links, and struggles with large (>100 MB) `initramfs` images, modern 2025–2026 deployments use **UEFI HTTP Boot** or chainload **iPXE** over TFTP/HTTP.

```text
Client NIC Firmware (PXE / UEFI)
  │
  ├─(1) DHCP Discover (Option 60: PXEClient / HTTPClient, Option 93: Arch)
  │◀(2) DHCP Offer (next-server / Option 66 + bootfile / Option 67 or HTTP URL)
  │
  ├─(3) Fetch Stage-1 Bootloader:
  │       ├─ Legacy/PXE: TFTP -> pxelinux.0 or ipxe.efi
  │       └─ UEFI HTTP:  HTTPS/HTTP -> grubx64.efi or ipxe.efi
  │
  ├─(4) Fetch Kernel + Initramfs over HTTP/HTTPS (vmlinuz + initrd.img)
  │
  └─(5) Kernel + dracut/initramfs mounts root or installer stage2:
          ├─ Installer: inst.repo / preseed / cloud-init (autoinstall)
          └─ Diskless:  NFSv4 / NBD / SquashFS-over-HTTP + overlayfs
```

### Architecture Detection in DHCP

A mixed fleet (legacy BIOS x86_64, UEFI x86_64, and UEFI ARM64) cannot share a single boot binary. The DHCP server inspects **Option 93** (`client-system-arch`) in the client's `DHCPDISCOVER` packet to serve the exact binary:

| Option 93 Value | Firmware & Architecture | Typical Bootloader Binary |
| :--- | :--- | :--- |
| `0x0000` (0) | Legacy BIOS x86/x86_64 | `undionly.kpxe` (iPXE) or `pxelinux.0` |
| `0x0007` (7) | UEFI x86_64 (BC) | `ipxe.efi` or `grubx64.efi` / `shimx64.efi` |
| `0x0009` (9) | UEFI x86_64 (EFI) | `ipxe.efi` or `grubx64.efi` |
| `0x000b` (11) | UEFI ARM64 (`aarch64`) | `ipxe-arm64.efi` or `grubaa64.efi` |

## Building a Netboot Server with `dnsmasq` and HTTP

`dnsmasq` can act as a combined ProxyDHCP (coexisting with an existing corporate DHCP server), TFTP server, and DNS forwarder, while `nginx` or `caddy` serves the multi-gigabyte kernel, `initramfs`, and SquashFS payloads over HTTP.

Below is a working `dnsmasq` configuration in **ProxyDHCP** mode that does not conflict with an existing router's IP lease pool, yet intercepts PXE/UEFI boot requests and chainloads into iPXE:

```ini
# /etc/dnsmasq.d/pxe-netboot.conf
# Disable DNS if another DNS server handles the subnet
port=0

# Bind to the provisioning NIC
interface=eth0
bind-interfaces

# ProxyDHCP: provide boot info without handing out IP leases
dhcp-range=192.168.50.0,proxy

# Enable built-in TFTP server
enable-tftp
tftp-root=/srv/tftp

# Match client architecture (Option 93)
dhcp-match=set:bios,option:client-arch,0
dhcp-match=set:efi64,option:client-arch,7
dhcp-match=set:efi64_alt,option:client-arch,9
dhcp-match=set:arm64,option:client-arch,11

# Prevent infinite chainload loop: if the request already comes from iPXE,
# serve the iPXE script URL instead of the iPXE binary again.
dhcp-match=set:ipxe,175

pxe-service=tag:!ipxe,tag:bios,x86PC,"Boot iPXE (BIOS)",undionly.kpxe
pxe-service=tag:!ipxe,tag:efi64,x86-64_EFI,"Boot iPXE (UEFI)",ipxe.efi
pxe-service=tag:!ipxe,tag:efi64_alt,x86-64_EFI,"Boot iPXE (UEFI)",ipxe.efi
pxe-service=tag:!ipxe,tag:arm64,ARM64_EFI,"Boot iPXE (ARM64)",ipxe-arm64.efi

# Once iPXE is running (tag:ipxe), hand it the HTTP boot menu
dhcp-boot=tag:ipxe,http://192.168.50.10:8080/boot.ipxe
```

> [!IMPORTANT]
> Always guard against the **iPXE chainload loop** using `dhcp-match=set:ipxe,175` (DHCP Option 175). Without this tag, when iPXE issues its own DHCP request, `dnsmasq` will hand it `ipxe.efi` again indefinitely.

## Writing Dynamic iPXE Boot Scripts

iPXE replaces rigid static TFTP menus with a scriptable bootloader capable of HTTP/HTTPS downloads, hardware variable expansion (`${mac}`, `${uuid}`, `${arch}`), and interactive fallback menus.

```ipxe
#!ipxe

# Wait for link and obtain DHCP if needed
ifconf || dhcp

set base-url http://192.168.50.10:8080

menu Netboot Provisioning Menu (${arch} / ${mac})
item --gap --             ------------------------- Automated Installers -------------------------
item fedora42-ks          Fedora 42 Server (Kickstart Unattended)
item ubuntu2404-auto      Ubuntu 24.04 LTS (Cloud-Init Autoinstall)
item --gap --             ------------------------- Stateless / Rescue ---------------------------
item diskless-live        Boot Stateless Live Rootfs (HTTP SquashFS)
item shell                Drop to iPXE Shell
choose --timeout 5000 --default fedora42-ks target && goto ${target}

:fedora42-ks
kernel ${base-url}/images/fedora42/vmlinuz initrd=initrd.img \
  inst.repo=${base-url}/repos/fedora42/ \
  inst.ks=${base-url}/ks/${mac:hexhyp}.cfg \
  ip=dhcp rd.neednet=1
initrd ${base-url}/images/fedora42/initrd.img
boot

:ubuntu2404-auto
kernel ${base-url}/images/ubuntu2404/vmlinuz initrd=initrd \
  ip=dhcp url=${base-url}/isos/ubuntu-24.04.2-live-server-amd64.iso \
  autoinstall ds=nocloud-net;s=${base-url}/autoinstall/${mac:hexhyp}/ \
  cloud-config-url=/dev/null
initrd ${base-url}/images/ubuntu2404/initrd
boot

:diskless-live
kernel ${base-url}/images/live/vmlinuz initrd=initrd.img \
  root=live:${base-url}/images/live/rootfs.squashfs \
  rd.live.ram=1 ip=dhcp rd.neednet=1
initrd ${base-url}/images/live/initrd.img
boot

:shell
shell
```

Notice `${mac:hexhyp}`: iPXE formats the NIC's MAC address with hyphens (e.g., `52-54-00-12-34-56`), allowing per-host Kickstart or `cloud-init` autoinstall profiles served dynamically by `nginx` or a lightweight Go/Python provisioning API.

## UEFI HTTP Boot (Zero-TFTP Provisioning)

Modern UEFI 2.5+ firmware natively implements an HTTP/HTTPS client stack, eliminating TFTP and `undionly.kpxe` entirely. To trigger UEFI HTTP Boot via ISC Kea or `dnsmasq`, the DHCP response sets **Option 60** (`vendor-class`) to `HTTPClient` and **Option 67** (`bootfile-name`) directly to an HTTP or HTTPS URL:

```ini
# dnsmasq UEFI HTTP Boot snippet (requires full DHCP or compatible ProxyDHCP)
dhcp-match=set:httpboot,option:vendor-class,HTTPClient
dhcp-option=tag:httpboot,60,"HTTPClient"
dhcp-boot=tag:httpboot,http://192.168.50.10:8080/efi/bootx64.efi
```

For HTTPS boot, the target server's TLS CA certificate must be enrolled into the machine's UEFI firmware (`TlsCaCertificate` variable via `efivar` or Redfish BMC API), otherwise firmware verification rejects the payload before GRUB or iPXE ever executes.

## Secure Boot Considerations

When UEFI Secure Boot is enabled on production servers, unsigned `ipxe.efi` binaries will be rejected by firmware with a `Security Violation` error. You have two production paths:

1. **Signed Shim Chain**: Serve `shimx64.efi` (signed by Microsoft UEFI CA) -> `grubx64.efi` (signed by the distro) -> signed `vmlinuz`. Configure `grub.cfg` via TFTP/HTTP instead of iPXE.
2. **Custom MOK / PK Enrollment**: Sign your own `ipxe.efi` and kernel images using `sbsign` with an internal X.509 key, and enroll the public certificate into the server's `db` or Machine Owner Key (MOK) store via BMC/Redfish automation.

## Failure Modes in Netboot Pipelines

- **Multiple NICs and `BOOTIF` mismatches**: A server with four Ethernet ports may PXE-boot on `eth0`, but the kernel enumerates `eth2` first. Pass `IPAPPEND 2` (PXELINUX) or `BOOTIF=01-${net0/mac:hexhyp}` (iPXE) along with `rd.neednet=1` so `dracut` brings up the exact interface that booted.
- **Missing `initrd=` parameter on UEFI kernels**: When booting Linux directly from iPXE in UEFI mode (EFISTUB), the kernel does not know which cpio blob is the initramfs unless `initrd=initrd.img` is explicitly passed on the `kernel` command line and the `initrd` filename matches.
- **RAM exhaustion on `rd.live.ram=1` or Ubuntu `url=`**: Streaming a 2.5 GB ISO into tmpfs requires at least 4–6 GB of system RAM (image size + decompressed overlay + installer runtime). On low-memory nodes, mount the rootfs over NFSv4 or NBD rather than copying the entire SquashFS into RAM.
