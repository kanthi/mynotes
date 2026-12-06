---
title: VXLAN Data Plane
---

# VXLAN Data Plane

**Virtual Extensible LAN (VXLAN)**, specified in [RFC 7348](https://datatracker.ietf.org/doc/html/rfc7348), encapsulates Layer 2 Ethernet frames inside Layer 3 UDP/IP packets. It decouples tenant broadcast domains from physical switch VLAN limits (4,094 IDs under IEEE 802.1Q) by introducing a 24-bit **VXLAN Network Identifier (VNI)** capable of addressing 16,777,216 isolated segments across any routed IP underlay.

## Encapsulation Anatomy and Header Overhead

A **VXLAN Tunnel Endpoint (VTEP)**—running in a top-of-rack switch ASIC, a SmartNIC/DPU, or the Linux kernel—wraps the original inner Ethernet frame in four outer headers:

```text
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                Outer Ethernet Header (14 bytes)               |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                  Outer IPv4 Header (20 bytes)                 |
|                 (or Outer IPv6 Header: 40 bytes)              |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|  Outer UDP Src Port (entropy) |  Outer UDP Dst Port (4789)    |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|  UDP Length                   |  UDP Checksum (0 or computed) |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|R|R|R|R|I|R|R|R|            Reserved (24 bits)                 |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|        VXLAN Network Identifier (VNI, 24 bits) |  Reserved    |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|              Inner Ethernet Header (14 bytes)                 |
|              + Inner Payload (up to 1500 bytes)               |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

Every field in the 8-byte VXLAN header and outer UDP wrapper has a specific forwarding role:

- **Outer UDP Destination Port (`4789`)**: IANA-assigned VXLAN port. (Older Linux deployments before RFC 7348 standardization sometimes used `8472`; always explicitly set `dstport 4789` in production.)
- **Outer UDP Source Port**: Computed by hashing the inner frame's 5-tuple (or L2/L3/L4 headers) into the ephemeral range (`49152`–`65535`). Because underlay spine routers hash on the outer 5-tuple for Equal-Cost Multi-Path (ECMP) load balancing, varying the outer UDP source port spreads flows from a single VTEP pair across all spine links.
- **Outer UDP Checksum**: RFC 7348 recommends setting the outer IPv4 UDP checksum to `0` to avoid per-packet checksum computation on inner frames that already carry TCP/UDP checksums. Over **IPv6**, RFC 6935/6936 requires a non-zero UDP checksum unless hardware/kernel zero-checksum negotiation (`udp6zerocsumtx`/`udp6zerocsumrx`) is explicitly enabled on both VTEPs.
- **I-Flag (bit 4)**: Must be set to `1` to indicate a valid 24-bit VNI.
- **VNI (24 bits)**: Identifies the virtual L2 domain. Inner 802.1Q VLAN tags are normally stripped by the ingress VTEP before encapsulation (unless configured for VLAN-aware/Q-in-VNI).

### MTU Overhead Math

Encapsulation adds **50 bytes** over IPv4 (`14` outer Eth + `20` outer IPv4 + `8` UDP + `8` VXLAN) or **70 bytes** over IPv6 (`14` + `40` + `8` + `8`), excluding inner 802.1Q tags (+4 bytes if preserved).

| Underlay Type | Inner Payload MTU | Required Underlay MTU | Recommended Production Underlay |
| :--- | :--- | :--- | :--- |
| IPv4 | 1500 B | 1550 B | 9000–9216 B (Jumbo) |
| IPv6 | 1500 B | 1570 B | 9000–9216 B (Jumbo) |
| IPv4 + Inner 802.1Q | 1500 B | 1554 B | 9000–9216 B (Jumbo) |

> [!IMPORTANT]
> VXLAN packets should be sent with the outer IP `DF` (Don't Fragment) bit set. If the underlay MTU is `1500` and cannot be raised, reduce the inner workload MTU to `1450` (IPv4) or `1430` (IPv6) via DHCP Option 26 / RA MTU, because fragmenting VXLAN UDP packets in the underlay breaks hardware offloads and causes severe packet reordering.

## BUM Traffic Handling Without a Control Plane

A VXLAN data plane must deliver **BUM** traffic—**B**roadcast (ARP, DHCP), **U**nknown unicast, and **M**ulticast—to all VTEPs participating in a given VNI. Without a control plane like [EVPN](04-evpn-control-plane-intro.md), VTEPs use one of two underlay mechanisms:

1. **Underlay IP Multicast (RFC 7348 original model)**: Each VNI maps to an underlay multicast group (e.g., `239.1.1.100`). The ingress VTEP sends a single encapsulated packet to the multicast group, and underlay PIM-SM/SSM routers replicate it to all VTEPs that joined the group via IGMP. This requires multicast routing in the spine/leaf fabric, which many data-center operators avoid.
2. **Head-End Replication (Ingress Replication)**: The ingress VTEP maintains a list of remote VTEP IPs for each VNI and unicasts a copy of every BUM frame to each peer. This requires zero multicast configuration in the underlay, at the cost of $O(N)$ bandwidth replication at the source VTEP.

## Linux Kernel VXLAN Data Plane

Linux implements VXLAN in `drivers/net/vxlan/` and integrates it with the standard Linux bridge (`br0`) for L2 switching.

### Point-to-Multipoint Static Ingress Replication

On two hosts with underlay loopback/fabric IPs `10.0.0.1` (VTEP-1) and `10.0.0.2` (VTEP-2), create a bridge and attach a VXLAN device for VNI `10010`:

```bash
# On VTEP-1 (10.0.0.1)
ip link add br-vni10010 type bridge
ip link set br-vni10010 up

ip link add vxlan10010 type vxlan \
  id 10010 \
  local 10.0.0.1 \
  dstport 4789 \
  nolearning

# Attach vxlan10010 to the bridge and bring it up
ip link set vxlan10010 master br-vni10010
ip link set vxlan10010 up

# Populate the BUM replication list (all-zeros MAC = BUM flood target)
bridge fdb append 00:00:00:00:00:00 dev vxlan10010 dst 10.0.0.2

# Optional: statically pin a known remote MAC to avoid flooding
bridge fdb replace 52:54:00:aa:bb:02 dev vxlan10010 dst 10.0.0.2
```

Notice `nolearning` disables data-plane source-MAC learning on `vxlan10010` when an external control plane (like FRRouting EVPN) populates the FDB. For standalone flood-and-learn without a control plane, omit `nolearning` (learning is enabled by default) so the kernel records `(inner_src_mac -> outer_src_ip)` in the VXLAN FDB upon receiving frames.

### Underlay Multicast Mode

```bash
# On both VTEPs, bind VNI 10010 to multicast group 239.1.1.100 over eth0
ip link add vxlan10010 type vxlan \
  id 10010 \
  group 239.1.1.100 \
  dev eth0 \
  dstport 4789
```

### Inspecting FDB and VXLAN Parameters

```bash
# Show VXLAN device attributes (VNI, local IP, port, learning, checksum flags)
ip -d link show vxlan10010

# Inspect the VXLAN FDB (remote VTEP mappings) and bridge FDB
bridge fdb show dev vxlan10010
bridge fdb show br br-vni10010
```

## Hardware Offloads and NIC Acceleration

Modern 25G/100G/400G NICs (NVIDIA ConnectX, Intel E810, Broadcom NetXtreme) support **VXLAN hardware offloads** (`tx-udp_tnl-segmentation`, `rx-udp_tnl-csum`):

- **Inner TSO/GSO**: The kernel passes a large 64 KB inner TCP segment to the NIC, and the NIC segments it into MTU-sized frames, prepending the outer Eth/IP/UDP/VXLAN headers per segment and recalculating outer IP length and inner TCP checksums in silicon.
- **Outer RSS**: NICs parse past the outer UDP `4789` header to hash the *inner* 5-tuple across RX queues, preventing a single CPU core from bottlenecking all encapsulated traffic between two VTEPs.

Check and verify active tunnel offloads with `ethtool`:

```bash
ethtool -k eth0 | grep -E 'udp_tnl|tx-gso-partial'
```

## Failure Modes

- **Silent MTU blackholes**: Small ICMP/ARP/SSH handshake packets succeed, while large TLS handshakes or bulk TCP transfers stall. Always test end-to-end with `ping -M do -s 1472 <remote-tenant-ip>` inside the overlay and check `ip -s link show vxlan10010` for drops.
- **Port `8472` vs `4789` mismatch**: Omitting `dstport 4789` on older Linux kernels or `iproute2` builds defaults to `8472`, causing silent drops when interoperating with hardware switches or RFC 7348 peers expecting `4789`.
- **IPv6 zero-checksum mismatch**: Over IPv6 underlays, if one VTEP sends zero UDP checksums (`udp6zerocsumtx`) and the peer drops them because `udp6zerocsumrx` is disabled, unicast frames vanish silently with `InCsumErrors` incrementing in `nstat -az Udp6*`.
- **Flood-and-learn scaling limits**: Data-plane learning without a control plane requires flooding every unknown unicast and ARP request across all VTEPs, creating BUM storms and stale MAC entries during VM live migration. Production fabrics replace flood-and-learn with [EVPN](04-evpn-control-plane-intro.md).
