---
title: 'Network Boot: PXE, iPXE, UEFI HTTP Boot and TFTP'
---

# Network Boot: PXE, iPXE, UEFI HTTP Boot and TFTP

Bare-metal provisioning, diskless compute clusters, and automated OS installation rely on network boot: the ability for a machine's NIC firmware to acquire an IP address, locate a bootstrap binary over the network, and execute it before any local storage driver or operating system exists. Understanding the handoff between DHCP, TFTP, iPXE, and UEFI HTTP Boot eliminates the brittle timeouts and architecture mismatches that plague large-scale provisioning pipelines.

## The Network Boot Sequence

Every network boot follows a three-stage bootstrap chain:

1. **Discovery (DHCP)**: The NIC firmware broadcasts a `DHCPDISCOVER` containing options that identify its CPU architecture, firmware mode (Legacy BIOS vs. UEFI), and boot protocol capability (PXE vs. HTTP).
2. **Stage-1 Bootstrap**: The DHCP server (or a ProxyDHCP server) returns the network location of a small initial loader—traditionally a TFTP server IP (`siaddr` / Option 66) and filename (Option 67), or an HTTP/HTTPS URI in UEFI HTTP Boot.
3. **Stage-2 OS Load**: The initial loader initializes full TCP/IP, TLS, or HTTP stacks, fetches the Linux kernel (`vmlinuz`), initial RAM disk (`initrd`), and root filesystem (`squashfs` or kickstart/cloud-init config), and transfers execution to the kernel.

```text
[NIC Firmware] --(1. DHCPDISCOVER: Opt 60, 93, 94, 97)--> [DHCP Server]
[NIC Firmware] <--(2. DHCPOFFER: siaddr/Opt 66 + Opt 67)-- [DHCP Server]
[NIC Firmware] --(3. TFTP RRQ or HTTP GET)--------------> [Boot Server]
[Stage-1 Boot] --(4. iPXE / GRUB / Shim loads kernel)---> [OS Kernel]
```

## DHCP Options Driving Network Boot

DHCP servers distinguish between standard OS DHCP clients and pre-boot firmware using specific DHCPv4 (and corresponding DHCPv6) options:

| Option | Name | Purpose | Example Value |
| :--- | :--- | :--- | :--- |
| `60` | Vendor Class Identifier | Identifies firmware stack & protocol | `PXEClient:Arch:00007:UNDI:003016` or `HTTPClient:Arch:00016:UNDI:003001` |
| `93` | Client System Architecture (RFC 4578) | 16-bit integer specifying CPU & firmware | `0` (x86 BIOS), `7` (x64 UEFI BC), `9` (x64 UEFI), `11` (ARM64 UEFI) |
| `66` | TFTP Server Name | IP or hostname of TFTP server (if `siaddr` unused) | `10.20.0.10` |
| `67` | Bootfile Name | Path or URL to Stage-1 loader | `ipxe.efi` or `http://boot.example.internal/ipxe.efi` |

> [!IMPORTANT]
> Never serve a single static `bootfile-name` across a mixed fleet. An x64 UEFI host (`Arch 7` or `9`) cannot execute a Legacy BIOS `pxelinux.0` binary, and an ARM64 server (`Arch 11`) cannot execute an x64 `.efi` binary. Always classify clients dynamically on Option 93 (or Option 60).

### ProxyDHCP (UDP Port 4011)

When an enterprise DHCP team controls IP allocation and refuses to add PXE Options 66/67, **ProxyDHCP** separates IP leasing from boot instructions:
- The client broadcasts `DHCPDISCOVER` with Option 60 (`PXEClient...`).
- The primary DHCP server replies with an IP address (`yiaddr`), subnet mask, and gateway—no bootfile.
- A separate ProxyDHCP server (`dnsmasq --dhcp-range=10.20.0.0,proxy` or Pixiecore) sees the same broadcast and sends a `DHCPOFFER` with `yiaddr = 0.0.0.0` plus Option 60 (`PXEClient`) and bootfile metadata.
- The client merges the IP lease from the primary server with the boot instructions from the ProxyDHCP server over UDP port `4011`.

> [!WARNING]
> Because ProxyDHCP relies on receiving the client's initial broadcast, every router `ip helper-address` / `dhcrelay` on the client's VLAN must forward DHCP broadcasts to **both** the primary DHCP server and the ProxyDHCP server.

## TFTP: Mechanics, Extensions, and Performance Limits

Trivial File Transfer Protocol (TFTP, RFC 1350) runs over UDP port `69` with zero built-in authentication, encryption, or directory listing.

### Why Classic TFTP Is Slow

Classic TFTP uses a strict stop-and-wait lockstep: each 512-byte `DATA` block must be acknowledged (`ACK`) before the next block is sent. Over a 20 ms WAN link, transferring a 100 MB `initrd` at 512 bytes per RTT takes over 65 minutes (`200,000 blocks * 0.02 s`).

Modern TFTP servers and PXE/UEFI clients negotiate three critical RFC extensions in the initial Read Request (`RRQ`):
- **`blksize` (RFC 2348)**: Increases payload size up to `1468` bytes (fitting cleanly in a 1500-byte Ethernet MTU: `20` IPv4 + `8` UDP + `4` TFTP + `1468` data = `1500`). Avoid `blksize > 1468` unless jumbo frames are verified end-to-end; IP fragmentation on UDP TFTP destroys reliability.
- **`tsize` (RFC 2349)**: Allows the client to pre-allocate memory before downloading.
- **`windowsize` (RFC 7440)**: Sends `N` blocks (e.g., `windowsize=16`) per `ACK`, multiplying throughput over higher-RTT links.

