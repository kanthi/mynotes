---
title: 'BGP/MPLS IP VPNs: VRFs, Route Distinguishers and Route Targets'
---

# BGP/MPLS IP VPNs: VRFs, Route Distinguishers and Route Targets

Service providers and large enterprises routinely carry traffic for hundreds of independent customers—all of whom may use overlapping `10.0.0.0/8` or `192.168.0.0/16` addressing—over a single shared MPLS core. **BGP/MPLS IP VPNs (RFC 4364)** achieve this isolation without building per-customer physical routers or N-squared GRE/IPsec meshes.

Three primitives work together across **Provider Edge (PE)** routers while **Provider (P)** core routers remain completely unaware of customer routes:

1. **VRF (Virtual Routing and Forwarding)**: Isolates customer forwarding tables on each PE router.
2. **Route Distinguisher (RD)**: Makes overlapping customer IPv4/IPv6 prefixes globally unique inside MP-BGP.
3. **Route Target (RT)**: Controls which VRFs import and export which VPN routes.

![BGP/MPLS L3VPN Control Plane and 2-Label Data Plane](../../images/diagram-bgp-mpls-l3vpn-labels.svg)

## 1. VRF: Local Routing Isolation on the PE

A **VRF** is a virtual router instance inside a physical PE router. Each VRF has its own RIB, FIB, and associated PE-CE (Customer Edge) interfaces. On Linux (and FRRouting), a VRF is a kernel `vrf` device with its own routing table:

```bash
ip link add vrf-red type vrf table 1001
ip link set vrf-red up
ip link set eth1 master vrf-red
```

Because `eth1` (Customer Red) and `eth2` (Customer Blue) belong to separate VRFs, both customers can use `10.10.0.0/24` simultaneously on the same PE without conflict.

## 2. Route Distinguisher (RD): Disambiguating Overlapping Prefixes

A VRF isolates routes *locally* on one PE, but PE1 must advertise Customer Red's `10.10.0.0/24` and Customer Blue's `10.10.0.0/24` to PE2 over a **single shared MP-BGP (VPNv4 / VPNv6)** session. If both were advertised as plain `10.10.0.0/24`, BGP best-path selection would pick one and discard the other.

A **Route Distinguisher (RD)** solves this by prepending a 64-bit identifier to the 32-bit IPv4 prefix, creating a **96-bit VPNv4 NLRI**:

- Customer Red (`RD 65000:101`): `65000:101:10.10.0.0/24`
- Customer Blue (`RD 65000:102`): `65000:102:10.10.0.0/24`

To MP-BGP, those two prefixes are completely distinct NLRIs and never collide.

> [!IMPORTANT]
> **The RD has zero policy meaning.** It does *not* decide which VRF receives a route. Its sole job is to make an IP prefix unique in the BGP table. In fact, using a **unique RD per VRF per PE** (e.g., `PE-Loopback:VRF-ID`) is a production best practice because it allows a Route Reflector to advertise *all* PEs' paths for a multihomed customer site (enabling active-active ECMP and fast failover) rather than hiding backup paths behind BGP best-path selection.

## 3. Route Target (RT): Controlling VPN Topology

**Route Targets (RT)** are 64-bit **BGP Extended Communities** (`RT:65000:100`) that implement import/export policy:

- **`route-target export`**: Attached by the originating PE when redistributing routes from a VRF into MP-BGP VPNv4.
- **`route-target import`**: Checked by receiving PEs; any VPNv4 route carrying a matching RT community is installed into that VRF's RIB.

Because export and import RTs are independent lists, you can build arbitrary topologies without changing the underlying MPLS core:

| Topology | Export RT | Import RT | Result |
| :--- | :--- | :--- | :--- |
| **Any-to-Any (Full Mesh)** | `65000:100` on all sites | `65000:100` on all sites | Every site reaches every other site |
| **Hub-and-Spoke** | Hub: `65000:1`<br>Spokes: `65000:2` | Hub: `65000:2`<br>Spokes: `65000:1` | Spokes talk only via the Hub; spokes cannot reach each other directly |
| **Shared Services (Extranet)** | Red: `65000:101`<br>Shared: `65000:999` | Red: `65000:101, 65000:999`<br>Shared: `65000:101, 65000:102` | Isolated tenants reach a central DNS/monitoring VRF |

