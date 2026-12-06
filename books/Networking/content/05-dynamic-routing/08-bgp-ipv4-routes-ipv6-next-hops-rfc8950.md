---
title: 'IPv4 Routes over IPv6 Next Hops: BGP Extended Next Hop (RFC 8950)'
---

# IPv4 Routes over IPv6 Next Hops: BGP Extended Next Hop (RFC 8950)

In modern dual-stack and IPv6-only underlays (such as Clos data-center fabrics and ISP cores), maintaining IPv4 `/30` or `/31` transit addresses on every point-to-point link wastes address space, doubles interface configuration, and forces dual-stack BGP peering. Yet tenants and edge services still require IPv4 reachability (`AFI=1, SAFI=1`).

**RFC 8950** (obsoleting RFC 5549) solves this by allowing a BGP speaker to advertise **IPv4 Network Layer Reachability Information (NLRI)** with an **IPv6 Next Hop** inside a single BGP session running over IPv6—often using **unnumbered IPv6 link-local** addresses (`fe80::/64`) via Router Advertisements (RA). Every transit link in the fabric becomes IPv6-only (or link-local-only), while IPv4 prefixes are carried end-to-end across the BGP control plane and installed in the kernel/ASIC with IPv6 next-hops.

![RFC 8950 on a single link showing Extended Next Hop capability negotiation in OPEN, MP_REACH_NLRI encoding, receiver next-hop family selection, and kernel IPv4-via-IPv6 route installation](../../images/diagram-bgp-rfc8950-ipv6-next-hop.svg)

## Protocol Mechanics: Capability Negotiation and `MP_REACH_NLRI`

Standard BGP-4 (RFC 4271) hardcodes IPv4 next-hop semantics in the `NEXT_HOP` path attribute (Type 3, always 4 bytes). To carry IPv4 prefixes with 16-byte (or 32-byte link-local + global) IPv6 next-hops, BGP uses **Multiprotocol Extensions (RFC 4760)** combined with the **Extended Next Hop Encoding Capability (Capability Code 5)**.

### 1. Capability Advertisement in `BGP OPEN`

During session establishment, both peers must advertise **Capability Code 5** (`Extended Next Hop Encoding`) in their `OPEN` message. Each tuple in Capability Code 5 specifies `(NLRI AFI, NLRI SAFI, Nexthop AFI)`:

- `(AFI=1, SAFI=1, Nexthop AFI=2)`: IPv4 Unicast (`1/1`) routes may carry an IPv6 (`2`) next-hop.
- `(AFI=1, SAFI=128, Nexthop AFI=2)`: MPLS-VPN IPv4 (`1/128`) routes may carry an IPv6 next-hop.
- `(AFI=1, SAFI=4, Nexthop AFI=2)`: IPv4 Labeled Unicast (`1/4`) routes may carry an IPv6 next-hop.

If either peer omits Capability Code 5 for `(1, 1, 2)`, the session still comes up (if IPv4 Unicast is negotiated), but the sender **must not** encode IPv6 next-hops in IPv4 `MP_REACH_NLRI` updates.

### 2. Wire Encoding in `MP_REACH_NLRI` (Attribute 14)

When advertising an IPv4 prefix over an IPv6 link, the speaker does **not** put the prefix in the legacy BGP-4 NLRI field and does **not** include the legacy `NEXT_HOP` (Type 3) attribute. Instead, it encodes everything in `MP_REACH_NLRI` (Type 14):

```text
MP_REACH_NLRI (Path Attribute Type 14):
  AFI:                1 (IPv4)
  SAFI:               1 (Unicast)
  Length of Next Hop: 16 (global IPv6) or 32 (global IPv6 + link-local fe80::)
  Network Address of Next Hop:
    [16 bytes: Global/ULA IPv6 address, or :: if link-local only]
    [16 bytes: Link-local fe80:: address, present when length == 32]
  Reserved:           0x00 (1 byte)
  NLRI:               [prefix_len=24, 192.0.2.0]  (192.0.2.0/24)
```

> [!NOTE]
> **Why 32-byte Next Hops Happen**: On an eBGP session over link-local IPv6 (`fe80::`), RFC 2545 / RFC 8950 rules allow the sender to place a global/ULA address (or `::` if none exists) in the first 16 bytes and the `fe80::` link-local address in the second 16 bytes. The receiver extracts the link-local address for on-link ARP/ND resolution and recursive forwarding.

## Data-Plane Forwarding: How Linux and ASICs Route IPv4 via IPv6

RFC 8950 does **not** encapsulate IPv4 packets inside IPv6 (there is no IPv6 header added on the wire). The packet on the wire remains a native **IPv4 packet** (`EtherType 0x0800`).

