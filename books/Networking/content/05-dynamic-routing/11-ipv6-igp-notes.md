---
title: 'IPv6 Interior Gateway Protocols: OSPFv3 and IS-IS'
---

# IPv6 Interior Gateway Protocols: OSPFv3 and IS-IS

Running an IGP for IPv6 is not merely "IPv4 with 128-bit prefixes." IPv6 relies heavily on **link-local addresses (`fe80::/10`)** for next-hop resolution, separates topological connectivity from IP prefix reachability, and often coexists with IPv4 in dual-stack or IPv6-only underlays. Both **OSPFv3 (RFC 5340 / RFC 5838)** and **IS-IS for IPv6 (RFC 5308 / RFC 5120)** solve IPv6 internal routing, but they differ sharply in packet encapsulation, authentication, and multi-family extensibility.

## OSPFv3 (RFC 5340 and RFC 5838): Protocol Redesign

OSPFv3 is a ground-up rewrite of OSPFv2 (IP protocol 89) rather than a minor TLV extension. Its key architectural shifts:

1. **Link-Local Next-Hops**: OSPFv3 runs exclusively over IPv6 link-local addresses (`fe80::/64`) on transit interfaces and uses multicast `ff02::5` (AllSPFRouters) and `ff02::6` (AllDRouters). Transit links do **not** require global unicast IPv6 addresses (`2001:db8::/64`) to form adjacencies or forward traffic.
2. **Router-ID Remains 32-Bit**: Even in an IPv6-only network, every OSPFv3 router must have a 32-bit Router ID (e.g., `10.255.0.1` or an arbitrary `0.0.0.1`). If no IPv4 address exists on the router, you **must** configure `ospfv3 router-id` explicitly or the process will fail to start.
3. **Topology Decoupled from Prefixes**: In OSPFv2, Router-LSAs (Type 1) and Network-LSAs (Type 2) mixed link-state graph edges with IPv4 subnet prefixes—meaning any subnet change forced a full SPF recalculation. OSPFv3 strips IPv6 prefixes out of Type 1/Type 2 LSAs and moves them into two new LSAs:
   - **Link-LSA (Type 8, link-local scope)**: Advertises the router's link-local address and all global IPv6 prefixes on that link to direct neighbors.
   - **Intra-Area-Prefix-LSA (Type 9, area scope)**: Associates IPv6 prefixes with a Router-LSA or Network-LSA. Prefix additions or withdrawals trigger only a **Partial Route Calculation (PRC)**, not a full Dijkstra SPF.
4. **Authentication Moved to IPsec**: OSPFv3 removed the per-packet authentication header from the OSPF header itself, relying originally on IPv6 IPsec AH/ESP (RFC 4552) or, in modern deployments, the **Authentication Trailer (RFC 7166)**—which restores cryptographic HMAC-SHA-256 authentication without IPsec SA complexity.
5. **Address Families (RFC 5838)**: Standard RFC 5340 OSPFv3 carries only IPv6 Unicast. **RFC 5838** adds Address Family (AF) support using `Instance ID` fields, allowing a single OSPFv3 process to carry both IPv6 Unicast and IPv4 Unicast (with IPv4 prefixes resolved over IPv6 or IPv4 next-hops).

## IS-IS for IPv6: Single-Topology vs. Multi-Topology

IS-IS (see [IS-IS Basics](09-isis-basics.md)) already ran directly over Layer 2 Ethernet, so supporting IPv6 required only adding new TLVs rather than rewriting the protocol:

- **TLV 236 (IPv6 Reachability)**: Carries IPv6 prefixes, metric, and up/down bits.
- **TLV 232 (IPv6 Interface Address)**: Carries interface addresses (link-local in IIHs, global in LSPs).

### The RFC 5308 Single-Topology Trap

Originally, **RFC 5308** carried IPv6 prefixes in the *same* topology (`MT=0`) as IPv4. This assumes **exact topological congruence**: every link in the network must run both IPv4 and IPv6. If a single link runs IPv4-only, the SPF tree computed over `MT=0` may route IPv6 packets across that IPv4-only link, causing a silent **IPv6 blackhole**.

