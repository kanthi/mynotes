---
title: OpenVPN Data Channel Offload (DCO)
---

# OpenVPN Data Channel Offload (DCO)

Traditional OpenVPN runs both its **control channel** (TLS handshake, authentication, route pushing, key rotation) and its **data channel** (AES-GCM/ChaCha20-Poly1305 encryption and packet forwarding) in user space over a `tun` character device. Every packet crosses the user-kernel boundary twice on ingress and twice on egress, capping single-core throughput around 300–600 Mbps on typical x86_64 servers and causing high context-switch overhead under load.

**OpenVPN Data Channel Offload (DCO)** splits the planes cleanly: the `openvpn` daemon (2.6+) still manages TLS, certificates, and peer state in user space, while the `ovpn-dco` kernel module handles encryption, decryption, replay protection, and UDP/TCP socket forwarding directly inside the Linux (or FreeBSD) kernel.

```text
Legacy OpenVPN (User-Space Data Plane):
  NIC -> Kernel -> /dev/net/tun -> user-space openvpn (encrypt) -> /dev/net/tun -> Kernel -> NIC
                   [context switch]                                [context switch]

OpenVPN with DCO (Kernel Data Plane):
  Control Plane:  openvpn daemon <--- Netlink ---> ovpn-dco kernel module
  Data Plane:     NIC -> Kernel (ovpn-dco AEAD + UDP/TCP) -> NIC   [zero user-space copies]
```

## Kernel Requirements and Architecture

In 2025–2026 deployments, DCO is available via two paths depending on kernel version:

- **Upstream Linux kernel (`ovpn`)**: Mainline Linux 6.14+ includes the upstream `ovpn` netlink driver, replacing the out-of-tree `ovpn-dco-v2` DKMS module.
- **Out-of-tree DKMS (`ovpn-dco`)**: Distributions on older LTS kernels (Ubuntu 22.04/24.04 with 5.15/6.8, RHEL 9) install `ovpn-dco` via DKMS or vendor packages from the OpenVPN repository.

Verify whether the kernel module is loaded and available:

```bash
modinfo ovpn-dco 2>/dev/null || modinfo ovpn
lsmod | grep -E '^ovpn'
```

OpenVPN 2.6+ auto-detects DCO at startup and logs `Using DCO` when all configuration directives are compatible.

## Supported Ciphers and Protocol Constraints

DCO is intentionally strict because the kernel module implements only modern AEAD ciphers and avoids legacy OpenVPN quirks that complicate fast-path packet processing.

| Feature | Legacy User-Space OpenVPN | OpenVPN DCO |
| :--- | :--- | :--- |
| **Data Ciphers** | AES-GCM, ChaCha20-Poly1305, AES-CBC, BF-CBC | **AEAD only**: `AES-256-GCM`, `AES-128-GCM`, `CHACHA20-POLY1305` |
| **Device Mode** | `dev tun` (L3) and `dev tap` (L2) | **`dev tun` (L3) only** |
| **Compression** | `comp-lzo`, `compress lz4` | **Not supported** (must be omitted) |
| **Fragmentation** | `--fragment` (user-space) | **Not supported** (rely on `--mssfix` / PMTUD) |
| **Transport** | UDP and TCP | UDP and TCP (with kernel socket splicing) |
| **Multihoming / `float`** | Supported | Supported (kernel updates peer endpoint on authenticated packet) |

> [!WARNING]
> If your configuration contains `--comp-lzo`, `--compress`, `--fragment`, `--dev tap`, or non-AEAD ciphers like `AES-256-CBC`, OpenVPN 2.6 silently or explicitly **disables DCO** and falls back to user-space `/dev/net/tun` processing. Always check the startup log for `DCO` status.

## Production Server and Client Configuration

Below is a minimal, DCO-compatible server configuration using OpenVPN 2.6+. Notice the absence of legacy directives and the explicit `data-ciphers` list.

```text
# /etc/openvpn/server/dco-server.conf
port 1194
proto udp4
dev tun0
topology subnet

# DCO-compatible AEAD ciphers only
data-ciphers AES-256-GCM:AES-128-GCM:CHACHA20-POLY1305
ncp-ciphers AES-256-GCM:AES-128-GCM:CHACHA20-POLY1305

server 10.88.0.0 255.255.255.0
push "route 10.100.0.0 255.255.0.0"

# Path MTU clamping instead of user-space --fragment
mssfix 1360

ca /etc/openvpn/pki/ca.crt
cert /etc/openvpn/pki/server.crt
key /etc/openvpn/pki/server.key
dh none
tls-crypt /etc/openvpn/pki/ta.key

keepalive 10 60
persist-key
persist-tun
verb 3
```