The router simply resolves the IPv4 destination prefix to an **IPv6 Neighbor Discovery (ND)** adjacency:
1. Ingress lookup matches IPv4 `192.0.2.0/24` in the IPv4 FIB.
2. The FIB entry points to an IPv6 next-hop (`fe80::1` on `eth0`).
3. The router looks up `fe80::1` in the IPv6 Neighbor Table (`ip -6 neigh`), obtains the peer's destination MAC address, decrements the IPv4 TTL, recomputes the IPv4 header checksum, and transmits the native IPv4 Ethernet frame.

On Linux (kernel $\ge 5.x$), this is visible directly in `ip route` using the `via inet6` syntax:

```bash
# Inspect IPv4 routes installed with IPv6 next-hops on Linux
ip -4 route show
```

```text
192.0.2.0/24 via inet6 fe80::5054:ff:fe12:3456 dev eth0 proto bgp metric 20
```

> [!WARNING]
> **ICMP Error Generation on IPv4-Only Transit Links**: If a router must generate an **ICMPv4 Time Exceeded** or **Fragmentation Needed** (PMTUD) message for a transit IPv4 packet on a link that has no IPv4 address configured, Linux uses a configured IPv4 loopback address as the ICMPv4 source IP (RFC 1812). If the router has *zero* IPv4 addresses on any interface (not even `lo`), ICMPv4 generation fails silently, breaking `traceroute` and Path MTU Discovery. Always configure an IPv4 `/32` on `lo` even in an IPv6-only underlay.

## Production Configuration: BGP Unnumbered (FRRouting & Arista EOS)

Combining **IPv6 Router Advertisements (RA)** with **RFC 8950** yields **BGP Unnumbered**: zero IPv4 or IPv6 interface addressing required on fabric links.

### FRRouting (FRR 10.x) on Linux

1. Enable IPv6 forwarding and fast RA intervals on the transit interface (FRR's `zebra` or `radvd` sends RAs):

```text
interface eth0
 no ipv6 nd suppress-ra
 ipv6 nd ra-interval 10
```

2. Configure BGP to peer directly with the interface name and enable `capability extended-nexthop`:

```text
router bgp 65101
 bgp router-id 10.255.0.1
 no bgp default ipv4-unicast
 neighbor FABRIC peer-group
 neighbor FABRIC remote-as external
 neighbor FABRIC capability extended-nexthop
 neighbor eth0 interface peer-group FABRIC
 !
 address-family ipv4 unicast
  neighbor FABRIC activate
  redistribute connected
 exit-address-family
 !
 address-family ipv6 unicast
  neighbor FABRIC activate
 exit-address-family
```

### Arista EOS

```text
interface Ethernet1
   no switchport
   ipv6 enable
!
router bgp 65101
   router-id 10.255.0.1
   neighbor eth1-peer peer group
   neighbor eth1-peer remote-as 65102
   neighbor interface Ethernet1 peer-group eth1-peer
   !
   address-family ipv4
      neighbor eth1-peer activate
      neighbor eth1-peer next-hop address-family ipv6 originate
```

## Verification and Failure Modes

Verify capability negotiation first:

```bash
# FRR: check that Extended Next Hop (Code 5) is both advertised and received
vtysh -c "show bgp neighbors eth0" | grep -A 5 "Extended Next Hop"
```

```text
  Extended Next Hop Encoding: advertised and received
    Address family IPv4 Unicast: advertised and received
```

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **Prefixes received, 0 routes in FIB** | `show bgp ipv4 unicast` shows valid path, `ip -4 route` is empty | Older kernel/ASIC lacks `via inet6` IPv4-over-IPv6 nexthop support, or `net.ipv4.ip_forward=0` | Verify Linux kernel $\ge 5.4$ and ASIC profile; enable `net.ipv4.ip_forward=1` |
| **BGP session up, no IPv4 routes exchanged** | IPv6 routes work, IPv4 table stays empty | One side lacks `capability extended-nexthop` in `OPEN` | Confirm `Extended Next Hop Encoding: advertised and received` on both peers |
| **`traceroute` shows `* * *` at fabric hops** | Data plane passes traffic, but `traceroute` times out at transit switches | No IPv4 address on `lo` (or `icmp` source) to source ICMPv4 Time Exceeded | Assign an IPv4 `/32` on `lo` on every fabric node |
| **Asymmetric next-hop `0.0.0.0` or invalid** | Peer rejects `UPDATE` with `MP_REACH_NLRI` error | Middlebox or route-reflector strips/rewrites next-hop without RFC 8950 support | Ensure all RRs and peers in the path negotiate Capability Code 5 |