## The Two-Label Data Plane

When PE1 forwards a packet from Customer Red (`10.10.1.5`) toward Customer Red's remote site (`10.10.2.5`) behind PE2, the MPLS core (`P` routers) must never look up `10.10.2.5`. PE1 pushes a **2-label stack**:

```text
+------------------+--------------------+--------------------+----------------------+
| L2 Header        | Outer Label (LDP/  | Inner Label (VPN   | Customer IP Packet   |
| EtherType 0x8847 | SR-MPLS Transport) | Service Label)     | Src: 10.10.1.5       |
|                  | e.g., 16002 (PE2)  | e.g., 24001 (Red)  | Dst: 10.10.2.5       |
+------------------+--------------------+--------------------+----------------------+
```

1. **PE1 (Ingress PE)**: Looks up `10.10.2.5` in `vrf-red`, learns the BGP next-hop is PE2 (`192.0.2.2`) with VPN service label `24001`, and resolves PE2's loopback to transport label `16002`. PE1 pushes `24001` (with `S=1`), pushes `16002` (with `S=0`), and sends the frame into the core.
2. **P Routers (Core)**: Swap only the top transport label `16002` toward PE2. With **Penultimate Hop Popping (PHP)**, the last P router before PE2 pops `16002`.
3. **PE2 (Egress PE)**: Receives a packet with top label `24001` (`S=1`). PE2's MPLS LFIB maps `24001` directly to `Pop & Lookup in vrf-red` (or directly to the CE interface), delivering the packet to `10.10.2.5`.

## FRRouting Configuration Example (PE Router)

A modern FRRouting (`frr`) configuration for a PE router hosting `vrf-red` with MP-BGP VPNv4 and MPLS label allocation:

```text
! /etc/frr/frr.conf on PE1 (Loopback 192.0.2.1, AS 65000)
vrf vrf-red
 exit-vrf
!
router bgp 65000
 bgp router-id 192.0.2.1
 no bgp default ipv4-unicast
 neighbor 192.0.2.2 remote-as 65000
 neighbor 192.0.2.2 update-source lo
 !
 address-family ipv4 vpn
  neighbor 192.0.2.2 activate
 exit-address-family
!
router bgp 65000 vrf vrf-red
 bgp router-id 192.0.2.1
 !
 address-family ipv4 unicast
  redistribute connected
  label vpn export auto
  rd vpn export 192.0.2.1:101
  rt vpn both 65000:101
  export vpn
  import vpn
 exit-address-family
!
```

Verify the exported VPNv4 NLRIs and allocated MPLS labels with:

```bash
vtysh -c "show bgp ipv4 vpn"
vtysh -c "show mpls table"
```

## Production Failure Modes

1. **BGP Next-Hop Unreachable in MPLS Table**: A PE receives a VPNv4 route with `Next-Hop = 192.0.2.2`, but if the PE lacks an **LDP or SR-MPLS label** for `192.0.2.2/32` (for example, `192.0.2.2` was advertised via BGP instead of IGP, or LDP failed), the VPN route remains hidden/unusable or blackholes traffic.
2. **Route Target Typo / Asymmetric RT**: If Site A exports `65000:101` and imports `65000:101`, but Site B only imports `65000:102`, Site B's VRF stays empty with no obvious BGP session error—`show bgp ipv4 vpn` shows the prefix in the global VPNv4 table, but `show ip route vrf vrf-red` does not.
3. **Duplicate RD Hiding Redundant Paths**: Reusing the same `RD` (`65000:101`) on both PE1 and PE2 behind a Route Reflector causes the RR to select only one PE's path and suppress the backup PE, breaking active-active ECMP and slowing convergence. Always use `<PE-Loopback>:<VRF-ID>` for RDs.