Even with `blksize` and `windowsize`, TFTP lacks TLS, retries poorly under packet loss, and triggers firewall problems because the server switches from UDP port `69` to a **random ephemeral source port** for the `DATA` stream (requiring `nf_conntrack_tftp` on stateful firewalls).

## iPXE: Chainloading Beyond TFTP

**iPXE** is an open-source network boot firmware that replaces or chainloads on top of vendor PXE ROMs. Instead of pulling huge kernels and rootfs images over TFTP, you serve a tiny ~1 MB `ipxe.efi` (or `undionly.kpxe` for Legacy BIOS) over TFTP once, and iPXE immediately upgrades the transport to **HTTP/HTTPS, iSCSI, or AoE** at full line rate.

### Breaking the Infinite Chainloading Loop

When `ipxe.efi` boots, it sends its own `DHCPDISCOVER`. If the DHCP server blindly responds with `ipxe.efi` again, the host loops forever. Break the loop using Option 77 (`User-Class: iPXE`) or Option 175 (iPXE encapsulated options) so the first request gets `ipxe.efi` and the second request from iPXE gets the boot script URL (e.g., `http://boot.example.internal/boot.ipxe`).

### Production Kea DHCPv4 Configuration for PXE + iPXE + UEFI HTTP Boot

This `kea-dhcp4.conf` snippet uses client classification to serve the right binary for BIOS, x64 UEFI, ARM64 UEFI, iPXE, and native UEFI HTTP Boot:

```json
{
  "Dhcp4": {
    "client-classes": [
      {
        "name": "iPXE",
        "test": "option[77].hex == 'iPXE'",
        "boot-file-name": "http://10.20.0.10/boot.ipxe"
      },
      {
        "name": "UEFI-HTTP-x64",
        "test": "substring(option[60].hex, 0, 10) == 'HTTPClient' and option[93].hex == 0x0010",
        "option-data": [
          { "name": "vendor-class-identifier", "data": "HTTPClient" }
        ],
        "boot-file-name": "http://10.20.0.10/ipxe-x64.efi"
      },
      {
        "name": "PXE-UEFI-x64",
        "test": "not member('iPXE') and (option[93].hex == 0x0007 or option[93].hex == 0x0009)",
        "next-server": "10.20.0.10",
        "boot-file-name": "ipxe-x64.efi"
      },
      {
        "name": "PXE-UEFI-ARM64",
        "test": "not member('iPXE') and option[93].hex == 0x000b",
        "next-server": "10.20.0.10",
        "boot-file-name": "ipxe-arm64.efi"
      },
      {
        "name": "PXE-BIOS",
        "test": "not member('iPXE') and option[93].hex == 0x0000",
        "next-server": "10.20.0.10",
        "boot-file-name": "undionly.kpxe"
      }
    ]
  }
}
```

An example `boot.ipxe` script served over HTTP:

```text
#!ipxe
set base-url http://10.20.0.10/images/ubuntu-24.04
kernel ${base-url}/vmlinuz initrd=initrd ip=dhcp cloud-init=enabled ds=nocloud;s=http://10.20.0.10/seed/${mac:hexhyp}/
initrd ${base-url}/initrd
boot
```

## UEFI HTTP Boot: Eliminating TFTP Completely

UEFI Specification 2.5+ introduced native **UEFI HTTP Boot** (Architecture Type `0x0010` / `16` for x64, `0x0013` / `19` for ARM64 in Option 93, and `HTTPClient` in Option 60). Unlike PXE, UEFI HTTP Boot:
- Never touches TFTP or UDP port `69`.
- Downloads the Stage-1 EFI binary (`grubx64.efi`, `shimx64.efi`, or `ipxe-x64.efi`) directly over TCP/HTTP or TLS/HTTPS (`443`), traversing WANs, NATs, and load balancers cleanly.
- Requires the DHCP server to echo `HTTPClient` in Option 60 (`vendor-class-identifier`) alongside the `http://` or `https://` URI in Option 67 (`bootfile-name`).

> [!TIP]
> For HTTPS UEFI Boot, the server's TLS root CA certificate must be enrolled in the target machine's UEFI firmware (`TlsCaCertificate` variable via Redfish or BMC provisioning). Otherwise, firmware TLS validation aborts before any OS loads.

## Failure Modes and Verification

### Verifying TFTP and HTTP Boot Servers

Test TFTP block-size negotiation and HTTP boot endpoints directly from a provisioning host before booting bare metal:

```bash
# Test TFTP download with 1468-byte block size
tftp 10.20.0.10 -c get ipxe-x64.efi /tmp/test.efi

# Verify HTTP boot script and kernel headers
curl -I http://10.20.0.10/boot.ipxe
```

### Common Failure Modes

- **UEFI Secure Boot Rejects Unsigned `ipxe.efi`**: When Secure Boot is enabled in firmware, booting an unsigned `ipxe.efi` fails with `Security Violation` or `Access Denied`. Either sign `ipxe.efi` with a Machine Owner Key (MOK) enrolled in firmware, or chainload `shimx64.efi` -> signed `grubx64.efi`.
- **TFTP Timeouts Behind NAT/Firewall**: The client reaches UDP `69`, but the server's `OACK`/`DATA` reply from an ephemeral UDP port is dropped. Enable the TFTP conntrack helper (`modprobe nf_conntrack_tftp` + `ct helper set tftp` in `nftables`) or migrate to UEFI HTTP Boot.
- **PortFast / STP Forwarding Delay**: Access switch ports without `spanning-tree portfast` (edge port) spend 30 seconds in `Listening`/`Learning` when the NIC resets during PXE initialization, causing `DHCPDISCOVER` to time out before the link forwards frames. Always enable edge-port mode on server access ports.