Key details in this configuration:
- `dh none`: Enables ephemeral ECDH (`X25519`/`secp384r1`) without static Diffie-Hellman parameters.
- `mssfix 1360`: Clamps inner TCP MSS so encrypted packets stay below typical WAN/PPPoE MTUs without needing `--fragment`.
- `persist-tun` and `persist-key`: Safe to keep for SIGHUP/USR1 restarts; DCO tears down and re-installs kernel keys cleanly via Netlink.

### Verifying DCO at Runtime

Start the service and confirm DCO is active rather than falling back to `/dev/net/tun`:

```bash
systemctl status openvpn-server@dco-server --no-pager
journalctl -u openvpn-server@dco-server -n 30 --no-pager | grep -i dco
```

Expected log output when DCO is active:

```text
Note: Kernel support for ovpn-dco missing? No, using DCO.
DCO device tun0 opened
peer-id=0 cipher=AES-256-GCM installed in kernel
```

You can also inspect the kernel interface directly with `ip link show dev tun0`. Unlike legacy OpenVPN, which creates a `tun` device (`link/none` with `NO-CARRIER` until user-space reads it), a DCO interface appears with driver type `ovpn-dco` (or `ovpn` on Linux 6.14+):

```bash
ip -d link show dev tun0
```

```text
7: tun0: <POINTOPOINT,MULTICAST,NOARP,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UNKNOWN mode DEFAULT group default qlen 1000
    link/none  promiscuity 0 allmulti 0 minmtu 68 maxmtu 65535
    ovpn-dco numtxqueues 1 numrxqueues 1 gso_max_size 65536 gso_max_segs 65535
```

## Performance Characteristics: DCO vs. User-Space vs. WireGuard

With DCO enabled, OpenVPN eliminates user-space packet copies and leverages kernel crypto API acceleration (`AES-NI`, `AVX2`/`AVX-512`, or ARMv8 Crypto Extensions).

- **Throughput**: On modern x86_64 servers, single-tunnel throughput jumps from ~400 Mbps (user-space) to **4–10+ Gbps** (DCO), putting it in the same performance tier as IPsec XFRM and WireGuard.
- **CPU utilization**: Interrupt and softirq processing replaces user-space `read()`/`write()` syscalls, cutting CPU per gigabit by 60–75%.
- **Multi-queue / NAPI**: Because `ovpn-dco` operates inside the kernel network stack, `fq_codel` / `cake` qdiscs and RPS/RFS packet steering work directly on the tunnel interface without user-space bufferbloat.

## Failure Modes and Troubleshooting

### 1. Silent Fallback to User-Space

**Symptom**: Throughput stalls below 500 Mbps and `top` shows `openvpn` saturating 100% of one CPU core.  
**Cause**: A client pushed or requested an incompatible option (`compress`, `fragment`, `cipher AES-256-CBC`), or the `ovpn-dco` module failed to load after a kernel upgrade (broken DKMS build).  
**Fix**: Check `dkms status` after kernel updates, enforce `data-ciphers AES-256-GCM:CHACHA20-POLY1305` on the server, and grep `journalctl` for `Disabling data channel offload`.

### 2. Asymmetric Routing / `iroute` Mismatches

**Symptom**: Client-to-server traffic works, but packets to a subnet behind a client (`iroute 10.50.0.0 255.255.255.0`) are dropped by the kernel.  
**Cause**: DCO maintains its own kernel-side peer routing table for `iroute` prefixes (matching the peer ID). If a static kernel route points to `tun0` without a matching `iroute` in the client's `ccd/` file, `ovpn-dco` does not know which peer ID owns the destination and drops the packet.  
**Fix**: Ensure every site-to-site subnet routed into `tun0` has both a server-side `route` directive and a per-client `iroute` in `--client-config-dir`.

### 3. Firewall / `conntrack` Interactions on UDP

Because DCO binds a kernel UDP socket directly, `nftables`/`iptables` rules on `INPUT` and `OUTPUT` apply normally, and `conntrack` tracks the outer UDP flow. However, if a client roams IP addresses (`float`), `ovpn-dco` updates the peer's outer source IP/port in kernel state immediately upon receiving a valid AEAD-authenticated packet; ensure stateful firewalls on the server do not drop packets if the client's source port changes behind symmetric NAT.