### Multi-Topology IS-IS (RFC 5120)

**MT-IS-IS (RFC 5120)** solves this by assigning IPv6 Unicast its own topology ID (`MT-ID = 2`) using **TLV 222** (MT Intermediate Systems) and **TLV 235** (MT IPv6 Reachability). The router runs two independent Dijkstra SPFs:
- `MT=0`: IPv4 topology
- `MT=2`: IPv6 topology

Links without IPv6 enabled are excluded from `MT=2` automatically.

> [!IMPORTANT]
> **2025-2026 Default**: Always enable **Multi-Topology (`topology ipv6-unicast`)** when running dual-stack IS-IS. The only exception is an **IPv6-only underlay** (e.g., SRv6 or RFC 8950 fabrics), where IPv4 is not in the IGP at all and `MT=0` carries IPv6 cleanly.

## Head-to-Head Comparison: OSPFv3 vs. IS-IS for IPv6

| Feature | OSPFv3 (RFC 5340 / 5838) | IS-IS (RFC 5308 / 5120) |
| :--- | :--- | :--- |
| **Encapsulation** | IPv6 (`fe80::` link-local, proto 89) | Layer 2 802.2 LLC (protocol-independent) |
| **IPv6 + IPv4 in one process** | Requires RFC 5838 (`address-family ipv4`) | Native via MT-IS-IS (`MT=0` + `MT=2`) |
| **Authentication** | IPsec AH/ESP or RFC 7166 Auth Trailer | Native TLV 10 (HMAC-MD5 / HMAC-SHA) |
| **SRv6 Support** | Draft/newer extensions, less uniform | Mature, widely deployed (RFC 9352) |
| **Flex-Algo (RFC 9350)** | Supported, less common in SP cores | Industry standard for SR-MPLS / SRv6 |
| **BGP Unnumbered / Link-Local** | Native (`fe80::` next-hops) | Native (`fe80::` next-hops) |

## Production Configuration: FRRouting (FRR 10.x)

### OSPFv3 (IPv6 Unicast, Point-to-Point)

```text
router ospf6
 ospf6 router-id 10.255.0.1
 log-adjacency-changes
!
interface lo
 ipv6 ospf6 area 0.0.0.0
 ipv6 ospf6 passive
!
interface eth0
 ipv6 ospf6 area 0.0.0.0
 ipv6 ospf6 network point-to-point
 ipv6 ospf6 cost 10
```

### Multi-Topology IS-IS (Dual-Stack IPv4 + IPv6)

```text
router isis CORE
 net 49.0001.0102.5500.1001.00
 is-type level-2-only
 metric-style wide
 topology ipv6-unicast
!
interface lo
 ip router isis CORE
 ipv6 router isis CORE
 isis passive
!
interface eth0
 ip router isis CORE
 ipv6 router isis CORE
 isis network point-to-point
```

## Failure Modes and Verification

| Failure Mode | Symptom | Root Cause | Verification Command |
| :--- | :--- | :--- | :--- |
| **OSPFv3 fails to start** | Process inactive, no Hellos sent | No IPv4 address on any interface and `ospf6 router-id` not configured | `show ipv6 ospf6` (verify 32-bit Router ID is non-zero) |
| **OSPFv3 stuck in `EXSTART`** | Adjacency flaps or stalls during DD exchange | Interface IPv6 MTU mismatch (OSPFv3 checks MTU in Database Description packets) | `show ipv6 ospf6 neighbor detail`; align MTU or check `ipv6 ospf6 mtu-ignore` |
| **IPv6 traffic blackholed in IS-IS** | IPv6 prefix in RIB, packets drop at transit hop | `MT=0` single-topology enabled across an IPv4-only transit link | `show isis topology` (confirm separate `IPv6 Unicast` MT-2 tree) |
| **Link-local next-hop missing** | Prefix learned, no valid route in kernel | `ipv6` not enabled on interface (`sysctl net.ipv6.conf.<if>.disable_ipv6=1`) | `ip -6 addr show dev eth0` (verify `fe80::` scope link address exists) |
